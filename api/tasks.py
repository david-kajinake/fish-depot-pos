"""Background tasks for generating and emailing statement PDFs."""

from celery import shared_task
from django_q.tasks import async_task
from django.db import transaction
from core.task_handler_config import run_background_task
from django.core.mail import EmailMessage

from api.models import Customer, Supplier, SupplyInvoice, Sale, SaleItem, Day, FishSize, Spoilage, StockReconciliation, SystemSetting, OutsideFrying
from django.utils import timezone
from decimal import Decimal
from api.utils.generate_statement import StatementGenerator
from api.utils.receipt import ReceiptGenerator
from api.utils.updates import Update



def _send_statement(email, subject, filename, pdf_stream):
    message = EmailMessage(subject=subject, body='Please find the requested statement attached.', to=[email])
    message.attach(filename, pdf_stream.read(), 'application/pdf')
    message.send(fail_silently=False)
    return f'Statement successfully emailed to {email}'

#Decorate functions with @shared_task key for celery compatibility.
#Django Q2 is completely fine with the decoration, it will simply ignore it and call the actual function

@shared_task
def notify_multiple_invalid_login_attempts(contact_to_notify, client_ip, attempts):
    """Send a batched suspicious-login alert containing all 3 failed attempts."""
    return Update().notify_multiple_invalid_login_attempts(contact_to_notify, client_ip, attempts)


@shared_task
def generate_and_email_customer_statement(customer_id, recipient_email, start_date=None, end_date=None, generated_by=None):
    customer = Customer.objects.get(pk=customer_id)
    pdf = StatementGenerator(generated_by=generated_by).generate_customer_sales_statement(customer, start_date, end_date)
    return _send_statement(recipient_email, f'Fresh Victoria Fish - Customer Sales Statement: {customer.name}', f'{customer.name}-sales-statement.pdf', pdf)


@shared_task
def generate_and_email_supplier_statement(supplier_id, recipient_email, start_date=None, end_date=None, generated_by=None):
    supplier = Supplier.objects.get(pk=supplier_id)
    pdf = StatementGenerator(generated_by=generated_by).generate_supplier_stock_supply_statement(supplier, start_date, end_date)
    return _send_statement(recipient_email, f'Fresh Victoria Fish - Supplier Statement: {supplier.name}', f'{supplier.name}-supply-statement.pdf', pdf)


@shared_task
def generate_and_email_all_suppliers_statement(recipient_email, start_date=None, end_date=None, generated_by=None):
    pdf = StatementGenerator(generated_by=generated_by).generate_stock_supply_statement(start_date, end_date)
    return _send_statement(recipient_email, 'Fresh Victoria Fish - All Stock Supplies Statement', 'all-stock-supplies-statement.pdf', pdf)


@shared_task
def generate_and_email_sales_statement(recipient_email, start_date=None, end_date=None, generated_by=None):
    pdf = StatementGenerator(generated_by=generated_by).generate_sales_statement(start_date, end_date)
    return _send_statement(recipient_email, 'Fresh Victoria Fish - Sales Statement', 'sales-statement.pdf', pdf)


@shared_task
def generate_and_email_single_expense_statement(expense_name, recipient_email, start_date=None, end_date=None, generated_by=None):
    pdf = StatementGenerator(generated_by=generated_by).generate_single_expenses_statement(expense_name, start_date, end_date)
    return _send_statement(recipient_email, f'Fresh Victoria Fish - Expense Statement: {expense_name}', f'{expense_name}-expense-statement.pdf', pdf)


@shared_task
def generate_and_email_all_expenses_statement(recipient_email, start_date=None, end_date=None, generated_by=None):
    pdf = StatementGenerator(generated_by=generated_by).generate_all_expenses_statement(start_date, end_date)
    return _send_statement(recipient_email, 'Fresh Victoria Fish - All Expenses Statement', 'all-expenses-statement.pdf', pdf)


def _is_targeted(setting, prefix, customer_id):
    if not getattr(setting, f'{prefix}_auto_send'):
        return False
    if getattr(setting, f'{prefix}_target') == 'all':
        return True
    return str(customer_id) in {str(pk) for pk in getattr(setting, f'{prefix}_selected_customers')}


@shared_task
def send_automated_receipt(sale_id):
    sale = Sale.objects.select_related('customer', 'cashier', 'day').prefetch_related('items__fish_size').get(pk=sale_id)
    setting = SystemSetting.load()
    if not sale.customer or not sale.customer.email or not _is_targeted(setting, 'receipt', sale.customer_id):
        return 'Receipt not applicable.'
    pdf = StatementGenerator(generated_by='System automation')._generate_record_cards('Sale receipt', f'Sale #{sale.id}', [sale], 'sale')
    return _send_statement(sale.customer.email, 'Fresh Victoria Fish - Sale Receipt', f'receipt-{sale.id}.pdf', pdf)


@shared_task
def send_automated_bill(sale_id):
    sale = Sale.objects.select_related('customer', 'cashier', 'day').prefetch_related('items__fish_size').get(pk=sale_id)
    setting = SystemSetting.load()
    if not sale.customer or not sale.customer.email or not _is_targeted(setting, 'bill', sale.customer_id):
        return 'Bill not applicable.'
    pdf = StatementGenerator(generated_by='System automation').generate_sale_bill(sale)
    message = EmailMessage(subject='Fresh Victoria Fish - Customer Bill', body='Please find your itemized bill attached.', to=[sale.customer.email])
    message.attach(f'bill-{sale.id}.pdf', pdf.read(), 'application/pdf')
    message.send(fail_silently=False)
    return f'Bill emailed to {sale.customer.email}'


@shared_task
def run_scheduled_automations():
    """Beat entry point; safe to run once per minute."""

    setting = SystemSetting.load()
    now = timezone.localtime()
    today = now.date()
    current_time = now.time().replace(second=0, microsecond=0)
    #Send a full-day statement
    if setting.statement_auto_send and setting.statement_method == 'email' and setting.statement_time and setting.statement_time.replace(second=0, microsecond=0) == current_time and setting.last_statement_dispatch_date != today:
        for email in (contact for contact in setting.statement_contacts if '@' in str(contact)):
            #generate_and_email_full_day_statement.delay(str(today), email)
            run_background_task("generate_and_email_full_day_statement", day_value= str(today), recipient_email= email)
        setting.last_statement_dispatch_date = today
        setting.save(update_fields=['last_statement_dispatch_date'])
    #Call it a day
    if setting.auto_close_day and setting.auto_close_time and setting.auto_close_time.replace(second=0, microsecond=0) == current_time and setting.last_auto_close_date != today:
        # The second positional argument of run_background_task is ``executor``.
        # Queue the task by name and pass its input by keyword so a date can
        # never be mistaken for an executor name.
        run_background_task('close_day_automatically', day_value=str(today))
        setting.last_auto_close_date = today
        setting.save(update_fields=['last_auto_close_date'])


@shared_task
def close_day_automatically(day_value):
    day = Day.objects.filter(date=day_value, is_closed=False).first()
    if not day:
        return 'No open day to close.'
    counted_size_ids = set(StockReconciliation.objects.filter(day=day).values_list('fish_size_id', flat=True))
    if FishSize.objects.exclude(pk__in=counted_size_ids).exists():
        return 'Day remains open: final physical stock counts are required before closing.'
    customer_sales = sum((sale.total_amount for sale in day.sales.all()), Decimal('0.00'))
    outside_frying_sales = sum((entry.total_fee for entry in day.outsidefrying_set.all()), Decimal('0.00'))
    sales = customer_sales + outside_frying_sales
    supplies = sum((invoice.total_invoice_cost for invoice in day.supply_invoices.all()), Decimal('0.00'))
    day.closing_balance = day.opening_balance + sales - supplies
    day.is_closed = True
    day.save(update_fields=['closing_balance', 'is_closed'])
    return f'Closed {day.date}'


@shared_task(bind=True, autoretry_for=(Exception,), retry_backoff=True, retry_jitter=True, max_retries=3)
def generate_and_email_full_day_statement(self, day_value, recipient_email, generated_by=None):
    day = Day.objects.get(date=day_value)
    sales = sum((sale.total_amount for sale in day.sales.all()), Decimal('0.00'))
    outside_frying_sales= sum( (outside_frying.total_fee for outside_frying in day.outside_fryings.all()), Decimal('0.00'))
    supplies = sum((invoice.total_invoice_cost for invoice in day.supply_invoices.all()), Decimal('0.00'))
    expenses = sum((expense.amount for expense in day.expenses.all()), Decimal('0.00'))
    spoilages = Spoilage.objects.filter(day_recorded=day.date).select_related('fish_size')
    spoilage_weight = sum((entry.weight for entry in spoilages), Decimal('0.00'))
    spoilage_cost = sum((entry.weight * entry.fish_size.buying_price_per_kg for entry in spoilages), Decimal('0.00'))
    closing_stock = sum((fish.current_stock_kg for fish in FishSize.objects.all()), Decimal('0.00'))
    supplied_weight = sum((invoice.total_weight for invoice in day.supply_invoices.all()), Decimal('0.00'))
    sold_weight = sum((item.weight for item in SaleItem.objects.filter(sale__day=day)), Decimal('0.00'))
    opening_stock = closing_stock - supplied_weight + sold_weight + spoilage_weight
    outstanding_debt = sum((customer.debt_balance for customer in Customer.objects.all()), Decimal('0.00'))
    profit_or_loss = sales - (expenses + supplies + spoilage_cost)
    profit_or_loss_label = 'Net profit' if profit_or_loss >= 0 else 'Net loss'
    lines = [
        f'Full-Day Statement — {day.date}', 
        f'Total supply amount: KES {supplies:.2f}', 
        f'Total supply weight: {supplied_weight:.2f} kg', 
        f'Total expenses: KES {expenses:.2f}', 
        f'Opening stock weight: {opening_stock:.2f} kg', 
        f'Closing stock weight: {closing_stock:.2f} kg', 
        f'Total sales: KES {sales:.2f}', 
        f'Outside-shop frying revenue: KES {outside_frying_sales:.2f}',
        f'Spoilages recorded: {spoilage_weight:.2f} kg', 
        f'Outstanding customer debt: KES {outstanding_debt:.2f}', 
        f'{profit_or_loss_label}: KES {abs(profit_or_loss):.2f}'
        ]
    # Scheduled dispatches retain the system attribution.  Manual dispatches
    # pass the authenticated user so the generated PDF is auditable.
    pdf = StatementGenerator(generated_by=generated_by or 'System automation').generate_full_day_statement(day, lines)
    message = EmailMessage(subject=f'Fresh Victoria Fish - Full-Day Statement {day.date}', body='\n'.join(lines), to=[recipient_email])
    message.attach(f'full-day-statement-{day.date}.pdf', pdf.read(), 'application/pdf')
    message.send(fail_silently=False)
    return f'Full-day statement emailed to {recipient_email}'


@shared_task
def merge_customer_operations(customer_id, customer_to_merge_id, merge_current_debt_balance=True):
    customer = Customer.objects.get(pk=customer_id)
    customer_to_merge = Customer.objects.get(pk=customer_to_merge_id)
    source_name = customer_to_merge.name
    with transaction.atomic():
        # Move sales and balance payments without calling their save()
        # overrides, which would recalculate totals and balances.
        Sale.objects.filter(customer=customer_to_merge).update(customer=customer)
        customer_to_merge.balance_payments.update(customer=customer)
        # Merge the debt balance.
        if merge_current_debt_balance:
            customer.debt_balance += customer_to_merge.debt_balance
            customer.save(update_fields=['debt_balance'])
        # Delete the merged customer after the move.
        customer_to_merge.delete()

    return f'Customer operations successfully merged from {source_name} to {customer.name}'


@shared_task
def move_sale(sale_id, new_sale_customer_id):
    sale= Sale.objects.filter( pk= sale_id ).first()
    former_customer= sale.customer.name or sale.customer
    if sale is None:
        return f"Can't move sale..the sale is found"
    new_customer= Customer.objects.filter(pk= new_sale_customer_id).first()
    if new_customer is None:
        return "Can't move sale..the new customer is not found"
    sale.customer= new_customer
    sale.save(update_fields= ['customer'])
    return f"Sale successfully moved from {former_customer} and assigned to {new_customer.name or new_customer} "




    
@shared_task
def cancel_sale(sale_id, return_to_stock= True  ):
    sale= Sale.objects.get(pk= sale_id)
    sale_items= sale.items.all()

    #Only return fish to stock if it can safely be resold
    #If it cannot be resold, simply just cancel it
    if return_to_stock== True:
        for row in sale_items:
            row.fish_size.current_stock_kg += row.weight
            row.fish_size.save(update_fields=['current_stock_kg'])
    sale.status= 'CANCELED'
    sale.save(update_fields=['status'])

    return f"Sale successfully canceled"



@shared_task
def cancel_stock_supply(invoice_id, delete_from_stock= True):
    invoice= SupplyInvoice.objects.filter(pk= invoice_id).first()
    if invoice is None:
        return "Can't cancel the stock..Invoice is not found."
    if delete_from_stock:
        invoice_items= invoice.stock_items.all()
        for size_item in invoice_items:
            size_item.fish_size.current_stock_kg -= size_item.weight_received
            size_item.fish_size.save(update_fields=['current_stock_kg'])
    invoice.status= 'CANCELED'
    invoice.save(update_fields=['status'])
    return f"Successfully cancelled stock supply"


@shared_task
def generate_and_send_sale_receipt(sale_id, alternative_contact):
    sale = Sale.objects.select_related('customer', 'cashier', 'day').prefetch_related('items__fish_size').get(pk=sale_id)

    if not sale.customer.email:
        if not alternative_contact:
            return 'Receipt not applicable: the sale has no customer email. please at least provide an alternative email to receive the receipt'
        else:
            contact_to_send_to= alternative_contact
    else:
        contact_to_send_to= sale.customer.email

    pdf = ReceiptGenerator().generate_sale_receipt(sale)
    message = EmailMessage(
        subject=f'Fresh Victoria Fish - Sale Receipt #{sale.id}',
        body=f'Hello {sale.customer.name},\n\nPlease find your sale receipt attached.\n\nThank you for shopping at Fresh Victoria Fish.',
        to=[contact_to_send_to],
    )
    message.attach(f'receipt-{sale.id}.pdf', pdf.read(), 'application/pdf')
    message.send(fail_silently=False)
    return f'Receipt emailed to {sale.customer.email}'




    





