import stripe
import urllib.parse
from django.conf import settings
import logging
from django.db.models import Sum, Case, When, DecimalField
from rest_framework.views import APIView
from django.shortcuts import render, redirect
from django.views import View
from django.views.generic import TemplateView
from django.contrib.auth.mixins import LoginRequiredMixin
from rest_framework import generics, status, viewsets, filters
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.permissions import AllowAny, IsAuthenticated
import pandas as pd

from .models import FinancialReport, Transaction, Category, CategorizationRule, Dashboard, Widget, MonthlyMetric, Customer, Integration, Alert
from .serializers import UserRegistrationSerializer, FinancialReportSerializer, TransactionSerializer, \
    CategorySerializer, CategorizationRuleSerializer, DashboardSerializer, WidgetSerializer, CustomerSerializer, IntegrationSerializer, CustomerDetailSerializer, AlertSerializer
from .tasks import process_financial_report, sync_stripe_data, recategorize_report
from django_filters.rest_framework import DjangoFilterBackend
from .filters import TransactionFilter

logger = logging.getLogger(__name__)
# --- Vistas de Autenticación y Registro (API) ---

class UserRegistrationView(generics.CreateAPIView):
    serializer_class = UserRegistrationSerializer
    permission_classes = (AllowAny,)


# --- ViewSets de la API ---

class FinancialReportViewSet(viewsets.ModelViewSet):
    serializer_class = FinancialReportSerializer
    permission_classes = [IsAuthenticated]
    queryset = FinancialReport.objects.all()
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    search_fields = ['report_name']
    ordering_fields = ['report_name', 'uploaded_at']
    ordering = ['-uploaded_at']


    def get_queryset(self):
        return self.queryset.filter(owner=self.request.user).order_by('-uploaded_at')

    def perform_create(self, serializer):
        serializer.save(owner=self.request.user, status=FinancialReport.ReportStatus.PENDING)

    @action(detail=True, methods=['post'])
    def recategorize(self, request, pk=None):

        report = self.get_object()

        # Poner el reporte en estado de procesamiento para dar feedback a la UI
        report.status = FinancialReport.ReportStatus.PROCESSING
        report.save(update_fields=['status'])

        # Lanzar la tarea en segundo plano
        recategorize_report.delay(report.id)

        return Response(
            {"status": "La re-categorización ha comenzado."},
            status=status.HTTP_202_ACCEPTED
        )

    @action(detail=True, methods=['post'])
    def process(self, request, pk=None):
        instance = self.get_object()

        if instance.status != FinancialReport.ReportStatus.PENDING:
            return Response({"error": "Este reporte ya ha sido procesado."}, status=status.HTTP_400_BAD_REQUEST)

        column_mapping = request.data.get('column_mapping')
        if not column_mapping or not isinstance(column_mapping, dict):
            return Response({"error": "Se requiere un objeto 'column_mapping' válido."},
                            status=status.HTTP_400_BAD_REQUEST)

        instance.column_mapping = column_mapping
        instance.save(update_fields=['column_mapping'])

        process_financial_report.delay(instance.id)

        return Response(self.get_serializer(instance).data, status=status.HTTP_202_ACCEPTED)

    @action(detail=True, methods=['get'])
    def preview(self, request, pk=None):
        report = self.get_object()
        try:
            file_path = report.source_file.path

            # 1. Detectar el delimitador primero
            try:
                with open(file_path, 'r', encoding='utf-8', errors='ignore') as f:
                    first_line = f.readline()
                delimiter = ';' if ';' in first_line else ','
            except Exception:
                delimiter = ','

            # 2. Intentar leer con una lista priorizada de codificaciones
            encodings_to_try = ['utf-8-sig', 'utf-8', 'latin-1']
            df = None
            for encoding in encodings_to_try:
                try:

                    df = pd.read_csv(
                        file_path,
                        keep_default_na=False,
                        encoding=encoding,
                        sep=delimiter,
                        nrows=10
                    )
                    logger.info(f"Vista previa para reporte {pk} leída con codificación: {encoding}")
                    break
                except UnicodeDecodeError:
                    logger.warning(
                        f"Codificación {encoding} falló para la vista previa del reporte {pk}. Intentando la siguiente.")
                    continue

            if df is None:
                raise ValueError("No se pudo decodificar el archivo con las codificaciones probadas.")

            # Obtener los nombres de las columnas
            columns = df.columns.tolist()
            # Obtener los datos de vista previa como una lista de diccionarios
            preview_data = df.head(5).to_dict(orient='records')

            return Response({
                'columns': columns,
                'preview_data': preview_data
            })
        except Exception as e:
            logger.error(f"Error al previsualizar el archivo para el reporte {pk}: {e}")
            return Response(
                {'error': 'No se pudo leer el archivo. Asegúrate de que es un CSV válido.'},
                status=status.HTTP_400_BAD_REQUEST
            )

    @action(detail=True, methods=['get'], url_path='cash-flow')
    def cash_flow(self, request, pk=None):
        report = self.get_object()
        if report.status != FinancialReport.ReportStatus.COMPLETED:
            return Response({"error": "El reporte aún no ha sido procesado.", "status": report.status},
                            status=status.HTTP_409_CONFLICT)

        transactions_qs = report.transactions.all()

        start_date = request.query_params.get('start_date')
        end_date = request.query_params.get('end_date')
        if start_date:
            transactions_qs = transactions_qs.filter(transaction_date__gte=start_date)
        if end_date:
            transactions_qs = transactions_qs.filter(transaction_date__lte=end_date)

        transactions = transactions_qs.values('transaction_date', 'amount')
        if not transactions:
            return Response({"labels": [], "incomes": [], "expenses": []})

        df = pd.DataFrame.from_records(transactions)
        df['transaction_date'] = pd.to_datetime(df['transaction_date'])
        df['income'] = df['amount'].apply(lambda x: float(x) if x > 0 else 0)
        df['expense'] = df['amount'].apply(lambda x: abs(float(x)) if x < 0 else 0)
        df_monthly = df.set_index('transaction_date').resample('ME').sum()

        response_data = {
            'labels': df_monthly.index.strftime('%Y-%m (%B)').tolist(),
            'incomes': df_monthly['income'].tolist(),
            'expenses': df_monthly['expense'].tolist(),
        }
        return Response(response_data)

    @action(detail=True, methods=['get'], url_path='expense-breakdown')
    def expense_breakdown(self, request, pk=None):
        report = self.get_object()
        if report.status != FinancialReport.ReportStatus.COMPLETED:
            return Response({"error": "El reporte aún no ha sido procesado.", "status": report.status},
                            status=status.HTTP_409_CONFLICT)

        base_qs = Transaction.objects.filter(report=report, amount__lt=0)

        start_date = request.query_params.get('start_date')
        end_date = request.query_params.get('end_date')
        if start_date:
            base_qs = base_qs.filter(transaction_date__gte=start_date)
        if end_date:
            base_qs = base_qs.filter(transaction_date__lte=end_date)

        expense_data = base_qs.values('category__name').annotate(total_spent=Sum('amount')).order_by('total_spent')

        # Corregido para usar 'category__name' consistentemente
        labels = [item['category__name'] or 'Sin categoría' for item in expense_data]
        data = [abs(item['total_spent']) for item in expense_data]

        response_data = {'labels': labels, 'data': data}
        return Response(response_data)


class TransactionViewSet(viewsets.ModelViewSet):
    serializer_class = TransactionSerializer
    permission_classes = [IsAuthenticated]
    http_method_names = ['get', 'patch', 'head', 'options']
    filter_backends = [DjangoFilterBackend]
    filterset_class = TransactionFilter

    def get_queryset(self):
        report_pk = self.kwargs.get('report_pk')
        if report_pk:
            return Transaction.objects.filter(report_id=report_pk, report__owner=self.request.user)
        return Transaction.objects.none()


class DashboardSummaryView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, *args, **kwargs):
        user = request.user
        base_queryset = Transaction.objects.filter(report__owner=user,
                                                   report__status=FinancialReport.ReportStatus.COMPLETED)

        start_date = request.query_params.get('start_date')
        end_date = request.query_params.get('end_date')
        if start_date:
            base_queryset = base_queryset.filter(transaction_date__gte=start_date)
        if end_date:
            base_queryset = base_queryset.filter(transaction_date__lte=end_date)

        summary_data = base_queryset.aggregate(
            total_income=Sum(Case(When(amount__gt=0, then='amount'), output_field=DecimalField())),
            total_expense=Sum(Case(When(amount__lt=0, then='amount'), output_field=DecimalField()))
        )

        total_income = summary_data['total_income'] or 0
        total_expense = summary_data['total_expense'] or 0
        net_profit = total_income + total_expense

        response_data = {
            'total_income': total_income,
            'total_expense': abs(total_expense),
            'net_profit': net_profit,
        }
        return Response(response_data)


class CategoryViewSet(viewsets.ModelViewSet):
    serializer_class = CategorySerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        return self.request.user.categories.all().order_by('name')

    def perform_create(self, serializer):
        serializer.save(owner=self.request.user)

    def destroy(self, request, *args, **kwargs):
        instance = self.get_object()
        if instance.transactions.exists():
            return Response({"error": "Esta categoría está en uso y no puede ser eliminada."},
                            status=status.HTTP_400_BAD_REQUEST)
        self.perform_destroy(instance)
        return Response(status=status.HTTP_204_NO_CONTENT)


class CategorizationRuleViewSet(viewsets.ModelViewSet):
    serializer_class = CategorizationRuleSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        return self.request.user.categorization_rules.all()

    def perform_create(self, serializer):
        serializer.save(owner=self.request.user)


# --- Vistas basadas en Templates (Frontend) ---
class HomeView(View):
    def get(self, request, *args, **kwargs):
        return render(request, 'home.html')


class LoginView(TemplateView):
    template_name = "login.html"


class RegisterView(TemplateView):
    template_name = "register.html"


class DashboardView(LoginRequiredMixin, TemplateView):
    template_name = "dashboard.html"
    login_url = '/'


class ReportDetailView(LoginRequiredMixin, TemplateView):
    template_name = "report_detail.html"
    login_url = '/login/'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['report_id'] = self.kwargs['pk']
        return context


class CategoryManageView(LoginRequiredMixin, TemplateView):
    template_name = "categories.html"
    login_url = '/login/'


class RuleManageView(LoginRequiredMixin, TemplateView):
    template_name = "rules.html"
    login_url = '/login/'

class DashboardViewSet(viewsets.ModelViewSet):
    serializer_class = DashboardSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        # Devolver solo los dashboards que pertenecen al usuario que hace la petición
        return self.request.user.dashboards.all()

    def perform_create(self, serializer):
        # Asignar el owner automáticamente al crear
        serializer.save(owner=self.request.user)

class WidgetViewSet(viewsets.ModelViewSet):
    serializer_class = WidgetSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        # Obtener widgets solo para el dashboard especificado en la URL
        return Widget.objects.filter(
            dashboard_id=self.kwargs['dashboard_pk'],
            dashboard__owner=self.request.user
        )

    def perform_create(self, serializer):
        # Asignar el dashboard automáticamente desde la URL
        dashboard = Dashboard.objects.get(pk=self.kwargs['dashboard_pk'], owner=self.request.user)
        serializer.save(dashboard=dashboard)

class ColumnMappingView(LoginRequiredMixin, TemplateView):
    template_name = "column_mapping.html"
    login_url = '/login/'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['report_id'] = self.kwargs['pk']
        return context


class MRRGrowthView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, *args, **kwargs):
        user = request.user

        # Consultar los datos pre-calculados
        metrics = MonthlyMetric.objects.filter(owner=user).order_by('month')

        # Formatear la respuesta para Chart.js
        labels = [m.month.strftime('%Y-%m') for m in metrics]
        data = [m.mrr for m in metrics]

        response_data = {
            'labels': labels,
            'data': data
        }

        return Response(response_data)


class LatestMetricsView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, *args, **kwargs):
        user = request.user
        latest_metric = MonthlyMetric.objects.filter(owner=user).order_by('-month').first()

        if not latest_metric:
            # Si no hay métricas, devolver ceros
            return Response({
                'month': 'N/A',
                'mrr': 0,
                'churn_rate': 0.0,
                'customer_ltv': 0,
            })

        response_data = {
            'month': latest_metric.month.strftime('%Y-%m'),
            'mrr': latest_metric.mrr,
            'churn_rate': latest_metric.churn_rate,
            'customer_ltv': latest_metric.customer_ltv,
        }

        return Response(response_data)

class CustomerViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = CustomerSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        return self.request.user.customers.all().prefetch_related('transactions')

    def get_serializer_class(self):
        if self.action == 'retrieve':
            return CustomerDetailSerializer
        return super().get_serializer_class()

class CustomerListView(LoginRequiredMixin, TemplateView):
    template_name = "customers.html"
    login_url = '/login/'

class IntegrationManageView(LoginRequiredMixin, TemplateView):
    template_name = "integrations.html"
    login_url = '/login/'


class StripeConnectView(LoginRequiredMixin, View):
    login_url = '/login/'

    def get(self, request, *args, **kwargs):
        base_authorize_url = "https://connect.stripe.com/oauth/authorize"
        params = {
            'response_type': 'code',
            'client_id': settings.STRIPE_OAUTH_CLIENT_ID,
            'scope': 'read_write',
        }
        authorize_url = f"{base_authorize_url}?{urllib.parse.urlencode(params)}"
        return redirect(authorize_url)

class StripeCallbackView(LoginRequiredMixin, View):
    login_url = '/login/'

    def get(self, request, *args, **kwargs):
        auth_code = request.GET.get('code')
        if not auth_code:
            return redirect('/settings/integrations/?error=stripe_auth_failed')

        try:
            stripe.api_key = settings.STRIPE_SECRET_KEY

            # Canjear el código de autorización por los tokens de acceso
            response = stripe.OAuth.token(
                grant_type='authorization_code',
                code=auth_code,
            )

            access_token = response.get('access_token')
            refresh_token = response.get('refresh_token')

            if not access_token:
                raise Exception("No se recibió el access token de Stripe.")

            # Guardar los tokens encriptados en nuestro modelo Integration
            Integration.objects.update_or_create(
                owner=request.user,
                defaults={
                    'provider': Integration.Provider.STRIPE,
                    'access_token': access_token,  # El modelo lo encriptará
                    'refresh_token': refresh_token,
                    'last_sync_status': 'CONNECTED',
                }
            )

            return redirect('/settings/integrations/?success=stripe_connected')

        except Exception as e:
            logger.error(f"Error en el callback de Stripe para el usuario {request.user.id}: {e}")
            return redirect('/settings/integrations/?error=stripe_token_exchange_failed')

class IntegrationStatusView(APIView):
    permission_classes = [IsAuthenticated]
    def get(self, request, *args, **kwargs):
        try:
            integration = request.user.integration  # Usamos el related_name='integration'
            # Usaremos un serializer para devolver los datos de forma consistente
            serializer = IntegrationSerializer(integration)
            return Response(serializer.data)
        except Integration.DoesNotExist:
            # Si no existe una integración, devolvemos un objeto vacío
            return Response({})


class StripeSyncView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, *args, **kwargs):
        user = request.user

        try:
            # Verificar que el usuario tiene una integración con Stripe
            integration = user.integration
            if integration.provider != Integration.Provider.STRIPE:
                raise Integration.DoesNotExist
        except Integration.DoesNotExist:
            return Response({"error": "No hay una integración con Stripe configurada."},
                            status=status.HTTP_400_BAD_REQUEST)

        sync_stripe_data.delay(user.id)
        integration.last_sync_status = 'QUEUED'
        integration.save()

        return Response({"status": "La sincronización ha comenzado."}, status=status.HTTP_202_ACCEPTED)

class CustomerDetailView(LoginRequiredMixin, TemplateView):
    template_name = "customer_detail.html"
    login_url = '/login/'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['customer_id'] = self.kwargs['pk']
        return context


class AlertViewSet(viewsets.ModelViewSet):
    serializer_class = AlertSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        return self.request.user.alerts.all()

    def perform_create(self, serializer):
        serializer.save(owner=self.request.user)


class AlertManageView(LoginRequiredMixin, TemplateView):
    template_name = "alerts.html"
    login_url = '/login/'
