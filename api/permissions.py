from rest_framework.permissions import BasePermission
from .models import User, SystemSetting, Sale, Day
from django.utils import timezone
"""
Admins and Super users can override these permissions. ( they are granted all permissions )
"""
class CanCallItADay(BasePermission):
    def has_permission(self, request, view):
        if SystemSetting.load().auto_close_day:
            return bool(request.user and (request.user.role == User.ADMIN or request.user.is_staff or request.user.is_superuser))
        is_admin_or_superuser = request.user.role == 'ADMIN' or request.user.role == 'MANAGER' or request.user.is_superuser
        has_been_granted_permission = request.user and request.user.can_call_it_a_day
        return is_admin_or_superuser or has_been_granted_permission

class canRecordSale(BasePermission):
    def has_permission(self, request, view):
        is_admin_or_superuser = request.user.role == 'ADMIN' or request.user.role == 'MANAGER' or request.user.is_superuser
        has_been_granted_permission = request.user and request.user.can_record_sale
        return is_admin_or_superuser or has_been_granted_permission

class CanRecordStockSupply(BasePermission):
    def has_permission(self, request, view):
        is_admin_or_superuser = request.user.role == 'ADMIN' or request.user.role == 'MANAGER' or request.user.is_superuser
        has_been_granted_permission = request.user and request.user.can_record_stock_supply
        return is_admin_or_superuser or has_been_granted_permission

class CanModifyFishSize(BasePermission):
    """Allows fish-size writes only for Admin/staff or explicitly authorized users."""
    def has_permission(self, request, view):
        user = request.user
        is_admin_or_staff = bool(user and (user.role == User.ADMIN or user.is_staff or user.is_superuser))
        return is_admin_or_staff or bool(user and user.can_modify_fish_size)

class CanRecordExpenses(BasePermission):
    def has_permission(self, request, view):
        is_admin_or_superuser = request.user.role == 'ADMIN' or request.user.role == 'MANAGER' or request.user.is_superuser
        has_been_granted_permission = request.user and request.user.can_record_expenses
        return is_admin_or_superuser or has_been_granted_permission

class CanRecordCustomerBalanceDebt(BasePermission):
    def has_permission(self, request, view):
        is_admin_or_superuser = request.user.role == 'ADMIN' or request.user.role == 'MANAGER' or request.user.is_superuser
        has_been_granted_permission = request.user and request.user.can_record_customer_balance_debt_payment
        return is_admin_or_superuser or has_been_granted_permission

class CanSendMessagesToCustomers(BasePermission):
    def has_permission(self, request, view):
        is_admin_or_superuser = request.user.role == 'ADMIN' or request.user.role == 'MANAGER' or request.user.is_superuser
        has_been_granted_permission = request.user and request.user.can_send_messages_to_customers
        return is_admin_or_superuser or has_been_granted_permission

class CanEditCustomersInfo(BasePermission):
    def has_permission(self, request, view):
        is_admin_or_superuser = request.user.role == 'ADMIN' or request.user.role == 'MANAGER' or request.user.is_superuser
        has_been_granted_permission = request.user and request.user.can_edit_customers_info
        return is_admin_or_superuser or has_been_granted_permission

class CanEditSuppliersInfo(BasePermission):
    def has_permission(self, request, view):
        is_admin_or_superuser = request.user.role == 'ADMIN' or request.user.role == 'MANAGER' or request.user.is_superuser
        has_been_granted_permission = request.user and request.user.can_edit_suppliers_info
        return is_admin_or_superuser or has_been_granted_permission

class CanGenerateStatements(BasePermission):
    def has_permission(self, request, view):
        is_admin_or_superuser = request.user.role == 'ADMIN' or request.user.role == 'MANAGER' or request.user.is_superuser
        has_been_granted_permission = request.user and request.user.can_generate_statements
        return is_admin_or_superuser or has_been_granted_permission


class CanManageUsers(BasePermission):
    """Only shop administrators and managers may manage operator accounts."""
    def has_permission(self, request, view):
        user = request.user
        return bool(
            user and user.is_authenticated and
            (user.is_superuser or user.is_staff or user.role in (User.ADMIN, User.MANAGER))
        )

class IsTheSaleCashier(BasePermission):
    message= "You must be the cashier who created this sale or the staff user."

    def has_object_permission(self, request, view, obj):
        user= request.user
        if not (user and user.is_authenticated):
            return False
        
        user_is_the_cashier= obj.cashier == user
        user_is_admin_or_staff= (
                                 user.is_superuser or 
                                 user.is_staff or 
                                 user.role in (User.ADMIN, User.MANAGER)
                                 )
        return bool(
           user_is_the_cashier or user_is_admin_or_staff
        )

class CurrentDayIsNotClosed(BasePermission):
    message="Today has been closed. no stock movement operation can be carried out. if it is an emergency operation, please contact the system admin"

    def has_permission(self, request, view):
        user= request.user
        if not ( user and user.is_authenticated ):
            return False
        if user.is_superuser or user.is_staff or user.role in (User.ADMIN, User.MANAGER):
            return True

        today= Day.objects.filter( date= timezone.localdate()).first()
        #if today exists, check whether it is not closed.
        # if it does not exist it is counted as not closed, just grant the permission. 
        if today is not None:
            today_is_not_closed= today.is_closed == False
        else:
            return True
        
        return bool(
            user and today_is_not_closed
        )