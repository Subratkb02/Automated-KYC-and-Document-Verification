from celery import shared_task

from . import task_lifecycle
from .task_execution import run_heavy_task, run_kyc_verification


@shared_task
def process_heavy_task(task_id):
    return run_heavy_task(task_id)


@shared_task
def process_kyc_verification(task_id, document_data):
    return run_kyc_verification(task_id, document_data)


@shared_task
def purge_completed_tasks():
    count = task_lifecycle.purge_completed_tasks()
    return f"Purged {count} old completed tasks."
