import os
from celery import Celery
from celery.schedules import crontab

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'automated_kyc_verify.settings')

app = Celery('automated_kyc_verify')
app.config_from_object('django.conf:settings', namespace='CELERY')

app.conf.beat_schedule = {
    'purge-old-completed-tasks': {
        'task': 'hub.celery_tasks.purge_completed_tasks',
        'schedule': crontab(minute=0, hour='*/1'),
    },
}
