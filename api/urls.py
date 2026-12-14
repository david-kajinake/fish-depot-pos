from django.urls import path , include
from rest_framework.routers import DefaultRouter
from rest_framework_simplejwt.views import (
    TokenObtainPairView,
    TokenRefreshView,
)
from django.contrib.auth.views import LogoutView
from . views import (  
              TaskStatusView, AnalyticsView, UnifiedLoginView, JwtLogoutView, CookieTokenRefreshView,
              CurrentUserView, SystemSettingView, 
              UserSettingView, UserProfileUpdateView, LoginAttemptViewSet
                     ) #API VIEWS
from .views import(
    UsersViewset,
    CustomerViewSet , FishViewSet, SaleViewSet, 
    SupplyInvoiceViewSet, SpoilageViewSet, DayViewSet , SupplierViewsSet ,
    OutsideFryingViewSet, StockReconciliationViewSet, ExpenseViewSet
) #VIEWSETS

router = DefaultRouter()
router.register(r'users',UsersViewset, basename= 'users'), 
router.register(r'customers',CustomerViewSet, basename="customers") ,
router.register(r'suppliers',SupplierViewsSet, basename="supplier") ,
router.register(r'supply-invoices',SupplyInvoiceViewSet)
router.register(r'spoilages', SpoilageViewSet, basename='spoilage')
router.register(r'sales',SaleViewSet) , 
router.register(r'outside-frying', OutsideFryingViewSet) , 
router.register(r'stock-reconciliations', StockReconciliationViewSet, basename='stock-reconciliation'),
router.register(r'expenses', ExpenseViewSet, basename= "expenses" )
router.register(r'fish-sizes',FishViewSet) , 
router.register(r'days',DayViewSet),
router.register(r'login-attempts', LoginAttemptViewSet, basename='login-attempts'),


urlpatterns = [
    path('',include(router.urls)),    
    path('analytics/', AnalyticsView.as_view(), name='api_analytics'),
    # SimpleJWT Authentication Endpoints
    path('auth/login/', UnifiedLoginView.as_view(), name='token_obtain_pair'),
    path('auth/refresh/', CookieTokenRefreshView.as_view(), name='token_refresh'),
    path('auth/logout/', JwtLogoutView.as_view(), name='token_logout'),
    path('auth/me/', CurrentUserView.as_view(), name='current_user'),
    path('settings/system/', SystemSettingView.as_view(), name='system_settings'),
    path('settings/user/me/', UserSettingView.as_view(), name='user_settings'),
    path('users/profile/', UserProfileUpdateView.as_view(), name='user_profile'),
    #Task status
    path('tasks/status/<str:task_id>/', TaskStatusView.as_view(), name= "task_status")
]











































































































































































































































































































































