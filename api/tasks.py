from celery import shared_task
from .models import FinancialReport, Transaction, Customer, MonthlyMetric, CategorizationRule, Alert
import pandas as pd
from decimal import Decimal
import logging
from django.db import transaction as db_transaction
from django.db.models import Min, Q
import stripe
from django.utils import timezone
from django.apps import apps
from django.core.mail import send_mail
from datetime import timedelta
from django.template.loader import render_to_string

logger = logging.getLogger(__name__)


def _map_dataframe_columns(df, column_mapping):

    rename_map = {v: k for k, v in column_mapping.items()}
    df.rename(columns=rename_map, inplace=True)

    required_cols = {'customer_id', 'date', 'amount'}
    if not required_cols.issubset(df.columns):
        raise ValueError(f"Mapeo incompleto. Faltan las columnas estándar: {required_cols - set(df.columns)}")
    return df


def _recalculate_saas_metrics(user):

    with db_transaction.atomic():
        MonthlyMetric.objects.filter(owner=user).delete()

        income_transactions = Transaction.objects.filter(
            report__owner=user,
            report__status=FinancialReport.ReportStatus.COMPLETED,
            amount__gt=0,
            customer__isnull=False
        ).order_by('transaction_date')

        if not income_transactions.exists():
            return

        df = pd.DataFrame.from_records(income_transactions.values('transaction_date', 'customer__external_id', 'amount'))
        df.rename(columns={'customer__external_id': 'customer_id'}, inplace=True)
        df['transaction_date'] = pd.to_datetime(df['transaction_date'])
        df['month'] = df['transaction_date'].dt.to_period('M')

        # Matriz de MRR por cliente y por mes
        mrr_per_customer_month = df.groupby(['month', 'customer_id'])['amount'].sum().unstack(fill_value=0)

        metrics_to_create = []
        sorted_months = sorted(mrr_per_customer_month.index)

        for i, current_month in enumerate(sorted_months):
            current_mrr_series = mrr_per_customer_month.loc[current_month]

            # Obtener datos del mes anterior si existe
            prev_month = sorted_months[i - 1] if i > 0 else None
            prev_mrr_series = mrr_per_customer_month.loc[prev_month] if prev_month else pd.Series(dtype='float64')

            # --- CÁLCULO DE COMPONENTES ---
            total_mrr = current_mrr_series.sum()
            new_mrr = 0
            expansion_mrr = 0
            contraction_mrr = 0
            churned_mrr = 0

            # Clientes activos en cada período
            current_customers = set(current_mrr_series[current_mrr_series > 0].index)
            prev_customers = set(prev_mrr_series[prev_mrr_series > 0].index) if prev_month else set()

            # Clientes nuevos: activos ahora, pero no antes
            new_customer_ids = current_customers - prev_customers
            new_mrr = current_mrr_series[list(new_customer_ids)].sum()

            # Clientes perdidos (Churn): activos antes, pero no ahora
            churned_customer_ids = prev_customers - current_customers
            if prev_month:
                churned_mrr = prev_mrr_series[list(churned_customer_ids)].sum()

            # Clientes retenidos: activos ahora y antes
            retained_customer_ids = current_customers & prev_customers
            if prev_month:
                for cid in retained_customer_ids:
                    diff = current_mrr_series[cid] - prev_mrr_series[cid]
                    if diff > 0:
                        expansion_mrr += diff
                    elif diff < 0:
                        contraction_mrr += abs(diff)

            # Cálculo de Churn Rate (simplificado)
            mrr_at_start_of_month = prev_mrr_series.sum() if prev_month else 0
            churn_rate = (churned_mrr / mrr_at_start_of_month * 100) if mrr_at_start_of_month > 0 else 0

            num_active_customers = (current_mrr_series > 0).sum()
            arpa = total_mrr / num_active_customers if num_active_customers > 0 else 0
            churn_rate_decimal = churn_rate / 100 if 'churn_rate' in locals() and churn_rate > 0 else 0
            ltv = arpa / churn_rate_decimal if churn_rate_decimal > 0 else 0

            metrics_to_create.append(
                MonthlyMetric(
                    owner=user,
                    month=current_month.start_time.date(),
                    mrr=Decimal(str(total_mrr)),
                    new_mrr=Decimal(str(new_mrr)),
                    expansion_mrr=Decimal(str(expansion_mrr)),
                    contraction_mrr=Decimal(str(contraction_mrr)),
                    churned_mrr=Decimal(str(churned_mrr)),
                    churn_rate=float(churn_rate) if 'churn_rate' in locals() else 0.0,
                    customer_ltv=Decimal(str(ltv))
                )
            )

        if metrics_to_create:
            MonthlyMetric.objects.bulk_create(metrics_to_create)


@shared_task(bind=True)
def process_financial_report(self, report_id):
    try:
        report = FinancialReport.objects.get(id=report_id)
    except FinancialReport.DoesNotExist:
        logger.error(f"FinancialReport con id={report_id} no encontrado.")
        return

    report.status = FinancialReport.ReportStatus.PROCESSING
    report.save()

    try:
        with db_transaction.atomic():
            # --- FASE 1: LEER Y MAPEAR CSV (CON LÓGICA DE CODIFICACIÓN ROBUSTA) ---
            file_path = report.source_file.path
            try:
                with open(file_path, 'r', encoding='utf-8', errors='ignore') as f:
                    first_line = f.readline()
                delimiter = ';' if ';' in first_line else ','
            except Exception:
                delimiter = ','  # Asumir coma si todo falla

                # 2. Intentar leer con una lista priorizada de codificaciones
            encodings_to_try = ['utf-8-sig', 'utf-8', 'latin-1']
            df = None
            for encoding in encodings_to_try:
                try:
                    df = pd.read_csv(file_path, keep_default_na=False, encoding=encoding, sep=delimiter)
                    logger.info(f"Reporte {report_id} leído exitosamente con codificación: {encoding}")
                    break  # Si tiene éxito, salimos del bucle
                except UnicodeDecodeError:
                    logger.warning(
                        f"Codificación {encoding} falló para el reporte {report_id}. Intentando la siguiente.")
                    continue  # Si falla, probamos la siguiente codificación

            # Si ninguna codificación funcionó, lanzamos un error
            if df is None:
                raise ValueError("No se pudo decodificar el archivo. El formato de codificación no es compatible.")

            # Guardamos el nombre original de la columna de descripción antes de renombrar
            original_description_col_name = report.column_mapping.get('description', None)

            df = _map_dataframe_columns(df, report.column_mapping)

            # --- FASE 2: IDENTIFICAR, CREAR Y/O ACTUALIZAR CLIENTES ---
            user = report.owner
            unique_customer_ids_in_df = df['customer_id'].astype(str).unique()

            existing_customers_map = {c.external_id: c for c in
                                      Customer.objects.filter(owner=user, external_id__in=unique_customer_ids_in_df)}

            customers_to_create = []
            customers_to_update = []

            for cid in unique_customer_ids_in_df:
                first_date_in_file = pd.to_datetime(df[df['customer_id'].astype(str) == cid]['date'].min()).date()

                customer = existing_customers_map.get(cid)
                if not customer:
                    customers_to_create.append(
                        Customer(owner=user, external_id=cid, first_transaction_date=first_date_in_file)
                    )
                elif customer.first_transaction_date is None or first_date_in_file < customer.first_transaction_date:
                    customer.first_transaction_date = first_date_in_file
                    customers_to_update.append(customer)

            if customers_to_create:
                Customer.objects.bulk_create(customers_to_create)
            if customers_to_update:
                Customer.objects.bulk_update(customers_to_update, ['first_transaction_date'])

            # --- FASE 3: CREAR TRANSACCIONES CON VINCULACIÓN CORRECTA ---
            all_customers_map = {c.external_id: c for c in Customer.objects.filter(owner=user)}
            Transaction.objects.filter(report=report).delete()

            transactions_to_create = []
            for _, row in df.iterrows():
                description_text = str(row[
                                           original_description_col_name]) if original_description_col_name and original_description_col_name in row else ''
                customer_id_str = str(row['customer_id'])

                transactions_to_create.append(Transaction(
                    report=report,
                    transaction_date=pd.to_datetime(row['date']).date(),
                    description=description_text,
                    amount=Decimal(str(row['amount']).replace(',', '.')),
                    customer=all_customers_map.get(customer_id_str)
                ))

            if transactions_to_create:
                Transaction.objects.bulk_create(transactions_to_create, batch_size=1000)

            # --- FASE 4: AUTO-CATEGORIZACIÓN ---
            rules = list(user.categorization_rules.select_related('category'))
            if rules:
                transactions_to_update_cat = []
                transactions_to_categorize = Transaction.objects.filter(report=report, category__isnull=True)
                for tx in transactions_to_categorize:
                    if tx.description:
                        tx_description_lower = tx.description.lower()
                        for rule in rules:
                            if rule.keyword.lower() in tx_description_lower:
                                tx.category = rule.category
                                transactions_to_update_cat.append(tx)
                                break
                if transactions_to_update_cat:
                    Transaction.objects.bulk_update(transactions_to_update_cat, ['category'])

        # --- FASE 5: RECALCULAR MÉTRICAS GLOBALES ---
        _recalculate_saas_metrics(user)

        # --- FASE FINAL: MARCAR COMO COMPLETADO ---
        report.status = FinancialReport.ReportStatus.COMPLETED
        report.save()
        logger.info(f"Reporte {report_id} procesado exitosamente.")

    except Exception as e:
        logger.error(f"Error procesando el reporte {report_id}. Error: {str(e)}", exc_info=True)
        report.status = FinancialReport.ReportStatus.FAILED
        report.save()
        raise e


@shared_task(bind=True)
def sync_stripe_data(self, user_id):
    User = apps.get_model('auth', 'User')
    Integration = apps.get_model('api', 'Integration')
    FinancialReport = apps.get_model('api', 'FinancialReport')
    Transaction = apps.get_model('api', 'Transaction')
    Customer = apps.get_model('api', 'Customer')

    user = User.objects.get(id=user_id)
    integration = None

    try:
        integration = user.integration
        integration.last_sync_status = 'SYNCING'
        integration.save()

        stripe.api_key = integration.access_token

        existing_stripe_invoice_ids = set(Transaction.objects.filter(
            report__owner=user,
            external_id__startswith='in_'
        ).values_list('external_id', flat=True))

        report, _ = FinancialReport.objects.get_or_create(
            owner=user,
            report_name=f"Sincronización de Stripe - {timezone.now().strftime('%Y-%m-%d %H:%M')}",
            defaults={'status': FinancialReport.ReportStatus.PROCESSING, 'source_file': None}
        )

        transactions_to_create = []
        customer_cache = {c.external_id: c for c in Customer.objects.filter(owner=user)}

        for invoice in stripe.Invoice.list(status='paid', limit=100, expand=['data.customer']).auto_paging_iter():
            if invoice.id in existing_stripe_invoice_ids:
                continue

            # Manejar el cliente
            customer_id_str = str(invoice.customer.id)
            customer_obj = customer_cache.get(customer_id_str)
            if not customer_obj:
                customer_obj, _ = Customer.objects.get_or_create(
                    owner=user,
                    external_id=customer_id_str,
                    defaults={'first_transaction_date': timezone.datetime.fromtimestamp(invoice.created).date()}
                )
                customer_cache[customer_id_str] = customer_obj

            transactions_to_create.append(Transaction(
                report=report,
                external_id=invoice.id,
                transaction_date=timezone.datetime.fromtimestamp(invoice.status_transitions.paid_at).date(),
                description=invoice.lines.data[0].description if (
                            invoice.lines and invoice.lines.data) else 'Pago de Stripe',
                amount=Decimal(invoice.amount_paid) / 100,
                customer=customer_obj
            ))

        if transactions_to_create:
            Transaction.objects.bulk_create(transactions_to_create, batch_size=500)
            # Marcar el reporte como completado si se añadieron transacciones
            report.status = FinancialReport.ReportStatus.COMPLETED
            report.save()

        _recalculate_saas_metrics(user)

        integration.last_sync_status = 'SUCCESS'
        integration.last_successful_sync = timezone.now()
        integration.save()

    except Exception as e:
        logger.error(f"Error en la sincronización de Stripe para el usuario {user_id}: {e}")
        if integration:
            integration.last_sync_status = 'FAILED'
            integration.save()


def _send_alert_email(user, alert, current_value):
    subject = f"[FounderDash] Alerta Disparada: {alert.name}"
    message = f"""
        Hola {user.username},

        Tu alerta '{alert.name}' se ha disparado.

        Condición: {alert.get_metric_to_track_display()} {alert.get_condition_display()} {alert.value}
        Valor Actual: {current_value}

        Puedes revisar tu dashboard para más detalles.

        Saludos,
        El equipo de FounderDash
        """

    send_mail(
        subject,
        message,
        'noreply@founderdash.com',  # Remitente
        [user.email],  # Destinatario
        fail_silently=False,
    )

@shared_task
def check_alerts():
    throttle_threshold = timezone.now() - timedelta(hours=23)
    active_alerts = Alert.objects.filter(
        is_active=True,
    ).filter(
        Q(last_triggered__isnull=True) | Q(last_triggered__lte=throttle_threshold)
    ).select_related('owner')

    alerts_by_user = {}
    for alert in active_alerts:
        if alert.owner not in alerts_by_user:
            alerts_by_user[alert.owner] = []
        alerts_by_user[alert.owner].append(alert)

    logger.info(f"Evaluando alertas para {len(alerts_by_user)} usuarios.")
    for user, alerts in alerts_by_user.items():
        latest_metric = MonthlyMetric.objects.filter(owner=user).order_by('-month').first()
        if not latest_metric:
            continue

        for alert in alerts:
            try:
                current_value = 0
                if alert.metric_to_track == Alert.MetricChoices.MRR:
                    current_value = latest_metric.mrr
                elif alert.metric_to_track == Alert.MetricChoices.CHURN_RATE:
                    # Churn rate se guarda como float (ej. 5.5), no necesitamos multiplicar
                    current_value = Decimal(str(latest_metric.churn_rate))
                else:
                    continue

                triggered = False
                # Asegurarse de que ambos valores son del mismo tipo (Decimal) para comparar
                alert_value_decimal = Decimal(alert.value)

                if alert.condition == Alert.ConditionChoices.GREATER_THAN and current_value > alert_value_decimal:
                    triggered = True
                elif alert.condition == Alert.ConditionChoices.LESS_THAN and current_value < alert_value_decimal:
                    triggered = True

                if triggered:
                    logger.info(f"¡Alerta '{alert.name}' disparada para el usuario {user.email}!")
                    _send_alert_email(user, alert, current_value)
                    alert.last_triggered = timezone.now()
                    alert.save()

            except Exception as e:
                logger.error(f"Error al procesar la alerta ID {alert.id} para el usuario {user.email}: {e}")


@shared_task
def recategorize_report(report_id):
    logger.info(f"Iniciando re-categorización para el reporte {report_id}...")
    try:
        # Usar apps.get_model es más seguro dentro de tareas de Celery
        Report = apps.get_model('api', 'FinancialReport')
        Transaction = apps.get_model('api', 'Transaction')

        report = Report.objects.select_related('owner').get(id=report_id)
        user = report.owner
        rules = list(user.categorization_rules.select_related('category'))

        if not rules:
            logger.info(f"No hay reglas para el usuario {user.id}. Finalizando re-categorización.")
            report.status = Report.ReportStatus.COMPLETED
            report.save(update_fields=['status'])
            return

        transactions_to_update = []
        # Obtener todas las transacciones del reporte
        for tx in report.transactions.all():
            if not tx.description:
                continue

            tx_description_lower = tx.description.lower()
            # Encontrar la primera regla que coincida
            for rule in rules:
                if rule.keyword.lower() in tx_description_lower:
                    # Si la nueva categoría es diferente de la actual, la actualizamos
                    if tx.category_id != rule.category_id:
                        tx.category = rule.category
                        transactions_to_update.append(tx)
                    break  # Aplicar solo la primera regla y pasar a la siguiente transacción

        if transactions_to_update:
            Transaction.objects.bulk_update(transactions_to_update, ['category'])
            logger.info(f"Se re-categorizaron {len(transactions_to_update)} transacciones para el reporte {report_id}.")
        else:
            logger.info(f"No se encontraron nuevas categorizaciones para aplicar en el reporte {report_id}.")

        # Al final, se recalcula todo para que el dashboard esté actualizado
        _recalculate_saas_metrics(user)

        report.status = Report.ReportStatus.COMPLETED
        report.save(update_fields=['status'])
        logger.info(f"Reporte {report_id} re-categorizado exitosamente.")

    except Exception as e:
        logger.error(f"Error al re-categorizar el reporte {report_id}: {e}", exc_info=True)
        if 'report' in locals():
            report.status = Report.ReportStatus.FAILED
            report.save(update_fields=['status'])
        raise e
