from decimal import Decimal
from unittest.mock import patch

from django.core import mail
from django.test import Client, TestCase, override_settings
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from .models import BalancePayment, Customer, Day, Expense, FishSize, LoginAttempt, OutsideFrying, Sale, SaleItem, Spoilage, Supplier, SupplyInvoice, User
from . import tasks
from .tasks import notify_multiple_invalid_login_attempts
from .utils.generate_statement import StatementGenerator


class CustomerDebtFlowTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username='cashier', password='secret-pass', name='Cashier',
            can_generate_statements=True,
            can_record_customer_balance_debt_payment=True,
            can_record_stock_supply=True,
        )
        self.client = APIClient()
        self.client.force_authenticate(self.user)

    def test_sale_creates_named_customer_and_adds_only_unpaid_balance(self):
        FishSize.objects.create(name='1', current_stock_kg=Decimal('20'),
                                buying_price_per_kg=Decimal('100'), retail_price_per_kg=Decimal('200'),
                                wholesale_price_per_kg=Decimal('180'))
        response = self.client.post('/api/sales/', {
            'customer_name': 'Amina', 'total_amount': '1000.00', 'amount_paid_now': '400.00',
            'items': [{'fish_size': '1', 'weight': '5.00', 'quantity': 5, 'rate_charged': '200.00',
                       'is_fried': False, 'frying_fee_applied': '0.00'}]
        }, format='json')
        self.assertEqual(response.status_code, 201)
        self.assertEqual(Customer.objects.get(name='Amina').debt_balance, Decimal('600.00'))

    def test_sale_resolves_customer_by_phone_entered_in_name_field(self):
        customer = Customer.objects.create(name='Amina', phone='+254782908466')
        FishSize.objects.create(name='Phone lookup fish', current_stock_kg=Decimal('20'),
                                buying_price_per_kg=Decimal('100'), retail_price_per_kg=Decimal('200'),
                                wholesale_price_per_kg=Decimal('180'))

        response = self.client.post('/api/sales/', {
            'customer_name': '+254782908466', 'total_amount': '1000.00', 'amount_paid_now': '200.00',
            'items': [{'fish_size': 'Phone lookup fish', 'weight': '5.00', 'quantity': 5, 'rate_charged': '200.00',
                       'is_fried': False, 'frying_fee_applied': '0.00'}]
        }, format='json')

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data['customer'], customer.pk)
        self.assertEqual(Customer.objects.count(), 1)

    def test_supply_invoice_adds_extra_charges_to_the_invoice_total(self):
        supplier = Supplier.objects.create(name='Lake Supplier')
        size = FishSize.objects.create(name='Supply size', current_stock_kg=Decimal('0'),
                                       buying_price_per_kg=Decimal('100'), retail_price_per_kg=Decimal('200'),
                                       wholesale_price_per_kg=Decimal('180'))
        response = self.client.post('/api/supply-invoices/', {
            'supplier': supplier.pk,
            'extra_fees': '125.00',
            'stock_items': [{'fish_size': size.pk, 'quantity': 4, 'weight': '4.00', 'rate': '100.00'}],
            'received_items': [{'fish_size': size.pk, 'weight': '4.00', 'rate': '100.00'}],
        }, format='json')

        self.assertEqual(response.status_code, 201)
        self.assertEqual(Decimal(response.data['invoice_amount']), Decimal('400.00'))
        self.assertEqual(Decimal(response.data['extra_fees']), Decimal('125.00'))
        self.assertEqual(Decimal(response.data['total_invoice_cost']), Decimal('525.00'))

    def test_overpayment_settles_existing_debt_after_the_current_sale(self):
        customer = Customer.objects.create(name='Amina', debt_balance=Decimal('1200.00'))
        FishSize.objects.create(name='1', current_stock_kg=Decimal('20'),
                                buying_price_per_kg=Decimal('100'), retail_price_per_kg=Decimal('200'),
                                wholesale_price_per_kg=Decimal('180'))
        response = self.client.post('/api/sales/', {
            'customer': customer.id, 'total_amount': '1.00', 'amount_paid_now': '1400.00',
            'items': [{'fish_size': '1', 'weight': '5.00', 'quantity': 5, 'rate_charged': '200.00',
                       'is_fried': False, 'frying_fee_applied': '0.00'}]
        }, format='json')
        self.assertEqual(response.status_code, 201)
        customer.refresh_from_db()
        self.assertEqual(customer.debt_balance, Decimal('800.00'))

    def test_frying_fee_is_included_and_insufficient_stock_rejects_entire_sale(self):
        customer = Customer.objects.create(name='Amina')
        fish_size = FishSize.objects.create(name='1', current_stock_kg=Decimal('5'),
                                            buying_price_per_kg=Decimal('100'), retail_price_per_kg=Decimal('200'),
                                            wholesale_price_per_kg=Decimal('180'))
        payload = {
            'customer': customer.id, 'total_amount': '1.00', 'amount_paid_now': '1050.00',
            'items': [{'fish_size': '1', 'weight': '5.00', 'quantity': 5, 'rate_charged': '200.00',
                       'is_fried': True, 'frying_fee_applied': '50.00'}]
        }
        accepted = self.client.post('/api/sales/', payload, format='json')
        self.assertEqual(accepted.status_code, 201)
        self.assertEqual(Decimal(accepted.data['total_amount']), Decimal('1050.00'))

        payload['amount_paid_now'] = '1000.00'
        rejected = self.client.post('/api/sales/', payload, format='json')
        self.assertEqual(rejected.status_code, 400)
        fish_size.refresh_from_db()
        self.assertEqual(fish_size.current_stock_kg, Decimal('0.00'))

    def test_balance_payment_reduces_debt(self):
        customer = Customer.objects.create(name='Amina', debt_balance=Decimal('600.00'))
        response = self.client.post(f'/api/customers/{customer.id}/record-balance-payment/', {'amount': '250.00'}, format='json')
        self.assertEqual(response.status_code, 200)
        customer.refresh_from_db()
        self.assertEqual(customer.debt_balance, Decimal('350.00'))

    def test_day_ledger_includes_outside_frying_entries(self):
        day = Day.objects.create(date='2026-10-06')
        OutsideFrying.objects.create(day=day, source='Lake harvest', quantity=4, total_fee=Decimal('300.00'))
        response = self.client.get(f'/api/days/{day.pk}/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['outside_fryings'][0]['source'], 'Lake harvest')
        self.assertEqual(Decimal(response.data['outside_fryings'][0]['total_fee']), Decimal('300.00'))

    def test_expense_api_includes_its_business_date(self):
        day = Day.objects.create(date='2026-10-08')
        Expense.objects.create(day=day, item_name='Ice', amount=Decimal('250.00'))

        response = self.client.get('/api/expenses/')

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data[0]['date'], '2026-10-08')

    def test_analytics_uses_total_sales_for_profit_and_loss(self):
        day = Day.objects.create(date='2026-10-07')
        customer = Customer.objects.create(name='Amina')
        fish_size = FishSize.objects.create(
            name='Analytics fish', current_stock_kg=Decimal('10'),
            buying_price_per_kg=Decimal('100'), retail_price_per_kg=Decimal('200'),
            wholesale_price_per_kg=Decimal('180'),
        )
        sale = Sale.objects.create(
            day=day, cashier=self.user, customer=customer,
            # This is the customer sale total used by profit/loss, rather than
            # reconstructing it from item fields.
            total_amount=Decimal('999.00'), amount_paid_now=Decimal('675.00'),
        )
        SaleItem.objects.create(
            sale=sale, fish_size=fish_size, weight=Decimal('3.00'), quantity=3,
            rate_charged=Decimal('200.00'), is_fried=True,
            frying_fee_applied=Decimal('75.00'),
        )
        OutsideFrying.objects.create(day=day, source='Outside shop', quantity=4, total_fee=Decimal('300.00'))
        Expense.objects.create(day=day, item_name='Ice', amount=Decimal('50.00'))
        supplier = Supplier.objects.create(name='Analytics supplier')
        SupplyInvoice.objects.create(day=day, supplier=supplier, total_invoice_cost=Decimal('400.00'), total_weight=Decimal('4.00'), amount_paid_to_supplier=Decimal('400.00'))
        spoilage = Spoilage.objects.create(fish_size=fish_size, weight=Decimal('1.00'), quantity=1, recorded_by=self.user)
        Spoilage.objects.filter(pk=spoilage.pk).update(day_recorded=day.date)

        response = self.client.get('/api/analytics/')

        self.assertEqual(response.status_code, 200)
        totals = response.data['totals']
        self.assertEqual(Decimal(str(totals['fish_sales'])), Decimal('600.00'))
        self.assertEqual(Decimal(str(totals['frying_revenue'])), Decimal('375.00'))
        self.assertEqual(Decimal(str(totals['total_sales'])), Decimal('1299.00'))
        self.assertEqual(Decimal(str(totals['net_profit_loss'])), Decimal('749.00'))

    @patch('api.views.run_background_task', return_value='statement-task-id')
    def test_day_statement_requires_password_and_identifies_requester(self, run_task):
        day = Day.objects.create(date='2026-10-20')
        denied = self.client.post(
            f'/api/days/{day.pk}/send-full-day-statement/',
            {'email': 'owner@example.com', 'password': 'wrong-password'},
            format='json',
        )
        self.assertEqual(denied.status_code, 400)
        run_task.assert_not_called()

        accepted = self.client.post(
            f'/api/days/{day.pk}/send-full-day-statement/',
            {'email': 'owner@example.com', 'password': 'secret-pass'},
            format='json',
        )
        self.assertEqual(accepted.status_code, 202)
        run_task.assert_called_once_with(
            'generate_and_email_full_day_statement',
            day_value='2026-10-20', recipient_email='owner@example.com', generated_by='Cashier',
        )

    def test_statement_generator_returns_a_pdf(self):
        statement = StatementGenerator().generate_balance_history(Customer.objects.create(name='Amina'))
        self.assertTrue(statement.read().startswith(b'%PDF'))

    def test_operational_statement_generators_return_pdfs(self):
        day = Day.objects.create(date='2026-10-19')
        supplier = Supplier.objects.create(name='Lake Supplier')
        SupplyInvoice.objects.create(day=day, supplier=supplier, total_invoice_cost=Decimal('200.00'), total_weight=Decimal('10.00'), amount_paid_to_supplier=Decimal('100.00'))
        Expense.objects.create(day=day, item_name='Ice', amount=Decimal('50.00'))
        generator = StatementGenerator()
        statements = [
            generator.generate_sales_statement(),
            generator.generate_supplier_stock_supply_statement(supplier),
            generator.generate_stock_supply_statement(),
            generator.generate_single_expenses_statement('Ice'),
            generator.generate_all_expenses_statement(),
        ]
        self.assertTrue(all(statement.read().startswith(b'%PDF') for statement in statements))

    def test_jwt_login_identity_and_logout_are_bound_to_the_same_user(self):
        response = APIClient().post('/api/auth/login/', {'username': 'cashier', 'password': 'secret-pass'}, format='json')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['user']['username'], 'cashier')
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {response.data['access']}")
        self.assertEqual(client.get('/api/auth/me/').data['username'], 'cashier')
        logout = client.post('/api/auth/logout/', {'refresh': response.data['refresh']}, format='json')
        self.assertEqual(logout.status_code, 204)
        self.assertFalse(APIClient().post('/api/auth/refresh/', {'refresh': response.data['refresh']}, format='json').status_code == 200)

    def test_dashboard_middleware_requires_the_browser_access_cookie(self):
        anonymous_response = Client().get('/')
        self.assertEqual(anonymous_response.status_code, 302)
        self.assertTrue(anonymous_response.url.startswith('/login/?next='))

        browser = Client()
        login_response = browser.post(
            '/api/auth/login/', {'username': 'cashier', 'password': 'secret-pass'}, content_type='application/json'
        )
        self.assertEqual(login_response.status_code, 200)
        self.assertIn('fish_depot_access', login_response.cookies)
        self.assertEqual(browser.get('/').status_code, 200)

    @override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
    def test_statement_requires_current_password_and_sends_after_confirmation(self):
        customer = Customer.objects.create(name='Amina')
        rejected = self.client.post(f'/api/customers/{customer.id}/send-statement/', {'email': 'a@example.com', 'password': 'wrong'}, format='json')
        self.assertEqual(rejected.status_code, 400)
        response = self.client.post(f'/api/customers/{customer.id}/send-statement/', {'email': 'a@example.com', 'password': 'secret-pass'}, format='json')
        self.assertEqual(response.status_code, 200)


class CustomerMergeTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='cashier', password='secret-pass', name='Cashier')
        self.client = APIClient()
        self.client.force_authenticate(self.user)
        self.day = Day.objects.create(date='2026-12-22')

    @patch('api.views.run_background_task')
    def test_merge_moves_operations_and_deletes_source_customer(self, run_task):
        target = Customer.objects.create(name='Target', debt_balance=Decimal('100.00'))
        source = Customer.objects.create(name='Source', debt_balance=Decimal('50.00'))
        sale = Sale.objects.create(
            day=self.day, cashier=self.user, customer=source,
            total_amount=Decimal('200.00'), amount_paid_now=Decimal('150.00'),
        )
        payment = BalancePayment.objects.create(
            customer=source, amount=Decimal('20.00'), recorded_by=self.user,
        )
        run_task.side_effect = lambda task_name, **kwargs: tasks.merge_customer_operations(**kwargs)

        response = self.client.post(
            f'/api/customers/{target.id}/merge/',
            {'customer_to_merge': source.id}, format='json',
        )

        self.assertEqual(response.status_code, 202)
        run_task.assert_called_once_with(
            'merge_customer_operations',
            customer_id=target.id,
            customer_to_merge_id=source.id,
            merge_current_debt_balance=True,
        )
        target.refresh_from_db()
        sale.refresh_from_db()
        payment.refresh_from_db()
        self.assertFalse(Customer.objects.filter(pk=source.id).exists())
        self.assertEqual(target.debt_balance, Decimal('150.00'))
        self.assertEqual(sale.customer_id, target.id)
        self.assertEqual(payment.customer_id, target.id)


@override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
class LoginAttemptAlertTests(TestCase):
    def setUp(self):
        User.objects.create_user(username='admin', password='admin-password', email='admin@example.com')
        self.client = APIClient()
        self.payload = {'username': 'cashier', 'password': 'almost-right'}

    @patch('api.views.tasks.notify_multiple_invalid_login_attempts.delay')
    def test_third_consecutive_failure_is_saved_and_queued_for_notification(self, delay):
        self.assertEqual(self.client.post('/api/login-attempts/', self.payload, format='json').status_code, 200)
        self.assertEqual(self.client.post('/api/login-attempts/', self.payload, format='json').status_code, 200)
        response = self.client.post('/api/login-attempts/', self.payload, format='json')

        self.assertEqual(response.status_code, 202)
        self.assertEqual(LoginAttempt.objects.count(), 3)
        self.assertEqual(LoginAttempt.objects.filter(attempts_status='FAILED').count(), 3)
        delay.assert_called_once_with(
            contact_to_notify='admin@example.com', client_ip='127.0.0.1',
            attempts=[{'username': 'cashier', 'password': 'almost-right'}] * 3,
        )

    def test_alert_task_sends_html_email_with_attempted_credentials(self):
        notify_multiple_invalid_login_attempts.run(
            contact_to_notify='admin@example.com', client_ip='127.0.0.1',
            attempts=[{'username': 'cashier', 'password': 'almost-right'}] * 3,
        )
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ['admin@example.com'])
        self.assertIn('cashier', mail.outbox[0].body)
        self.assertIn('almost-right', mail.outbox[0].body)
        self.assertEqual(mail.outbox[0].alternatives[0][1], 'text/html')
