from django.contrib.auth.models import User
from django.db.models import Sum
from rest_framework import serializers, validators
from django.contrib.auth.password_validation import validate_password
from .models import FinancialReport, Transaction, Category, CategorizationRule, Dashboard, Widget, Customer, Integration, Alert
from django.utils import timezone
from datetime import timedelta

# --- SERIALIZER DE REGISTRO ---

class UserRegistrationSerializer(serializers.ModelSerializer):
    email = serializers.EmailField(
        required=True,
        validators=[validators.UniqueValidator(
            queryset=User.objects.all(),
            message="Ya existe un usuario con este correo electrónico."
        )]
    )

    class Meta:
        model = User
        fields = ('username', 'email', 'password')
        extra_kwargs = {
            'password': {
                'write_only': True,
                'validators': [validate_password],
                'style': {'input_type': 'password'}
            }
        }

    def create(self, validated_data):
        user = User.objects.create_user(
            username=validated_data['username'],
            email=validated_data['email'],
            password=validated_data['password']
        )
        return user


# --- SERIALIZER DE REPORTE FINANCIERO ---

class FinancialReportSerializer(serializers.ModelSerializer):
    class Meta:
        model = FinancialReport
        fields = [
            'id', 'report_name', 'source_file', 'status',
            'uploaded_at', 'updated_at'
        ]
        read_only_fields = ['id', 'status', 'uploaded_at', 'updated_at']


# --- SERIALIZER DE TRANSACCIÓN ---

class TransactionSerializer(serializers.ModelSerializer):
    # El frontend enviará y esperará un string (o null) para la categoría.
    category = serializers.CharField(required=False, allow_blank=True, allow_null=True)

    class Meta:
        model = Transaction
        fields = ['id', 'transaction_date', 'description', 'amount', 'category']
        read_only_fields = ['id', 'transaction_date', 'description', 'amount']

    def to_representation(self, instance):
        representation = super().to_representation(instance)
        # Si la transacción tiene una categoría (es un objeto), devuelve su nombre.
        # Si no, devuelve None (que se convertirá en null en JSON).
        representation['category'] = instance.category.name if instance.category else None
        return representation

    def update(self, instance, validated_data):
        # Obtenemos el string de la categoría que envió el frontend.
        category_name = validated_data.get('category', None)
        user = self.context['request'].user

        # Si el frontend envió el campo 'category'
        if category_name is not None:
            if category_name.strip():  # Si el string no está vacío
                # Busca o crea la categoría para el usuario actual
                category, _ = Category.objects.get_or_create(owner=user, name=category_name.strip())
                instance.category = category
            else:
                # Si el string está vacío, significa "Sin categoría"
                instance.category = None


        instance.save()
        return instance

class CategorySerializer(serializers.ModelSerializer):

    class Meta:
        model = Category
        fields = ['id', 'name']


class CategorizationRuleSerializer(serializers.ModelSerializer):
    # Al leer, mostrar el objeto categoría completo (o una versión simplificada)
    category = CategorySerializer(read_only=True)
    # Al escribir, esperar solo el ID de la categoría
    category_id = serializers.PrimaryKeyRelatedField(
        queryset=Category.objects.all(), source='category', write_only=True
    )

    class Meta:
        model = CategorizationRule
        fields = ['id', 'keyword', 'category', 'category_id']

    def validate_category_id(self, category_instance):

        if category_instance.owner != self.context['request'].user:
            raise serializers.ValidationError("La categoría seleccionada no te pertenece.")
        return category_instance

class DashboardSerializer(serializers.ModelSerializer):
    class Meta:
        model = Dashboard
        fields = ['id', 'name', 'created_at', 'updated_at']
        read_only_fields = ['id', 'created_at', 'updated_at']

class WidgetSerializer(serializers.ModelSerializer):
    class Meta:
        model = Widget
        fields = ['id', 'widget_type', 'config']

class CustomerSerializer(serializers.ModelSerializer):
    current_mrr = serializers.SerializerMethodField()

    class Meta:
        model = Customer
        fields = ['id', 'external_id', 'first_transaction_date', 'current_mrr']

    def get_current_mrr(self, obj):
        thirty_five_days_ago = timezone.now().date() - timedelta(days=35)

        last_month_revenue = obj.transactions.filter(
            amount__gt=0,
            transaction_date__gte=thirty_five_days_ago
        ).aggregate(total=Sum('amount'))['total']

        return last_month_revenue or 0

class IntegrationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Integration
        fields = ['id', 'provider', 'last_sync_status', 'last_successful_sync']


class CustomerDetailSerializer(serializers.ModelSerializer):
    transactions = TransactionSerializer(many=True, read_only=True)
    ltv = serializers.SerializerMethodField()
    current_mrr = serializers.SerializerMethodField()

    class Meta:
        model = Customer
        fields = ['id', 'external_id', 'first_transaction_date', 'current_mrr', 'ltv', 'transactions']

    def get_ltv(self, obj):
        """Calcula el Lifetime Value (LTV): la suma de todos los ingresos de este cliente."""
        return obj.transactions.filter(amount__gt=0).aggregate(total=Sum('amount'))['total'] or 0

    def get_current_mrr(self, obj):
        """Reutilizamos la misma lógica que en CustomerSerializer."""
        thirty_five_days_ago = timezone.now().date() - timedelta(days=35)
        last_month_revenue = obj.transactions.filter(
            amount__gt=0, transaction_date__gte=thirty_five_days_ago
        ).aggregate(total=Sum('amount'))['total']
        return last_month_revenue or 0


class AlertSerializer(serializers.ModelSerializer):
    class Meta:
        model = Alert
        fields = ['id', 'name', 'metric_to_track', 'condition', 'value', 'is_active', 'last_triggered']
        read_only_fields = ['last_triggered']
