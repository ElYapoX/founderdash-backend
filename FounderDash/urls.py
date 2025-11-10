from django.contrib import admin
from django.urls import path, include
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView
from api.views import (
    UserRegistrationView,
    HomeView,
    LoginView as TemplateLoginView,
    RegisterView,
    DashboardView,
    ReportDetailView,
    DashboardSummaryView,
    CategoryManageView,
    RuleManageView,
    ColumnMappingView,
    MRRGrowthView,
    LatestMetricsView,
    CustomerListView,
    IntegrationManageView,
    StripeConnectView,
    StripeCallbackView,
    IntegrationStatusView,
    StripeSyncView,
    CustomerDetailView,
    AlertManageView
)

urlpatterns = [

    # ---- Vistas de Templates (Frontend) ----
    path('', HomeView.as_view(), name='home'),
    path('login/', TemplateLoginView.as_view(), name='login'),
    path('register/', RegisterView.as_view(), name='register'),
    path('dashboard/', DashboardView.as_view(), name='dashboard'),
    path('reports/<int:pk>/', ReportDetailView.as_view(), name='report-detail-page'),
    path('reports/<int:pk>/mapping/', ColumnMappingView.as_view(), name='column-mapping'),
    path('customers/', CustomerListView.as_view(), name='customer-list-page'),
    path('customers/<int:pk>/', CustomerDetailView.as_view(), name='customer-detail-page'),

    path('settings/categories/', CategoryManageView.as_view(), name='category-manage'),
    path('settings/rules/', RuleManageView.as_view(), name='rule-manage'),
    path('settings/alerts/', AlertManageView.as_view(), name='alert-manage'),
    path('settings/integrations/', IntegrationManageView.as_view(), name='integration-manage'),
    path('settings/integrations/stripe/connect/', StripeConnectView.as_view(), name='stripe-connect'),
    path('settings/integrations/stripe/callback/', StripeCallbackView.as_view(), name='stripe-callback'),
    path('api/integrations/status/', IntegrationStatusView.as_view(), name='integration-status'),
    # ---- Rutas de la API ----
    # Autenticación y Registro
    path('api/token/', TokenObtainPairView.as_view(), name='token_obtain_pair'),
    path('api/token/refresh/', TokenRefreshView.as_view(), name='token_refresh'),
    path('api/register/', UserRegistrationView.as_view(), name='user_registration'),
# --- Ruta para el resumen del dashboard ---
    path('api/dashboard/summary/', DashboardSummaryView.as_view(), name='dashboard-summary'),
    path('api/metrics/mrr-growth/', MRRGrowthView.as_view(), name='mrr-growth'),
    path('api/metrics/latest/', LatestMetricsView.as_view(), name='latest-metrics'),
    path('api/integrations/stripe/sync/', StripeSyncView.as_view(), name='stripe-sync'),

    # Recursos de la API (Reportes, Transacciones, etc.)
    path('api/', include('api.urls')),

    # ---- Ruta del Admin de Django ----
    path('admin/', admin.site.urls),
]
