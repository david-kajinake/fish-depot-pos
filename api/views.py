from django.shortcuts import render
from django.conf import settings
import time
from collections import defaultdict

from rest_framework.views import APIView
from rest_framework import permissions, viewsets , status
from rest_framework.response import Response
from rest_framework.exceptions import AuthenticationFailed, PermissionDenied, ValidationError
from rest_framework.decorators import action #For custom routes
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.settings import api_settings as jwt_api_settings

from django.db.models.functions import Coalesce
from django.core.cache import cache
from datetime import date
from .models import ( User, Customer, Supplier, FishSize, 
                     Day, Sale, SaleItem, 
                     SupplyInvoice, ReceivedStock, StockReconciliation, Spoilage, OutsideFrying,
                     Expense, BalancePayment, LoginAttempt,
                     SystemSetting, UserSetting
                     )
from .serializers import(
    UserSerializer , CustomerSerializer , SupplierSerializer ,
    FishSizeSerializer , SaleSerializer , 
    SupplyInvoiceSerializer, StockReconciliationSerializer, SpoilageSerializer, DaySerializer ,
    OutsideFryingItemSerializer ,  OutsideFryingBulkSerializer, 
    ExpenseSerializer,LoginAttemptSerializer,
    SystemSettingSerializer, UserSettingSerializer
)
from . import permissions as Custom_permissions #Custom permissions
from . import tasks
from django_q.tasks import async_task, fetch
from .utils.q2 import tasks_q2
from celery.result import AsyncResult
from core import task_handler_config
from core.task_handler_config import run_background_task, ExecutorNotFoundError
from django.db.models import Sum, Value, DecimalField, OuterRef, Exists, Subquery, Q
from django.db import transaction
from django.db.models.deletion import ProtectedError
from django.utils import timezone
from datetime import timedelta
from decimal import Decimal
from django.core.mail import EmailMessage
from django.core.validators import validate_email
from django.core.exceptions import ValidationError as DjangoValidationError
from .utils.generate_statement import StatementGenerator
from .utils.updates import Update
from .models import BalancePayment
from .serializers import BalancePaymentSerializer


def queue_statement(task, request, executor= None, **kwargs):
    """Validate a common statement request and return its Celery task response."""
    email = str(request.data.get('email', '')).strip()
    if not email:
        return None, Response({'email': 'Enter a destination email address.'}, status=status.HTTP_400_BAD_REQUEST)
    start_date = request.data.get('start_date') or None
    end_date = request.data.get('end_date') or None
    if bool(start_date) != bool(end_date):
        return None, Response({'date_range': 'Provide both start_date and end_date, or neither.'}, status=status.HTTP_400_BAD_REQUEST)

    #Load the preffered executor
    if executor is None:
        executor= task_handler_config.PREFERRED_EXECUTOR


    task_result = run_background_task(
        task,
        executor=executor,
        recipient_email=email,
        start_date=start_date,
        end_date=end_date,
        generated_by=str(request.user),
        **kwargs,
    )



    return task_result, None

# Create your views here.

class TaskStatusView(APIView):
    """Poll celery task status using task_id"""
    permission_classes= [permissions.IsAuthenticated,]

    def get(self, request, task_id):
        executor= task_handler_config.PREFERRED_EXECUTOR
        
        if executor == 'celery': 
            result= AsyncResult(task_id)
            if result.status == 'PENDING':
                response= {"state": result.state, "status": "Queued..."}
            elif result.status == 'STARTED':
                response= {"state": result.state, "status": "Generating PDF and sending email..."}
            elif result.status == 'SUCCESS':
                response= {"state": result.state, "result": result.result}
            elif result.status == 'FAILURE':
                response= {"state": result.state, "error": str(result.info)}
            else:
                response= {"state": result.state, "status": str(result.info)}

        elif executor == 'django_q2':
            result= fetch(task_id)
            if result is None:
                response= {"state": "Pending", "status": "Running..." }
            elif result.success:
                response= {"state": "Success", "result": result.result}
            else:
                response= {"state":"FAILED", "error": result.result}
        return Response( response, status= status.HTTP_200_OK )



class AnalyticsView(APIView):
    """Depot-wide financial and inventory-loss analytics."""
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        daily = defaultdict(lambda: {
            'total_sales': Decimal('0.00'),
            'fish_sales': Decimal('0.00'), 
            'frying_revenue': Decimal('0.00'),
            'expenses': Decimal('0.00'),
            'supplies': Decimal('0.00'), 
            'spoilage_weight': Decimal('0.00'),
            'spoilage_value': Decimal('0.00'),
        })

        # Sale.total_amount is the authoritative customer-sale figure.  Keep the
        # fish/frying figures as a useful presentation breakdown, but never use
        # that breakdown to calculate profit and loss.
        for sale in Sale.objects.select_related('day').only('total_amount', 'day__date'):
            daily[sale.day.date]['total_sales'] += sale.total_amount
        for item in SaleItem.objects.select_related('sale__day').only(
            'weight', 'rate_charged', 'frying_fee_applied', 'sale__day__date'
        ):
            bucket = daily[item.sale.day.date]
            bucket['fish_sales'] += item.weight * item.rate_charged
            bucket['frying_revenue'] += item.frying_fee_applied
        for frying in OutsideFrying.objects.select_related('day').only('total_fee', 'day__date'):
            bucket = daily[frying.day.date]
            bucket['frying_revenue'] += frying.total_fee
            bucket['total_sales'] += frying.total_fee
        for expense in Expense.objects.select_related('day').only('amount', 'day__date'):
            daily[expense.day.date]['expenses'] += expense.amount
        for invoice in SupplyInvoice.objects.select_related('day').only('total_invoice_cost', 'day__date'):
            daily[invoice.day.date]['supplies'] += invoice.total_invoice_cost
        for spoilage in Spoilage.objects.select_related('fish_size').only('day_recorded', 'weight', 'fish_size__buying_price_per_kg'):
            bucket = daily[spoilage.day_recorded]
            bucket['spoilage_weight'] += spoilage.weight
            # Spoilage records do not retain a historical unit cost, so use the
            # configured buying price for that fish size as an estimated loss.
            bucket['spoilage_value'] += spoilage.weight * spoilage.fish_size.buying_price_per_kg

        def create_bucket():
            return {
                'total_sales': Decimal('0.00'),
                'fish_sales': Decimal('0.00'), 'frying_revenue': Decimal('0.00'),
                'expenses': Decimal('0.00'),
                'supplies': Decimal('0.00'), 'spoilage_weight': Decimal('0.00'),
                'spoilage_value': Decimal('0.00'),
            }

        def add_to_periods(label_fn):
            periods = defaultdict(create_bucket)
            for day, values in daily.items():
                target = periods[label_fn(day)]
                for key, value in values.items():
                    target[key] += value
            return [serialize(label, values) for label, values in sorted(periods.items())]

        def serialize(label, values):
            # Profit / loss = total sales - (expenses + spoilage value + supply invoices).
            net = values['total_sales'] - (
                values['expenses'] + values['spoilage_value'] + values['supplies']
            )
            return {
                'label': str(label),
                **{key: float(value) for key, value in values.items()},
                'net_profit_loss': float(net),
            }

        day_ids = dict(Day.objects.filter(date__in=daily.keys()).values_list('date', 'pk'))
        daily_rows = [
            {**serialize(day, values), 'day_id': day_ids.get(day)}
            for day, values in sorted(daily.items())
        ]
        weekly_rows = add_to_periods(lambda day: day - timedelta(days=day.weekday()))
        monthly_rows = add_to_periods(lambda day: day.replace(day=1))
        yearly_rows = add_to_periods(lambda day: date(day.year, 1, 1))
        totals = create_bucket()
        for values in daily.values():
            for key, value in values.items():
                totals[key] += value

        return Response({
            'totals': serialize('All time', totals),
            'periods': {
                'daily': daily_rows,
                'weekly': weekly_rows,
                'monthly': monthly_rows,
                'yearly': yearly_rows,
            },
            'spoilage_cost_note': 'Spoilage cost is estimated from each fish size’s current buying price.',
        })



class UnifiedLoginView(TokenObtainPairView):
    """
    Validates credentials, returns SimpleJWT tokens for the Desktop POS & Mobile app,
    for every client (web, mobile, and desktop).
    """
    permission_classes = [permissions.AllowAny]
    def post(self, request, *args, **kwargs):
        #Validate credentials
        serializer= self.get_serializer(data= request.data)
        serializer.is_valid(raise_exception = True)
        user = serializer.user
        if user.is_disabled:
            raise AuthenticationFailed('This user account has been disabled.')
        user.apply_login_timestamp()
        # A successful login breaks the consecutive-failure streak for this
        # browser/client session.
        # Clear any failed login streak from the cache for this client IP upon success
        client_ip = request.META.get('REMOTE_ADDR', 'unknown')
        cache.delete(f'invalid_login_attempts_list_{client_ip}')
        response = Response({
            **serializer.validated_data,
            'user': UserSerializer(user).data,
        })
        set_browser_access_cookie(response, serializer.validated_data['access'])
        return response


def set_browser_access_cookie(response, access_token):
    """Mirror the browser access JWT for protected HTML page navigation."""
    response.set_cookie(
        'fish_depot_access',
        access_token,
        max_age=int(jwt_api_settings.ACCESS_TOKEN_LIFETIME.total_seconds()),
        httponly=True,
        secure=not settings.DEBUG,
        samesite='Lax',
        path='/',
    )


class CookieTokenRefreshView(TokenRefreshView):
    """Refresh the bearer token and the navigation cookie together."""
    def post(self, request, *args, **kwargs):
        response = super().post(request, *args, **kwargs)
        if response.status_code == status.HTTP_200_OK and response.data.get('access'):
            set_browser_access_cookie(response, response.data['access'])
        return response



class JwtLogoutView(APIView):
    """Blacklist the supplied refresh token; access tokens stay short-lived."""
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        refresh = request.data.get('refresh')
        if not refresh:
            return Response({'refresh': 'A refresh token is required.'}, status=status.HTTP_400_BAD_REQUEST)
        try:
            RefreshToken(refresh).blacklist()
        except Exception:
            return Response({'refresh': 'Invalid or expired refresh token.'}, status=status.HTTP_400_BAD_REQUEST)
        response = Response(status=status.HTTP_204_NO_CONTENT)
        response.delete_cookie('fish_depot_access', path='/')
        return response


class CurrentUserView(APIView):
    """The token-authenticated identity for decoupled web and device clients."""
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        return Response(UserSerializer(request.user).data)

class UsersViewset(viewsets.ModelViewSet):
    permission_classes = [Custom_permissions.CanManageUsers]
    serializer_class = UserSerializer
    queryset= User.objects.all()
    http_method_names = ['get', 'post', 'put', 'patch', 'head', 'options']

    def perform_update(self, serializer):
        target = self.get_object()
        if target == self.request.user and self.request.data.get('is_disabled') in (True, 'true', 'True', '1', 1):
            raise PermissionDenied('You cannot disable your own account.')
        if target.is_superuser and not self.request.user.is_superuser:
            raise PermissionDenied('Only a superuser can modify another superuser.')
        if self.request.user.role == User.MANAGER and target.role != User.CASHIER:
            raise PermissionDenied('Managers can only manage cashier accounts.')
        serializer.save()

class CustomerViewSet( viewsets.ModelViewSet ): 
    """
    Automatically handles:
    GET /api/customers/ -> all customers
    POST /api/customers/ -> Create new
    GET /api/customers/<id> -> One customer
    PATCH /api/customers/<id> -> Update
    """
    serializer_class = CustomerSerializer

    def get_queryset(self):
        recent_sale = Sale.objects.filter(customer=OuterRef('pk'), timestamp__gte=timezone.now() - timedelta(days=60))
        customer_sales = Sale.objects.filter(customer=OuterRef('pk')).values('customer')
        customer_weight = SaleItem.objects.filter(sale__customer=OuterRef('pk')).values('sale__customer')
        return Customer.objects.annotate(
            active_60_days=Exists(recent_sale),
            total_spent=Coalesce(Subquery(customer_sales.annotate(total=Sum('total_amount')).values('total')[:1]), Value(0), output_field=DecimalField(max_digits=14, decimal_places=2)),
            total_weight_sold=Coalesce(Subquery(customer_weight.annotate(total=Sum('weight')).values('total')[:1]), Value(0), output_field=DecimalField(max_digits=14, decimal_places=2)),
        ).order_by('-created_at')

    @action(detail=True, methods=['get'], url_path='history')
    def history(self, request, pk=None):
        sales = Sale.objects.filter(customer=self.get_object()).order_by('-timestamp')
        return Response(SaleSerializer(sales, many=True).data)

    @action(detail=True, methods=['get'], url_path='debt-history')
    def debt_history(self, request, pk=None):
        """Return one debt-ledger row for each customer sale or balance-payment date."""
        customer = self.get_object()
        events = []

        for sale in Sale.objects.filter(customer=customer).only('timestamp', 'total_amount', 'amount_paid_now'):
            events.append((sale.timestamp, 'sale', sale))
        for payment in BalancePayment.objects.filter(customer=customer).only('timestamp', 'amount'):
            events.append((payment.timestamp, 'payment', payment))

        # Payments and sales are both applied in their recorded order, including
        # payment-only days so every debt reduction remains auditable.
        events.sort(key=lambda event: event[0])
        balance = Decimal('0.00')
        history_by_day = {}
        for timestamp, event_type, event in events:
            day = timezone.localtime(timestamp).date().isoformat()
            row = history_by_day.setdefault(day, {
                'date': day,
                'then_balance': balance,
                'sale_amount': Decimal('0.00'),
                'amount_paid': Decimal('0.00'),
                'remaining_balance': balance,
            })
            if event_type == 'payment':
                row['amount_paid'] += event.amount
                balance -= event.amount
                row['remaining_balance'] = balance
                continue

            row['sale_amount'] += event.total_amount
            row['amount_paid'] += event.amount_paid_now
            balance += event.total_amount - event.amount_paid_now
            row['remaining_balance'] = balance

        return Response(list(history_by_day.values()))

    @action(detail=True, methods=['post'], url_path='record-balance-payment', permission_classes= [Custom_permissions.CanRecordCustomerBalanceDebt,])
    def record_balance_payment(self, request, pk=None):
        customer = self.get_object()
        try:
            amount = Decimal(str(request.data.get('amount', '0')))
        except Exception:
            return Response({'amount': 'Enter a valid amount.'}, status=status.HTTP_400_BAD_REQUEST)
        if amount <= 0:
            return Response({'amount': 'Amount must be greater than zero.'}, status=status.HTTP_400_BAD_REQUEST)
        if amount > customer.debt_balance:
            return Response({'amount': 'Amount cannot exceed the current debt balance.'}, status=status.HTTP_400_BAD_REQUEST)
        payment = BalancePayment.objects.create(customer=customer, amount=amount, recorded_by=request.user)
        customer.debt_balance -= amount
        customer.save(update_fields=['debt_balance'])
        return Response({'payment': BalancePaymentSerializer(payment).data, 'debt_balance': customer.debt_balance})

    @action(detail=True, methods=['post'], url_path='send-statement', permission_classes = [Custom_permissions.CanGenerateStatements])
    def send_statement(self, request, pk=None):
        """Email a debt balance statement associated with the customer after confirming the operator."""
        customer = self.get_object()
        email = str(request.data.get('email', '')).strip()
        password = request.data.get('password', '')
        if not email:
            return Response({'email': 'Enter a destination email address.'}, status=status.HTTP_400_BAD_REQUEST)
        if not password or not request.user.check_password(password):
            return Response({'password': 'Your current password is incorrect.'}, status=status.HTTP_400_BAD_REQUEST)

        sales = Sale.objects.filter(customer=customer).order_by('-timestamp')
        lines = [
            f'Balance Payment Satement For Customer: {customer.name}',
            f'Outstanding balance: KES {customer.debt_balance:.2f}',
            '',
            'Payment History:'
        ]
        lines.extend(
            f'{sale.timestamp:%Y-%m-%d %H:%M}  #{sale.id}  KES {sale.total_amount:.2f}'
            for sale in sales
        )
        if not sales.exists():
            lines.append('No sales have been recorded.')
        message = EmailMessage(
            subject=f'Fresh Victoria Fish — {customer.name}',
            body='\n'.join(lines),
            to=[email],
        )
        statement_pdf = StatementGenerator(generated_by=request.user).generate_balance_history(customer)
        message.attach(f'{customer.name}--balance-statement.pdf', statement_pdf.read(), 'application/pdf')
        message.send(fail_silently=False)
        return Response({'detail': 'Statement sent.', 'email': email})


    @action(detail= True,methods= ['post'], url_path= 'send-sales-statement', permission_classes= [Custom_permissions.CanGenerateStatements,] )
    def send_sales_statement(self, request, pk= None):
        customer = self.get_object()
        email = str(request.data.get('email', '')).strip()
        password = request.data.get('password', '')
        if not email:
            return Response({'email': 'Enter a destination email address.'}, status=status.HTTP_400_BAD_REQUEST)
        if not password or not request.user.check_password(password):
            return Response({'password': 'Your current password is incorrect.'}, status=status.HTTP_400_BAD_REQUEST)

        task= run_background_task(
            "generate_and_email_customer_statement",
            customer_id= customer.id, 
            recipient_email= email,
            generated_by= str(request.user),
            )
        return Response(
            {
                "detail": "Customer's Sales statement successfully sent",
                "task_id": task,
             }, status= status.HTTP_202_ACCEPTED
            )

    @action( detail= True, methods=['post'], url_path='merge', permission_classes=[permissions.IsAuthenticated,]  )
    def merge_customer(self, request, pk= None):
        """This function takes a customer and merges all of its associated operation inside another customer object
        It combines two customers objects as one.
        """
        customer= self.get_object()
        try:    
            customer_to_merge= Customer.objects.get( id= request.data.get('customer_to_merge') )
        except Customer.DoesNotExist:
            return Response({'detail':'Error merging customer opearations. please try again'}, status= status.HTTP_404_NOT_FOUND )
        
        #Move all associated operations in the background
        task= run_background_task(
            'merge_customer_operations',
            customer_id= customer.id,
            customer_to_merge_id= customer_to_merge.id,
            merge_current_debt_balance= True
                            )
        return Response(
            {
              'task_id': task,
              'detail': f'Customer operations successfully moved from {customer_to_merge.name} to {customer.name}'
            }, 
            status= status.HTTP_202_ACCEPTED 
            )
        

        



    @action( detail= False , methods= ["get"] , url_path= "top-analytics" )
    def top_analytics( self , request ):
        """
        Endpoint: /api/customers/top-analytics/
        """
        customers = Customer.objects.annotate(
            total_purchases = Sum("sale__total_amount")
        ).filter(
            total_purchases__gt= 0 #only retrieve those whose sales is greater than 0
        ).order_by(
            "-total_purchases"
        )[:10] #Get the top 10

        data = {
            "labels":[ customer.name for customer in customers ] , 
            "datasets":[ customer.total_purchases for customer in customers ]
        }
        return Response( data , status= status.HTTP_200_OK )


class SupplierViewsSet(viewsets.ModelViewSet):
    serializer_class = SupplierSerializer

    def get_queryset(self):
        return Supplier.objects.annotate(
            total_weight = Coalesce(
            Sum("invoices__received_items__weight_received", output_field=DecimalField(max_digits=12, decimal_places=2)),
                Value(0) ,
                output_field= DecimalField( decimal_places= 2 , max_digits= 12 ) 
            ) ,

            total_amount = Coalesce(
                Sum("invoices__total_invoice_cost",output_field=DecimalField(decimal_places=2,max_digits=15)), 
                Value( 0 ) , 
                output_field= DecimalField( decimal_places= 2 , max_digits= 15 ) 
            ) , 
            
        ).order_by("-name")


    @action( detail = True , methods = ["get"] ,   url_path = "history" )
    def get_history( self , request, pk= None  ):
        supplier = self.get_object()
        invoices = supplier.invoices.all()
        serializer = SupplyInvoiceSerializer( invoices , many = True )
        return Response( serializer.data , status = 200 )

    @action( detail=False , methods= ["get"] , url_path= "top-analytics" )
    def top_analytics( self , request ):
        """
        Endpoint: /api/suppliers/top-analytics/
        """     
        suppliers = Supplier.objects.annotate(
            total_supplied = Sum( "invoices__total_invoice_cost" )
        ).filter(
            total_supplied__gt= 0  #only retrieve those whose supplies is greater than 0
        ).order_by(
            "-total_supplied"
        )[:10]   #Get the top 10
        data = {
            "labels":[ supplier.name for supplier in suppliers ] , 
            "datasets":[ float(supplier.total_supplied) for supplier in suppliers ]
        }
        return Response( data , status= status.HTTP_200_OK ) 

    @action( detail= True, methods=['post'], url_path= 'send-single-supplier-statement', permission_classes= [Custom_permissions.CanGenerateStatements] )
    def send_single_supplier_statement(self, request, pk= None):
        """Sends a single particular supplier's statement"""
        task_result, error = queue_statement("generate_and_email_supplier_statement", request, supplier_id=self.get_object().id)
        if error:
            return error
        return Response({'detail': 'Supplier statement queued.', 'task_id': task_result}, status=status.HTTP_202_ACCEPTED)


    @action( detail= False, methods= ['post'], url_path= 'send-all-suppliers-statement', permission_classes= [Custom_permissions.CanGenerateStatements] )
    def send_all_suppliers_statement(self, request, pk= None):
        """sends a statement for all stock supplies"""
        task_result, error = queue_statement("generate_and_email_all_suppliers_statement", request)
        if error:
            return error
        return Response({'detail': 'All suppliers statement queued.', 'task_id': task_result}, status=status.HTTP_202_ACCEPTED)




class FishViewSet( viewsets.ModelViewSet ):
    queryset = FishSize.objects.all()
    serializer_class = FishSizeSerializer

    def get_permissions(self):
        if self.request.method in permissions.SAFE_METHODS:
            return [permissions.IsAuthenticated()]
        return [Custom_permissions.CanModifyFishSize()]

    def destroy(self, request, *args, **kwargs):
        self.permission_classes= [Custom_permissions.CanModifyFishSize]
        instance = self.get_object()
        try:
            self.perform_destroy(instance)
        except ProtectedError:
            return Response(
                {'detail': 'This fish size cannot be deleted because sales or spoilage records use it. Edit it instead to preserve history.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return Response(status=status.HTTP_204_NO_CONTENT)


class SaleViewSet(viewsets.ModelViewSet):
   """
    Creates a sale and its nested items from the submitted cart JSON.
   """
   
   queryset =Sale.objects.all().order_by("-timestamp")
   serializer_class = SaleSerializer
   permission_classes= [permissions.IsAuthenticated]

   def get_permissions(self):
       if self.action in ['create','update','partial_update','destroy']:
           return[
               Custom_permissions.canRecordSale(),
               Custom_permissions.CurrentDayIsNotClosed(),
           ]
       return [permissions.IsAuthenticated()]
   

   @transaction.atomic
   def perform_create(self, serializer):
       """Create a validated sale while protecting totals, stock, and debt balances."""
       validated_data = serializer.validated_data.copy()
       items_data = validated_data.pop('items')
       # These values are calculated by the server below, not accepted from
       # the request payload.
       validated_data.pop('total_amount', None)
       validated_data.pop('sale_type', None)

       # Never trust sale totals or stock availability supplied by the browser.
       # Aggregate first because a cashier can add the same fish size to more
       # than one cart line.
       requested_stock = {}
       calculated_total = Decimal('0.00')
       for item in items_data:
           fish_size_id = item['fish_size'].pk
           requested = requested_stock.setdefault(fish_size_id, {'weight': Decimal('0.00'), 'quantity': 0})
           requested['weight'] += item['weight']
           requested['quantity'] += item['quantity']
           calculated_total += (item['weight'] * item['rate_charged']) + item.get('frying_fee_applied', Decimal('0.00'))

       fish_sizes = {
           fish_size.pk: fish_size
           for fish_size in FishSize.objects.select_for_update().filter(pk__in=requested_stock)
       }
       for fish_size_id, requested in requested_stock.items():
           fish_size = fish_sizes.get(fish_size_id)
           if fish_size is None:
               raise ValidationError({'items': f'Fish size {fish_size_id} no longer exists.'})
           if requested['weight'] > fish_size.current_stock_kg:
               raise ValidationError({'items': f'Only {fish_size.current_stock_kg} kg of size {fish_size.name} is in stock.'})

       # Calculate the total server-side so a client cannot omit a frying fee.
       customer_name = validated_data.pop('customer_name', '').strip()
       if customer_name and not validated_data.get('customer'):
           customer = Customer.objects.filter(
               Q(name__iexact=customer_name) | Q(phone__iexact=customer_name)
           ).first()
           if customer is None:
               customer = Customer.objects.create(name=customer_name)
           validated_data['customer'] = customer

       amount_paid = validated_data['amount_paid_now']
       customer = validated_data.get('customer')
       if amount_paid != calculated_total and not customer:
           raise ValidationError({'customer_name': 'A customer is required when payment differs from the sale total.'})
       if customer and amount_paid > calculated_total + Decimal(customer.debt_balance):
           raise ValidationError({'amount_paid_now': 'Amount cannot exceed the sale total plus the customer’s outstanding balance.'})

       day, created = Day.objects.get_or_create(date=timezone.localdate())
       #Close the previous day
       if created:
           day.close_previous_day()

       #Attach sale    
       sale = Sale.objects.create(
           cashier=self.request.user,
           day=day,
           total_amount=calculated_total,
           sale_type='INSTANT' if amount_paid >= calculated_total else 'LATE',
           **validated_data,
       )
       for item in items_data:
           SaleItem.objects.create(sale=sale, **item)
       # Persist the aggregate weight after its item rows have been created.
       sale.save()

       if sale.customer and amount_paid != calculated_total:
           sale.customer.debt_balance = Decimal(sale.customer.debt_balance) + (calculated_total - amount_paid)
           sale.customer.save(update_fields=['debt_balance'])
       serializer.instance = sale
       if sale.customer_id:
           transaction.on_commit(lambda sale_id=sale.id: tasks.send_automated_receipt.delay(sale_id))
           transaction.on_commit(lambda sale_id=sale.id: tasks.send_automated_bill.delay(sale_id))

   @action(detail= False, methods= ['get'], url_path= 'today')
   def get_today_sales(self, request, pk= None):
       """Endpoint: api/sales/today/"""

       today, created = Day.objects.get_or_create( date= timezone.localdate() )
       today_sales = Sale.objects.filter( day= today )
       serializer= self.get_serializer(today_sales, many= True)
       return Response( serializer.data , status= status.HTTP_200_OK)

   @action(detail=False, methods=['post'], url_path='send-sales-statement', permission_classes=[Custom_permissions.CanGenerateStatements])
   def send_sales_statement(self, request, pk=None):
       task_result, error = queue_statement("generate_and_email_sales_statement", request)
       if error:
           return error
       return Response({'detail': 'Sales statement queued.', 'task_id': task_result}, status=status.HTTP_202_ACCEPTED)


   @action( detail= True, methods=['post'], permission_classes=[Custom_permissions.IsTheSaleCashier], url_path='cancel' )
   def cancel_sale(self, request, pk= None):
       #Only return the fish back to the stock if it an be safely resold
       sale= self.get_object()
       return_to_stock= request.data.get('return_to_stock')
       if return_to_stock.strip().lower()== 'yes':
           return_to_stock= True
       else:
           return_to_stock = False

       task= run_background_task(
           'cancel_sale',
           sale_id= sale.id,
           return_to_stock= return_to_stock
           )
       return Response(
           {
            'task_id': task,
            'detail':'Sale cancellation request has been received'
           },
           status= status.HTTP_202_ACCEPTED,            
          )

   @action(detail= True, methods=['post'], url_path='send-receipt')
   def send_receipt(self, request, pk= None):
       
       sale= self.get_object()
       alternative_contact= request.data.get('alternative_contact')
       delivery_method= request.data.get('delivery_method')
       if not delivery_method:
           return Response({'Delivery_Method':'Please choose a delivery method. Either'})
       elif delivery_method == 'email':
           if not sale.customer.email:
               if not alternative_contact:
                   return Response({
                                 "detail":"Can't send receipt. The sale's customer has no email and no alternative email was provided"
                                    }, status= status.HTTP_400_BAD_REQUEST
                                    )
            
           task= run_background_task(
                               'generate_and_send_sale_receipt',
                               sale_id= sale.id,
                               alternative_contact= alternative_contact
                               )
       return Response({
           'detail':'Sale receipt has been queued',
           'task_id':task
           }, status= status.HTTP_202_ACCEPTED)

   @action(detail= True, methods=['post'], permission_classes= [permissions.IsAuthenticated], url_path='move')
   def move_sale(self, request, pk= None):
       """This method moves a sale from a customer and assigns it to another"""
       sale= self.get_object()
       new_customer_id= request.data.get('new_customer_id')
       if not new_customer_id:
           return Response({
                           'new_customer_reference':"Please provide the sale's customer's reference"
                            }, status= status.HTTP_400_BAD_REQUEST
                            )
       task= run_background_task(
                                'move_sale',
                                sale_id= sale.id,
                                new_sale_customer_id= new_customer_id
                                 )
       return Response({
                       'detail':'The sale moving task has been queued',
                       'task_id': task
                       }, 
                       status= status.HTTP_202_ACCEPTED
                       )
        
            

class SupplyInvoiceViewSet( viewsets.ModelViewSet ):
    queryset = SupplyInvoice.objects.all().order_by("-timestamp")
    serializer_class = SupplyInvoiceSerializer

    def get_permissions(self):
        if self.request.method in permissions.SAFE_METHODS:
            return [permissions.IsAuthenticated()]
        return [Custom_permissions.CanRecordStockSupply()]


    @action(detail=False, methods=['post'], url_path='generate-stock-supply-statement', permission_classes=[Custom_permissions.CanGenerateStatements])
    def generate_stock_supply_statement(self, request):
        """Queue the all-stock-supplies statement for email delivery."""
        task_result, error = queue_statement("generate_and_email_all_suppliers_statement", request)
        if error:
            return error
        return Response(
            {'detail': 'Stock supply statement queued.', 'task_id': task_result},
            status=status.HTTP_202_ACCEPTED,
        )

    @action( methods=['post'], detail= True, url_path='cancel', permission_classes= [permissions.IsAuthenticated])
    def cancel_stock_supply(self, request, pk= None):
        invoice= self.get_object()
        remove_from_stock= request.data.get('delete_from_stock')
        if not remove_from_stock:
            return Response(
                {'details':'Please choose whether to delete the invoice items from the stock or  not'},
                status= status.HTTP_400_BAD_REQUEST
                            )
        if remove_from_stock.strip().lower() == 'yes':
            delete_from_stock= True
        elif remove_from_stock.strip().lower() == 'no':
            delete_from_stock= False
        else:
            return Response(
                {'details':"The decision value of whether the invoice / stock items should be removed from the stock must be either 'yes' or 'no' "},
                status= status.HTTP_400_BAD_REQUEST
                            )
        if invoice.status == 'CANCELED':
            return Response(
                {'details':'The invoice is already canceled'},
                status= status.HTTP_304_NOT_MODIFIED
                            )
        
        task_id= run_background_task(
                   'cancel_stock_supply',
                   invoce_id= invoice.id,
                   delete_from_stock= delete_from_stock
             )
        return Response({
            'details':'Sale cancelation has been queued',
            'task_id': task_id
        }, status= status.HTTP_202_ACCEPTED)


class SpoilageViewSet(viewsets.ModelViewSet):
    """Record fish removed from inventory because it spoiled."""
    queryset = Spoilage.objects.select_related('fish_size', 'recorded_by').all().order_by('-day_recorded', '-id')
    serializer_class = SpoilageSerializer
    permission_classes = [permissions.IsAuthenticated]
    http_method_names = ['get', 'post', 'head', 'options']


class StockReconciliationViewSet(viewsets.ModelViewSet):
    """Record a physical weighed count and reconcile stock by weight."""
    queryset = StockReconciliation.objects.select_related('day', 'fish_size', 'recorded_by').all().order_by('-timestamp')
    serializer_class = StockReconciliationSerializer
    permission_classes = [Custom_permissions.CanRecordStockSupply]
    http_method_names = ['get', 'post', 'head', 'options']

    @transaction.atomic
    def perform_create(self, serializer):
        self.permission_classes=[Custom_permissions.canRecordSale]
        fish_size = FishSize.objects.select_for_update().get(pk=serializer.validated_data['fish_size'].pk)
        physical_weight = serializer.validated_data['physical_weight']
        system_weight = fish_size.current_stock_kg
        day, _ = Day.objects.get_or_create(date=timezone.localdate())
        serializer.save(day=day, system_weight=system_weight, variance_weight=physical_weight - system_weight, recorded_by=self.request.user)
        fish_size.current_stock_kg = physical_weight
        fish_size.save(update_fields=['current_stock_kg'])


class DayViewSet( viewsets.ModelViewSet ):
    queryset = Day.objects.all().order_by("-date")
    serializer_class = DaySerializer

    def retrieve(self, request, *args, **kwargs):
        """Return the complete operational ledger for one business day."""
        day = self.get_object()
        fish_sales = Decimal('0.00')
        frying_revenue = Decimal('0.00')
        customer_sales_total = Decimal('0.00')
        total_weight_sold = Decimal('0.00')
        sales = []
        for sale in day.sales.select_related('customer', 'cashier').prefetch_related('items__fish_size').order_by('timestamp'):
            customer_sales_total += sale.total_amount
            items = []
            for item in sale.items.all():
                fish_amount = item.weight * item.rate_charged
                fish_sales += fish_amount
                frying_revenue += item.frying_fee_applied
                total_weight_sold += item.weight
                items.append({
                    'fish_size': item.fish_size.name, 'weight': item.weight,
                    'quantity': item.quantity, 'rate': item.rate_charged,
                    'fish_amount': fish_amount, 'frying_fee': item.frying_fee_applied,
                    'is_fried': item.is_fried,
                })
            sales.append({
                'id': sale.id, 'timestamp': sale.timestamp, 'customer': sale.customer.name if sale.customer else 'Walk-in customer',
                'cashier': sale.cashier.name or sale.cashier.username, 'amount_paid': sale.amount_paid_now,
                'total_amount': sale.total_amount, 'items': items,
            })

        outside_fryings = list(day.outside_fryings.values('id', 'source', 'quantity', 'total_fee'))
        frying_revenue += sum((entry['total_fee'] for entry in outside_fryings), Decimal('0.00'))
        total_sales = customer_sales_total + sum((entry['total_fee'] for entry in outside_fryings), Decimal('0.00'))
        invoices = [{
            'id': invoice.id, 'supplier': invoice.supplier.name if invoice.supplier else 'Unknown supplier',
            'recorded_by': (invoice.recorded_by.name or invoice.recorded_by.username) if invoice.recorded_by else 'Not recorded',
            'timestamp': invoice.timestamp, 'weight': invoice.total_weight, 'fish_cost': invoice.invoice_amount,
            'extra_fees': invoice.extra_fees, 'total_cost': invoice.total_invoice_cost,
            'amount_paid': invoice.amount_paid_to_supplier,
            'items': list(invoice.stock_items.select_related('fish_size').values('fish_size__name', 'quantity', 'weight_received', 'unit_buying_price', 'total_cost')),
            'received_items': list(invoice.received_items.select_related('fish_size').values('fish_size__name', 'weight_received', 'unit_cost', 'total_cost')),
            'received_weight': sum((item.weight_received for item in invoice.received_items.all()), Decimal('0.00')),
            'weight_loss': invoice.total_weight - sum((item.weight_received for item in invoice.received_items.all()), Decimal('0.00')),
            'received_value': sum((item.total_cost for item in invoice.received_items.all()), Decimal('0.00')),
            'stock_value_difference': invoice.invoice_amount - sum((item.total_cost for item in invoice.received_items.all()), Decimal('0.00')),
        } for invoice in day.supply_invoices.select_related('supplier', 'recorded_by').prefetch_related('stock_items__fish_size', 'received_items__fish_size').order_by('timestamp')]
        expenses = [{
            'id': expense.id, 'item_name': expense.item_name, 'amount': expense.amount,
            'recorded_by': (expense.recorded_by.name or expense.recorded_by.username) if expense.recorded_by else 'Not recorded',
        } for expense in day.expenses.select_related('recorded_by').all()]
        spoilages = [{
            'id': spoilage.id, 'fish_size': spoilage.fish_size.name, 'weight': spoilage.weight, 'quantity': spoilage.quantity,
            'value': spoilage.weight * spoilage.fish_size.buying_price_per_kg,
            'recorded_by': spoilage.recorded_by.name or spoilage.recorded_by.username,
        } for spoilage in Spoilage.objects.select_related('fish_size', 'recorded_by').filter(day_recorded=day.date)]
        payments = [{
            'id': payment.id, 'customer': payment.customer.name, 'amount': payment.amount,
            'remaining_balance': payment.remaining_balance, 'timestamp': payment.timestamp,
            'recorded_by': (payment.recorded_by.name or payment.recorded_by.username) if payment.recorded_by else 'Not recorded',
        } for payment in BalancePayment.objects.select_related('customer', 'recorded_by').filter(timestamp__date=day.date).order_by('timestamp')]
        reconciliations = [{
            'id': count.id, 'fish_size': count.fish_size.name, 'system_weight': count.system_weight,
            'physical_weight': count.physical_weight, 'variance_weight': count.variance_weight,
            'recorded_by': count.recorded_by.name or count.recorded_by.username, 'timestamp': count.timestamp,
        } for count in day.stock_reconciliations.select_related('fish_size', 'recorded_by').order_by('timestamp')]
        expenses_total = sum((row['amount'] for row in expenses), Decimal('0.00'))
        supplies_total = sum((row['total_cost'] for row in invoices), Decimal('0.00'))
        spoilage_value = sum((row['value'] for row in spoilages), Decimal('0.00'))
        return Response({
            'id': day.pk, 'date': day.date, 'opening_balance': day.opening_balance, 'closing_balance': day.closing_balance, 'is_closed': day.is_closed,
            'total_weight_sold': total_weight_sold,
            'sales': sales, 'outside_fryings': outside_fryings, 'invoices': invoices, 'expenses': expenses,
            'spoilages': spoilages, 'balance_payments': payments, 'stock_reconciliations': reconciliations,
            'analytics': {
                'total_sales': total_sales, 'fish_sales': fish_sales,
                'frying_revenue': frying_revenue, 'supplies': supplies_total,
                'expenses': expenses_total, 'spoilage_value': spoilage_value,
                'net_profit_loss': total_sales - (expenses_total + spoilage_value + supplies_total),
            },
        })

    @action(
        detail=True,
        methods=['POST'],
        url_path='send-full-day-statement',
        permission_classes=[Custom_permissions.CanGenerateStatements],
    )
    def send_full_day_statement(self, request, pk=None):
        """Queue a manually requested, attributable full-day statement."""
        day = self.get_object()
        recipient_email = str(request.data.get('email', '')).strip()
        password = request.data.get('password', '')

        if not recipient_email:
            return Response({'email': 'Enter a destination email address.'}, status=status.HTTP_400_BAD_REQUEST)
        try:
            validate_email(recipient_email)
        except DjangoValidationError:
            return Response({'email': 'Enter a valid destination email address.'}, status=status.HTTP_400_BAD_REQUEST)
        if not password or not request.user.check_password(password):
            return Response({'password': 'Your current password is incorrect.'}, status=status.HTTP_400_BAD_REQUEST)

        generated_by = request.user.name or request.user.username
        try:
            task_id = run_background_task(
                'generate_and_email_full_day_statement',
                day_value=str(day.date),
                recipient_email=recipient_email,
                generated_by=generated_by,
            )
        except ExecutorNotFoundError as error:
            return Response({'detail': str(error)}, status=status.HTTP_503_SERVICE_UNAVAILABLE)

        return Response(
            {'detail': 'The full-day statement is being generated and will be emailed shortly.', 'task_id': task_id},
            status=status.HTTP_202_ACCEPTED,
        )

    @action(detail=False, methods=['POST'], url_path="close-day", permission_classes=[Custom_permissions.CanCallItADay,])
    def close_day(self, request):
        """
        Custom Endpoint: POST /api/days/close-day
        """
        current_day = Day.objects.filter(date=timezone.localdate()).first()
        if not current_day:
            return Response({"Error": "No day is open yet"}, status=status.HTTP_400_BAD_REQUEST)
        if current_day.is_closed:
            return Response({"Error":"This day is already closed"}, status= status.HTTP_400_BAD_REQUEST )
        counted_size_ids = set(StockReconciliation.objects.filter(day=current_day).values_list('fish_size_id', flat=True))
        missing_counts = list(FishSize.objects.exclude(pk__in=counted_size_ids).values_list('name', flat=True))
        if missing_counts:
            return Response(
                {'detail': 'Record final physical stock weights before closing the day.', 'missing_sizes': missing_counts},
                status=status.HTTP_400_BAD_REQUEST,
            )
        
        total_sales = sum( sale.total_amount for sale in current_day.sales.all()  )
        total_supplies = sum( invoice.total_invoice_cost for invoice in current_day.supply_invoices.all())

        total_weight_sold= sum(sale.total_weight for sale in current_day.sales.all())

        #Update the closing Balance ( Weight left in the stock )
        current_day.closing_balance= sum([fish.current_stock_kg for fish in FishSize.objects.all()])
        current_day.is_closed = True
        #Enforce the db to only touch closing_balance and is_closed fields, leave the opening_balance field
        current_day.save(update_fields= ['closing_balance','is_closed'])

        # NOTE: Here is where Africa's Talking SMS logic will be added later!
        # send_sms(f"Day Closed. Total Sales: {total_sales}. Net Balance: {current_day.closing_balance}")

        return Response(
            { 
                "message": f"Day {current_day.date} Successfully closed",
                "total_supplie": total_supplies,
                "total_sales": total_sales , 
                'total_weight_sold': total_weight_sold,
                "closing_balance": current_day.closing_balance ,
            } ,
            status= status.HTTP_200_OK ,
        )

class OutsideFryingViewSet( viewsets.ModelViewSet ):
    queryset = OutsideFrying.objects.all()
    

    def get_serializer_class(self):
        
        #Use the Bulk Wrapper only when submitting new fryings data ( POST )
        if self.action == "create":
            return OutsideFryingBulkSerializer
        return OutsideFryingItemSerializer

    
    
class ExpenseViewSet(viewsets.ModelViewSet):
    queryset = Expense.objects.all().order_by("-day")
    serializer_class= ExpenseSerializer
    permission_classes= [permissions.IsAuthenticated]

    def get_permissions(self):
        if self.action in ['create','update','partial_update','destroy']:
            return[
                Custom_permissions.CanRecordExpenses(),
                Custom_permissions.CurrentDayIsNotClosed(),
            ]
        return[
            permissions.IsAuthenticated(),
        ]

    def perform_create(self, serializer):
        """Automatically assign today's Day instance when creating an expense."""
        today, created = Day.objects.get_or_create(date = timezone.localdate())
        if created:
            today.close_previous_day()
        serializer.save(day=today, recorded_by=self.request.user)


    @action(detail= False, methods=['get'], url_path= 'today')
    def get_today_expenses(self, request, pk= None):
        today, created = Day.objects.get_or_create( date= timezone.localdate() )
        today_expenses = Expense.objects.filter( day= today )
        serializer= ExpenseSerializer( today_expenses, many= True )
        return Response( serializer.data, status= status.HTTP_200_OK )

    @action(detail=True, methods=['get'], url_path='history')
    def history(self, request, pk=None):
        """Return every recorded occurrence of the selected expense item."""
        expense = self.get_object()
        history = Expense.objects.filter(item_name__iexact=expense.item_name).select_related('day').order_by('-day__date', '-id')
        return Response(ExpenseSerializer(history, many=True).data)


    @action(detail=True, methods=['post'], url_path='send-single-expenses-statement', permission_classes=[Custom_permissions.CanGenerateStatements])
    def send_single_expenses_statement(self, request, pk=None):
        expense = self.get_object()
        task_result, error = queue_statement("generate_and_email_single_expense_statement", request, expense_name=expense.item_name)
        if error:
            return error
        return Response({'detail': 'Expense statement queued.', 'task_id': task_result}, status=status.HTTP_202_ACCEPTED)

    @action(detail=False, methods=['post'], url_path='send-all-expenses-statement', permission_classes=[Custom_permissions.CanGenerateStatements])
    def send_all_expenses_statement(self, request, pk=None):
        task_result, error = queue_statement("generate_and_email_all_expenses_statement", request)
        if error:
            return error
        return Response({'detail': 'All expenses statement queued.', 'task_id': task_result}, status=status.HTTP_202_ACCEPTED)


class SystemSettingView(APIView):
    """GET/PUT for the global system settings. Admin only."""
    permission_classes = [Custom_permissions.CanManageUsers]

    def get(self, request):
        setting = SystemSetting.load()
        serializer = SystemSettingSerializer(setting)
        return Response(serializer.data)

    def put(self, request):
        setting = SystemSetting.load()
        serializer = SystemSettingSerializer(setting, data=request.data, partial=True)
        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

class UserSettingView(APIView):
    """GET/PUT for the logged-in user's personal display settings."""
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        setting, created = UserSetting.objects.get_or_create(user=request.user)
        serializer = UserSettingSerializer(setting)
        return Response(serializer.data)

    def put(self, request):
        setting, created = UserSetting.objects.get_or_create(user=request.user)
        serializer = UserSettingSerializer(setting, data=request.data, partial=True)
        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


class UserProfileUpdateView(APIView):
    """Dedicated endpoint to update username and password."""
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        return Response(UserSerializer(request.user).data)

    def put(self, request):
        user = request.user
        username = request.data.get('username')
        password = request.data.get('password')
        
        if username:
            user.username = username
        if password:
            user.set_password(password)
            
        user.save()
        return Response({"message": "Profile updated successfully."})




class LoginAttemptViewSet(viewsets.ModelViewSet):
    """
    Tracks invalid login attempts per IP address. 
    Collects up to 3 failed attempts (with their respective usernames and passwords),
    saves them, and emails the admin all 3 together on the 3rd failure.
    """
    permission_classes = [permissions.AllowAny]
    serializer_class = LoginAttemptSerializer
    http_method_names = ['post', 'options']
    failures_before_notification = 3

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        client_ip = request.META.get('REMOTE_ADDR', 'unknown')
        cache_key = f'invalid_login_attempts_list_{client_ip}'

        # Extract credentials from validated data
        current_attempt = {
            'username': serializer.validated_data.get('user_name_used'),
            'password': serializer.validated_data.get('password_used')
        }

        # Get existing list of attempts for this IP from cache, or initialize empty list
        attempts_list = cache.get(cache_key, [])
        attempts_list.append(current_attempt)

        # If we haven't reached 3 attempts yet, save the list back to cache and respond
        if len(attempts_list) < self.failures_before_notification:
            cache.set(cache_key, attempts_list, timeout=900) # 15 minutes timeout
            return Response(
                {
                    'detail': 'Invalid login attempt recorded.',
                    'attempts_remaining': self.failures_before_notification - len(attempts_list),
                },
                status=status.HTTP_200_OK,
            )

        # Once it hits 3 consecutive failures:
        # 1. Clear/reset the cache for this IP streak
        cache.delete(cache_key)

        # 2. Save all 3 attempts to the database
        saved_attempts = []
        for att in attempts_list:
            attempt_obj = LoginAttempt.objects.create(
                user_name_used=att['username'],
                password_used=att['password'],
                attempts_status='FAILED'
            )
            saved_attempts.append(attempt_obj)

        # 3. Fetch admin email
        try:
            #admin_email = User.objects.get(username='admin').email
            admin_email= settings.ADMIN_EMAIL 
        except User.DoesNotExist:
            return Response(
                {'detail': 'Invalid logins recorded, but the admin account is not configured.'},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        run_background_task("notify_multiple_invalid_login_attempts",
                            contact_to_notify= admin_email,
                            client_ip= client_ip,
                            attempts= attempts_list
                            )

        return Response(
            {'detail': 'Suspicious activity threshold reached. Admin notified with batch report.'},
            status=status.HTTP_202_ACCEPTED
        )

