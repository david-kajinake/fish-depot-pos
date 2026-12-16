from rest_framework import serializers
from django.db import transaction
from django.utils import timezone
from django.core.validators import validate_email
from django.core.exceptions import ValidationError as DjangoValidationError
from decimal import Decimal
from .models import ( User, Customer, Supplier,
                      FishSize, Day, Sale, SaleItem, 
                      SupplyInvoice, FishStock, ReceivedStock, StockReconciliation, Spoilage,
                      OutsideFrying, BalancePayment, 
                      Expense, LoginAttempt,
                      SystemSetting, UserSetting
                    )

class UserSerializer(serializers.ModelSerializer):
    password = serializers.CharField(write_only=True, required=False, allow_blank=False, min_length=8)

    class Meta:
        model = User
        fields = [ "id" , "username" , "name" , 
                  "role" , "phone" , "email", 
                  "is_staff", "is_superuser", 'can_call_it_a_day', 
                  'can_record_sale', 'can_record_stock_supply', 'can_modify_fish_size',
                  'can_record_expenses', 'can_record_customer_balance_debt_payment',
                  'can_send_messages_to_customers', 'can_edit_customers_info',
                  'can_edit_suppliers_info', 'can_generate_statements',
                  'is_disabled', 'password' ]
        read_only_fields = ['id', 'is_staff', 'is_superuser']

    def validate_role(self, value):
        request = self.context.get('request')
        if request and not request.user.is_superuser and request.user.role == User.MANAGER and value != User.CASHIER:
            raise serializers.ValidationError('Managers can only create or assign cashier accounts.')
        return value

    def create(self, validated_data):
        password = validated_data.pop('password', None)
        user = User(**validated_data)
        if password:
            user.set_password(password)
        else:
            user.set_unusable_password()
        user.save()
        return user

    def update(self, instance, validated_data):
        password = validated_data.pop('password', None)
        for field, value in validated_data.items():
            setattr(instance, field, value)
        if password:
            instance.set_password(password)
        instance.save()
        return instance

class CustomerSerializer( serializers.ModelSerializer ):
    active_60_days = serializers.BooleanField(read_only=True)
    total_spent = serializers.DecimalField(max_digits=14, decimal_places=2, read_only=True)
    total_weight_sold = serializers.DecimalField(max_digits=14, decimal_places=2, read_only=True)
    class Meta:
        model = Customer
        fields = ["id", "name", "phone", "email", "debt_balance", "is_active", "created_at", "active_60_days", "total_spent", "total_weight_sold"]


class BalancePaymentSerializer(serializers.ModelSerializer):
    class Meta:
        model = BalancePayment
        fields = ["id", "customer", "amount", "timestamp"]

        
class FishSizeSerializer( serializers.ModelSerializer ):
    def validate(self, attrs):
        if self.instance and 'current_stock_kg' in attrs:
            raise serializers.ValidationError({'current_stock_kg': 'Use a physical stock update to change available weight.'})
        for field in ('current_stock_kg', 'buying_price_per_kg', 'retail_price_per_kg', 'wholesale_price_per_kg', 'frying_fee'):
            value = attrs.get(field)
            if value is not None and value < 0:
                raise serializers.ValidationError({field: 'Enter zero or a positive value.'})
        return attrs

    class Meta:
        model = FishSize
        fields = "__all__"
        read_only_fields = ['id']




class SaleItemsSerializer( serializers.ModelSerializer ):
    #Include the fish_size name for the UI, but keep the ID for the database
    fish_size_name = serializers.ReadOnlyField( source = 'fish_size.name' )
    class Meta:
        model = SaleItem
        fields = [ 'id', 'fish_size', 'fish_size_name', 'weight', 'quantity', 'rate_charged', 'is_fried', 'frying_fee_applied', ]
            



class SaleSerializer(serializers.ModelSerializer):
    items = SaleItemsSerializer( many = True )
    customer_name = serializers.CharField(required=False, allow_blank=True, write_only=True)
    customer_display_name = serializers.ReadOnlyField(source='customer.name')
    cashier = serializers.PrimaryKeyRelatedField( read_only = True )
    cashier_display_name= serializers.ReadOnlyField(source= 'cashier.name')
    day = serializers.PrimaryKeyRelatedField( read_only = True )
    
    class Meta:
        model = Sale
        fields = [ 'id', 'day' , 'cashier','cashier_display_name', 'customer' , 'customer_name', 'customer_display_name', 'sale_type' , 'total_amount' ,'total_weight','amount_paid_now' , 'timestamp' , 'items'  ]


class FishStockSerializer(serializers.ModelSerializer):
    fish_size_name = serializers.ReadOnlyField( source = 'fish_size.name'  )
    #Map the incoming frontend names ( weight , rate ) to the frontend names
    weight = serializers.DecimalField( source = 'weight_received' , max_digits= 10 , decimal_places= 2 )
    rate = serializers.DecimalField( source = 'unit_buying_price' , max_digits= 10 , decimal_places= 2 )

    class Meta:
        model = FishStock 
        #total_cost is read-only because our models.py automatically calculates it  
        #Notice we use the mapped names here so DRF understands the fronend payload 
        fields = ['id','fish_size','fish_size_name',
                  'quantity', 'weight', 
                  'rate', 'total_cost'  
                 ]
        read_only_fields = ['total_cost']


class ReceivedStockSerializer(serializers.ModelSerializer):
    fish_size_name = serializers.ReadOnlyField(source='fish_size.name')
    weight = serializers.DecimalField(source='weight_received', max_digits=10, decimal_places=2)
    rate = serializers.DecimalField(source='unit_cost', max_digits=10, decimal_places=2)

    class Meta:
        model = ReceivedStock
        fields = ['id', 'fish_size', 'fish_size_name', 'weight', 'rate', 'total_cost', 'claimed_weight', 'weight_loss', 'recorded_by', 'timestamp']
        read_only_fields = ['id', 'total_cost', 'claimed_weight', 'weight_loss', 'recorded_by', 'timestamp']


class StockReconciliationSerializer(serializers.ModelSerializer):
    fish_size_name = serializers.ReadOnlyField(source='fish_size.name')
    recorded_by_name = serializers.ReadOnlyField(source='recorded_by.name')

    class Meta:
        model = StockReconciliation
        fields = ['id', 'day', 'fish_size', 'fish_size_name', 'system_weight', 'physical_weight', 'variance_weight', 'recorded_by', 'recorded_by_name', 'timestamp']
        read_only_fields = ['id', 'day', 'system_weight', 'variance_weight', 'recorded_by', 'timestamp']


class SupplyInvoiceSerializer( serializers.ModelSerializer ):

        #stock_items must match the related_name we set in models.py
        stock_items = FishStockSerializer( many= True )
        received_items = ReceivedStockSerializer(many=True)
        supplier_name = serializers.ReadOnlyField( source= 'supplier.name' )
        recorded_by_name = serializers.ReadOnlyField(source='recorded_by.name')
        received_total_weight = serializers.SerializerMethodField()
        weight_loss = serializers.SerializerMethodField()
        received_total_value = serializers.SerializerMethodField()
        stock_value_difference = serializers.SerializerMethodField()

        def get_received_total_weight(self, invoice):
            return sum((item.weight_received for item in invoice.received_items.all()), Decimal('0.00'))

        def get_weight_loss(self, invoice):
            return invoice.total_weight - self.get_received_total_weight(invoice)

        def get_received_total_value(self, invoice):
            return sum((item.total_cost for item in invoice.received_items.all()), Decimal('0.00'))

        def get_stock_value_difference(self, invoice):
            # This is informational only. The supplier is paid the invoice amount,
            # not the value calculated from the physical weighing.
            return invoice.invoice_amount - self.get_received_total_value(invoice)
        class Meta:
            model = SupplyInvoice
            fields= ['id', 'day' , 'supplier' ,'supplier_name',
                     'invoice_amount', 'extra_fees', 'total_invoice_cost',
                      'amount_paid_to_supplier', 'timestamp', 'stock_items', 'received_items',
                      'total_weight', 'received_total_weight', 'weight_loss', 'received_total_value',
                      'stock_value_difference', 'recorded_by', 'recorded_by_name'
                     ]
            #Make the total_invoice_cost read only
            read_only_fields = ['total_invoice_cost', 'total_weight', 'day', 'amount_paid_to_supplier']


        @transaction.atomic # The Magic Shield: Either save All or Save nothing. can't save partial
        def create(self, validated_data):
            #Extract the list of fish from the request
            stock_items_data = validated_data.pop('stock_items')
            received_items_data = validated_data.pop('received_items')

            #Handle the Day logic. frontend doesn't
            today = timezone.localdate()
            current_day , created = Day.objects.get_or_create(
                date = today , 
                defaults= {'is_closed': False}
            )
            if created:
                current_day.close_previous_day()

            #Create the master invoice , inject the current day
            recorded_by = self.context['request'].user if self.context['request'].user.is_authenticated else None
            invoice = SupplyInvoice.objects.create(day=current_day, recorded_by=recorded_by, **validated_data)

            #Loop through and create each FishStock
            for  item_data in stock_items_data:
                FishStock.objects.create(
                    invoice = invoice , 
                    **item_data
                )
            # The physical receipt, not supplier claim rows, establishes stock.
            claimed_weights = {}
            for item in stock_items_data:
                claimed_weights[item['fish_size'].pk] = claimed_weights.get(item['fish_size'].pk, Decimal('0.00')) + item['weight_received']
            claimed_sizes = set(claimed_weights)
            if any(item['fish_size'].pk not in claimed_sizes for item in received_items_data):
                raise serializers.ValidationError({'received_items': 'Every received fish size must appear on the supplier claim.'})
            for item_data in received_items_data:
                fish_size = FishSize.objects.select_for_update().get(pk=item_data['fish_size'].pk)
                weight = item_data['weight_received']
                ReceivedStock.objects.create(
                    invoice=invoice, recorded_by=recorded_by,
                    claimed_weight=claimed_weights[item_data['fish_size'].pk], **item_data,
                )
                fish_size.current_stock_kg += weight
                fish_size.buying_price_per_kg = item_data['unit_cost']
                fish_size.save(update_fields=['current_stock_kg', 'buying_price_per_kg'])
            invoice.invoice_amount = sum((item.weight_received * item.unit_buying_price for item in invoice.stock_items.all()), Decimal('0.00'))
            invoice.total_weight = sum((item.weight_received for item in invoice.stock_items.all()), Decimal('0.00'))
            invoice.total_invoice_cost = invoice.invoice_amount + Decimal(str(invoice.extra_fees))
            # The supplier's claim is the payment record. The physical receipt's
            # calculated value is retained only to explain stock-value variance.
            invoice.amount_paid_to_supplier = invoice.total_invoice_cost
            invoice.save(update_fields=['invoice_amount', 'total_weight', 'total_invoice_cost', 'amount_paid_to_supplier'])
            return invoice


class SpoilageSerializer(serializers.ModelSerializer):
    fish_size_name = serializers.ReadOnlyField(source='fish_size.name')
    recorded_by_name = serializers.ReadOnlyField(source='recorded_by.name')
    recorded_by = serializers.PrimaryKeyRelatedField(read_only=True)

    class Meta:
        model = Spoilage
        fields = ['id', 'fish_size', 'fish_size_name', 'weight', 'quantity',
                  'recorded_by', 'recorded_by_name', 'day_recorded']
        read_only_fields = ['id', 'recorded_by', 'day_recorded']

    def validate(self, attrs):
        fish_size = attrs['fish_size']
        if attrs['weight'] > fish_size.current_stock_kg:
            raise serializers.ValidationError({'weight': 'Spoilage weight cannot exceed the available stock.'})
        return attrs

    def create(self, validated_data):
        return Spoilage.objects.create(recorded_by=self.context['request'].user, **validated_data)


class SupplierSerializer( serializers.ModelSerializer ):
    total_weight = serializers.DecimalField( max_digits= 10 , decimal_places= 2 , read_only= True )
    total_amount = serializers.DecimalField(max_digits=15, decimal_places=2, read_only=True)
    past_supplies = SupplyInvoiceSerializer( source = "invoices" , many = True , read_only = True )
    class Meta:
        model = Supplier
        fields = [ "id", "name" , "phone" , "email" , "last_supply_date" , "total_weight" , "total_amount","past_supplies" ]
        #you can also use fields = "__all__"



#Serializer of a single frying item row
class OutsideFryingItemSerializer( serializers.ModelSerializer ):
    class Meta:
        model = OutsideFrying
        fields = [ "id", "source", "quantity", "total_fee" ]


class DaySerializer(serializers.ModelSerializer):
    sales = SaleSerializer(many=True)
    outside_fryings = OutsideFryingItemSerializer(source='outsidefrying_set', many=True, read_only=True)

    class Meta:
        model = Day
        fields = ["date", "opening_balance", "closing_balance", "is_closed", "sales", "outside_fryings"]
    

#Serializer of multiple frying item rows
class OutsideFryingBulkSerializer( serializers.Serializer ):
        items = OutsideFryingItemSerializer( many = True )

        def create(self, validated_data):
            frying_items = validated_data.pop("items")

            #get or create today's day record
            today, created = Day.objects.get_or_create(date=timezone.localdate())
            if created:
                today.close_previous_day()
            #Loop through the array and create individual database row for each item
            created_records = []
            for item_data in frying_items:
                record = OutsideFrying.objects.create(  day = today , **item_data  )
                created_records.append( record )
            
            return {"items": created_records}

class ExpenseSerializer(serializers.ModelSerializer):
    # Expenses belong to a business Day rather than carrying their own timestamp.
    # Expose the business date explicitly so clients can group and filter them.
    date = serializers.DateField(source='day.date', read_only=True)

    class Meta:
        model= Expense
        fields = "__all__"
        read_only_fields = ['day']

class LoginAttemptSerializer(serializers.ModelSerializer):
    # The API receives conventional login-field names, while the database keeps
    # its existing column names.  Passwords are deliberately never serialized
    # back to a caller.
    username = serializers.CharField(source='user_name_used', max_length=255)
    password = serializers.CharField(source='password_used', max_length=255, write_only=True)

    class Meta:
        model= LoginAttempt
        fields = ['id', 'username', 'password', 'attempts_status', 'date_time']
        read_only_fields = ['id', 'attempts_status', 'date_time']


class SystemSettingSerializer(serializers.ModelSerializer):
    class Meta:
        model = SystemSetting
        fields = '__all__'

    def validate(self, attrs):
        instance = getattr(self, 'instance', None)
        def value(name):
            return attrs.get(name, getattr(instance, name, None))

        for prefix in ('receipt', 'bill'):
            if value(f'{prefix}_auto_send') and value(f'{prefix}_target') == 'selected' and not value(f'{prefix}_selected_customers'):
                raise serializers.ValidationError({f'{prefix}_selected_customers': 'Choose at least one customer when using the selected-customer audience.'})
        if value('statement_auto_send'):
            if value('statement_method') != 'email':
                raise serializers.ValidationError({'statement_method': 'Automated daily statements currently support email delivery only.'})
            if not value('statement_time'):
                raise serializers.ValidationError({'statement_time': 'Choose a dispatch time for automated statements.'})
            if not value('statement_contacts'):
                raise serializers.ValidationError({'statement_contacts': 'Add at least one email recipient for automated statements.'})
            invalid_contacts = []
            for contact in value('statement_contacts'):
                try:
                    validate_email(str(contact).strip())
                except DjangoValidationError:
                    invalid_contacts.append(str(contact))
            if invalid_contacts:
                raise serializers.ValidationError({'statement_contacts': f'Use valid email addresses. Invalid: {", ".join(invalid_contacts)}'})
        if value('auto_close_day') and not value('auto_close_time'):
            raise serializers.ValidationError({'auto_close_time': 'Choose an automatic closing time.'})
        return attrs

class UserSettingSerializer(serializers.ModelSerializer):
    class Meta:
        model = UserSetting
        fields = '__all__'
        read_only_fields = ['user']



