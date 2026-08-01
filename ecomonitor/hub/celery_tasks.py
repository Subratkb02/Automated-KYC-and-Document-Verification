import time
from celery import shared_task
from django.utils import timezone
from datetime import timedelta
from .models import Task

@shared_task
def process_heavy_task(task_id):
    try:
        task = Task.objects.get(id=task_id)

        task.status = 'Processing'
        task.save()
        time.sleep(10)
        
        task.status = 'Completed'
        task.result_data = {
            "message": "Report generated successfully",
            "pages": 42,
            "processed_at": timezone.now().isoformat()
        }
        task.save()

        return f"Task {task_id} finished processing."
    except Task.DoesNotExist:
        return f"Task {task_id} not found."

@shared_task
def purge_completed_tasks():
    cutoff = timezone.now() - timedelta(hours=24)
    tasks_to_delete = Task.objects.filter(status='Completed', created_at__lt=cutoff)
    count, _ = tasks_to_delete.delete()
    return f"Purged {count} old completed tasks."