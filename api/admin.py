from django.contrib import admin
from .models import (
    FinancialReport,
    Transaction,
    Category,
    Customer,
    MonthlyMetric,
    CategorizationRule,
    Alert,
    Integration
)

@admin.register(FinancialReport)
class FinancialReportAdmin(admin.ModelAdmin):
    list_display = ('report_name', 'owner', 'uploaded_at')
    list_filter = ('owner', 'uploaded_at')
    search_fields = ('report_name', 'owner__username')

@admin.register(Transaction)
class TransactionAdmin(admin.ModelAdmin):
    list_display = ('transaction_date', 'description', 'amount', 'category', 'customer', 'report')
    list_filter = ('report__owner', 'category')
    search_fields = ('description', 'customer__external_id')
    raw_id_fields = ('report', 'customer', 'category') # Mejora la UI para ForeignKeys

@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ('name', 'owner')
    list_filter = ('owner',)
    search_fields = ('name',)

@admin.register(Customer)
class CustomerAdmin(admin.ModelAdmin):
    list_display = ('external_id', 'owner', 'first_transaction_date')
    list_filter = ('owner',)
    search_fields = ('external_id',)

@admin.register(MonthlyMetric)
class MonthlyMetricAdmin(admin.ModelAdmin):
    list_display = ('owner', 'month', 'mrr', 'churn_rate', 'new_mrr')
    list_filter = ('owner',)

@admin.register(CategorizationRule)
class CategorizationRuleAdmin(admin.ModelAdmin):
    list_display = ('keyword', 'category', 'owner')
    list_filter = ('owner', 'category')
    search_fields = ('keyword',)

@admin.register(Alert)
class AlertAdmin(admin.ModelAdmin):
    list_display = ('name', 'owner', 'metric_to_track', 'condition', 'value', 'is_active')
    list_filter = ('owner', 'is_active', 'metric_to_track')

@admin.register(Integration)
class IntegrationAdmin(admin.ModelAdmin):
    list_display = ('owner', 'provider', 'last_sync_status', 'last_successful_sync')
    list_filter = ('provider', 'last_sync_status')
