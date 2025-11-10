from django.urls import path, include
from rest_framework_nested import routers
from .views import AlertViewSet, FinancialReportViewSet, TransactionViewSet, CategoryViewSet, CategorizationRuleViewSet, DashboardViewSet, WidgetViewSet, CustomerViewSet


# Router principal
router = routers.DefaultRouter()
router.register(r'reports', FinancialReportViewSet, basename='report')
router.register(r'categories', CategoryViewSet, basename='category')
router.register(r'rules', CategorizationRuleViewSet, basename='rule')
router.register(r'customers', CustomerViewSet, basename='customer')
router.register(r'dashboards', DashboardViewSet, basename='dashboard')
router.register(r'alerts', AlertViewSet, basename='alert')
dashboards_router = routers.NestedDefaultRouter(router, r'dashboards', lookup='dashboard')
dashboards_router.register(r'widgets', WidgetViewSet, basename='dashboard-widgets')
# Router anidado para transacciones
reports_router = routers.NestedDefaultRouter(router, r'reports', lookup='report')
reports_router.register(r'transactions', TransactionViewSet, basename='report-transactions')

# Las URLs de nuestra API.
urlpatterns = [
    path('', include(router.urls)),
    path('', include(reports_router.urls)),
    path('', include(dashboards_router.urls)),

]