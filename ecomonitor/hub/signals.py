from django.db.models.signals import pre_save, post_save
from django.dispatch import receiver
from .models import Task, AuditLog

@receiver(pre_save, sender=Task)
def capture_old_status(sender, instance, **kwargs):
    if instance.pk:
        try:
            old_task = Task.objects.get(pk=instance.pk)
            instance._old_status = old_task.status
        except Task.DoesNotExist:
            instance._old_status = None
    else:
        instance._old_status = None


@receiver(post_save, sender=Task)
def log_task_status_change(sender, instance, created, **kwargs):
    """Create an AuditLog entry after the Task is saved (when instance.pk exists)."""
    if created:
        AuditLog.objects.create(
            task=instance,
            previous_status=None,
            new_status=instance.status
        )
    else:
        old_status = getattr(instance, '_old_status', None)
        if old_status != instance.status:
            AuditLog.objects.create(
                task=instance,
                previous_status=old_status,
                new_status=instance.status
            )