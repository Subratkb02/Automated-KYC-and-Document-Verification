from datetime import timedelta
from typing import Any

from django.db import transaction
from django.utils import timezone

from .models import AuditLog, Task

VALID_TRANSITIONS: dict[str, set[str]] = {
    'Pending': {'Processing'},
    'Processing': {'Completed'},
    'Completed': set(),
}


class TaskNotFoundError(Exception):
    """Raised when a task cannot be found by ID."""


class InvalidTaskTransitionError(ValueError):
    """Raised when a task status transition violates the lifecycle state machine."""


def create_task(*, user: Any, title: str) -> Task:
    """Create a Pending Task and record its initial AuditLog entry atomically."""
    with transaction.atomic():
        task = Task.objects.create(user=user, title=title)
        AuditLog.objects.create(task=task, previous_status=None, new_status=task.status)
        return task


def transition_status(
    task_id: int,
    new_status: str,
    *,
    result_data: dict[str, Any] | None = None,
    title: str | None = None,
) -> Task:
    """Transition a Task forward and record an AuditLog entry atomically."""
    with transaction.atomic():
        try:
            task = Task.objects.select_for_update().select_related('user').get(id=task_id)
        except Task.DoesNotExist as exc:
            raise TaskNotFoundError(f"Task {task_id} not found.") from exc

        update_fields: list[str] = []
        if title is not None and title != task.title:
            task.title = title
            update_fields.append('title')

        if result_data is not None:
            task.result_data = result_data
            update_fields.append('result_data')

        old_status = task.status
        if new_status != old_status:
            allowed = VALID_TRANSITIONS.get(old_status, set())
            if new_status not in allowed:
                raise InvalidTaskTransitionError(
                    f"Cannot transition task {task_id} from {old_status!r} to {new_status!r}."
                )
            task.status = new_status
            update_fields.append('status')

        if update_fields:
            task.save(update_fields=update_fields)

        if new_status != old_status:
            AuditLog.objects.create(
                task=task,
                previous_status=old_status,
                new_status=new_status,
            )

        return task


def purge_completed_tasks(*, older_than_hours: int = 24, now: Any = None) -> int:
    """Delete completed non-KYC tasks older than the retention window and return the count.

    KYC Tasks are verification records and are kept.
    """
    cutoff = (now or timezone.now()) - timedelta(hours=older_than_hours)
    _, per_model = Task.objects.filter(
        status='Completed', created_at__lt=cutoff, kyc__isnull=True
    ).delete()
    return per_model.get(Task._meta.label, 0)


def list_user_tasks(
    user: Any,
    *,
    task_ids: list[int] | None = None,
) -> list[dict[str, Any]]:
    """Return user-scoped task snapshots, optionally filtered by task IDs."""
    queryset = Task.objects.filter(user=user).order_by('id')
    if task_ids:
        queryset = queryset.filter(id__in=task_ids)
    return list(queryset.values('id', 'title', 'status', 'result_data', 'created_at'))
