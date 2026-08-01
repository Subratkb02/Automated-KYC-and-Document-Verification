import time
import json
from datetime import timedelta
from typing import Any, cast

from celery import shared_task
from django.utils import timezone

from .models import Task


@shared_task
def process_heavy_task(task_id):
    try:
        task = Task.objects.get(id=task_id)
    except Task.DoesNotExist:
        return f"Task {task_id} not found."

    task.status = 'Processing'
    task.save(update_fields=['status'])
    time.sleep(10)
    task.status = 'Completed'
    cast(Any, task).result_data = {
        'message': 'Report generated successfully',
        'pages': 42,
        'processed_at': timezone.now().isoformat(),
    }
    task.save(update_fields=['status', 'result_data'])
    return f"Task {task_id} finished processing."


@shared_task
def process_kyc_verification(task_id, document_data):
    try:
        task = Task.objects.get(id=task_id)
    except Task.DoesNotExist:
        return f"Task {task_id} not found."

    task.status = 'Processing'
    task.save(update_fields=['status'])
    time.sleep(5)

    is_valid = not document_data.get('document_number', '').endswith('999')
    task.status = 'Completed'
    cast(Any, task).result_data = {
        'document_type': document_data.get('document_type'),
        'document_number': document_data.get('document_number'),
        'verified': is_valid,
        'confidence_score': 0.98 if is_valid else 0.45,
        'matched_name': task.user.get_full_name() or task.user.username,
        'processed_at': timezone.now().isoformat(),
    }
    task.save(update_fields=['status', 'result_data'])
    return f"KYC Task {task_id} completed with status verified={is_valid}."


@shared_task
def purge_completed_tasks():
    cutoff = timezone.now() - timedelta(hours=24)
    tasks = Task.objects.filter(status='Completed', created_at__lt=cutoff)
    count, _ = tasks.delete()
    return f"Purged {count} old completed tasks."
