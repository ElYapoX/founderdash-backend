from django.conf import settings
from django.db import models
from cryptography.fernet import Fernet, MultiFernet
from django.contrib.auth.models import User


class FinancialReport(models.Model):
    class ReportStatus(models.TextChoices):
        PENDING = "PENDING", "Pendiente"
        PROCESSING = "PROCESSING", "Procesando"
        COMPLETED = "COMPLETED", "Completado"
        FAILED = "FAILED", "Falló"

    owner = models.ForeignKey(User, on_delete=models.CASCADE, related_name="financial_reports")
    report_name = models.CharField(max_length=255)
    source_file = models.FileField(upload_to="reports/%Y/%m/%d/")
    status = models.CharField(max_length=20, choices=ReportStatus.choices, default=ReportStatus.PENDING)
    uploaded_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    column_mapping = models.JSONField(null=True, blank=True)

    def __str__(self):
        return f"{self.report_name} ({self.owner.username})"


class Category(models.Model):
    owner = models.ForeignKey(User, on_delete=models.CASCADE, related_name="categories")
    name = models.CharField(max_length=100)

    class Meta:
        # Asegura que un usuario no pueda tener dos categorías con el mismo nombre
        unique_together = ("owner", "name")
        verbose_name_plural = "Categories"

    def __str__(self):
        return self.name


class Customer(models.Model):
    owner = models.ForeignKey(User, on_delete=models.CASCADE, related_name="customers")
    external_id = models.CharField(max_length=255, help_text="ID del cliente del sistema externo (ej. email, cus_...)")
    first_transaction_date = models.DateField(null=True, blank=True)

    class Meta:
        unique_together = ("owner", "external_id")
        ordering = ["-first_transaction_date"]

    def __str__(self):
        return self.external_id


class Transaction(models.Model):
    report = models.ForeignKey(FinancialReport, on_delete=models.CASCADE, related_name="transactions")
    transaction_date = models.DateField(db_index=True)
    description = models.CharField(max_length=512)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    category = models.ForeignKey(
        Category, on_delete=models.SET_NULL, null=True, blank=True, related_name="transactions"
    )

    customer = models.ForeignKey(
        Customer, on_delete=models.SET_NULL, null=True, blank=True, related_name="transactions"
    )
    external_id = models.CharField(max_length=255, null=True, blank=True, db_index=True, unique=True)

    class Meta:
        ordering = ["-transaction_date"]

    def __str__(self):
        return f"{self.transaction_date} - {self.description} - {self.amount}"


class MonthlyMetric(models.Model):
    owner = models.ForeignKey(User, on_delete=models.CASCADE, related_name="monthly_metrics")
    month = models.DateField(help_text="Primer día del mes al que corresponde la métrica.")
    mrr = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    churn_rate = models.FloatField(default=0)

    new_mrr = models.DecimalField(
        max_digits=12, decimal_places=2, default=0, help_text="MRR de clientes que pagaron este mes por primera vez."
    )
    expansion_mrr = models.DecimalField(
        max_digits=12, decimal_places=2, default=0, help_text="MRR adicional de clientes existentes (upgrades)."
    )
    contraction_mrr = models.DecimalField(
        max_digits=12, decimal_places=2, default=0, help_text="MRR perdido de clientes existentes (downgrades)."
    )
    churned_mrr = models.DecimalField(
        max_digits=12, decimal_places=2, default=0, help_text="MRR perdido de clientes que cancelaron."
    )
    customer_ltv = models.DecimalField(
        max_digits=12, decimal_places=2, default=0, help_text="Valor de Vida del Cliente (Customer Lifetime Value)"
    )

    class Meta:
        unique_together = ("owner", "month")
        ordering = ["month"]

    def __str__(self):
        return f"{self.owner.username} - {self.month.strftime('%Y-%m')} - MRR: {self.mrr}"


class CategorizationRule(models.Model):

    owner = models.ForeignKey(User, on_delete=models.CASCADE, related_name="categorization_rules")
    keyword = models.CharField(max_length=100, help_text="Palabra clave a buscar en la descripción de la transacción.")
    category = models.ForeignKey(Category, on_delete=models.CASCADE, related_name="rules")

    class Meta:
        # Un usuario no puede tener la misma palabra clave dos veces.
        unique_together = ("owner", "keyword")
        ordering = ["keyword"]

    def __str__(self):
        return f"'{self.keyword}' -> '{self.category.name}' for {self.owner.username}"


class Dashboard(models.Model):
    owner = models.ForeignKey(User, on_delete=models.CASCADE, related_name="dashboards")
    name = models.CharField(max_length=100)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        # Un usuario no puede tener dos dashboards con el mismo nombre
        unique_together = ("owner", "name")
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.name} ({self.owner.username})"


class Widget(models.Model):
    class WidgetType(models.TextChoices):
        CASH_FLOW = "CASH_FLOW", "Flujo de Caja Mensual"
        EXPENSE_DONUT = "EXPENSE_DONUT", "Desglose de Gastos"
        KPI_SUMMARY = "KPI_SUMMARY", "Resumen de KPIs"
        # Se pueden añadir más tipos en el futuro

    dashboard = models.ForeignKey(Dashboard, on_delete=models.CASCADE, related_name="widgets")
    widget_type = models.CharField(max_length=50, choices=WidgetType.choices)
    # JSONField almacenará la posición (x, y) y el tamaño (w, h)
    config = models.JSONField(default=dict)

    def __str__(self):
        return f"{self.get_widget_type_display()} on {self.dashboard.name}"


fernet = MultiFernet([Fernet(key) for key in settings.FERNET_KEYS])


class Integration(models.Model):
    class Provider(models.TextChoices):
        STRIPE = "STRIPE", "Stripe"

    owner = models.OneToOneField(User, on_delete=models.CASCADE, related_name="integration")
    provider = models.CharField(max_length=50, choices=Provider.choices)

    _access_token = models.TextField(db_column="access_token")
    _refresh_token = models.TextField(db_column="refresh_token", null=True, blank=True)

    last_sync_status = models.CharField(max_length=50, null=True, blank=True)
    last_successful_sync = models.DateTimeField(null=True, blank=True)

    @property
    def access_token(self):
        if self._access_token:
            return fernet.decrypt(self._access_token.encode()).decode()
        return None

    @access_token.setter
    def access_token(self, value):
        if value:
            self._access_token = fernet.encrypt(value.encode()).decode()
        else:
            self._access_token = None

    @property
    def refresh_token(self):
        if self._refresh_token:
            return fernet.decrypt(self._refresh_token.encode()).decode()
        return None

    @refresh_token.setter
    def refresh_token(self, value):
        if value:
            self._refresh_token = fernet.encrypt(value.encode()).decode()
        else:
            self._refresh_token = None

    def __str__(self):
        return f"Integración de {self.get_provider_display()} para {self.owner.username}"


class Alert(models.Model):
    class MetricChoices(models.TextChoices):
        MRR = 'MRR', 'MRR Total'
        CHURN_RATE = 'CHURN_RATE', 'Tasa de Abandono (Churn)'

    class ConditionChoices(models.TextChoices):
        GREATER_THAN = 'GREATER_THAN', 'Tasa de Abandono (Churn)'
        LESS_THAN = 'LESS_THAN', 'es menor que'

    owner = models.ForeignKey(User, on_delete=models.CASCADE, related_name='alerts')
    name = models.CharField(max_length=100, help_text="Nombre descriptivo para la alerta, ej. 'MRR superó los 10k'.")
    metric_to_track = models.CharField(max_length=50, choices=MetricChoices.choices)
    condition = models.CharField(max_length=50, choices=ConditionChoices.choices)
    value = models.DecimalField(max_digits=12, decimal_places=2, help_text="El umbral para la condición.")
    is_active = models.BooleanField(default=True)
    last_triggered = models.DateTimeField(null=True, blank=True, help_text="Cuándo se envió la última notificación para esta alerta.")

    def __str__(self):
        return f"Alerta '{self.name}' para {self.owner.username}"

    class Meta:
        ordering = ['-id']


