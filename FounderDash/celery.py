import os
from celery import Celery

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'FounderDash.settings')

app = Celery('FounderDash')
app.config_from_object('django.conf:settings', namespace='CELERY')
app.autodiscover_tasks()


@app.task(bind=True)
def debug_task(self):
    print(f'Request: {self.request!r}')

app.conf.beat_schedule = {
'check-alerts-every-minute': {
        'task': 'api.tasks.check_alerts',  # Ruta a nuestra nueva tarea
        'schedule': 3600.0,  # Ejecutar cada 60 segundos para pruebas (en producción sería 3600.0)
    },
}

app.conf.timezone = 'UTC'