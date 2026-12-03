import time
from typing import Any, Callable, Protocol

from django.utils import timezone

from .kyc import KYCDocument, evaluate_kyc_document
from .task_lifecycle import TaskNotFoundError, transition_status


class TaskDispatcher(Protocol):
    """Seam for queueing background task execution."""

    def enqueue_heavy_task(self, task_id: int) -> None: ...

    def enqueue_kyc_verification(self, task_id: int, document: KYCDocument) -> None: ...


class CeleryTaskDispatcher:
    """Production adapter that enqueues tasks onto Celery."""

    def enqueue_heavy_task(self, task_id: int) -> None:
        from .celery_tasks import process_heavy_task

        process_heavy_task.delay(task_id)

    def enqueue_kyc_verification(self, task_id: int, document: KYCDocument) -> None:
        from .celery_tasks import process_kyc_verification

        process_kyc_verification.delay(task_id, document.to_payload())


class InMemoryTaskDispatcher:
    """Test adapter that records queued tasks in memory without a broker."""

    def __init__(self) -> None:
        self.heavy_tasks: list[int] = []
        self.kyc_verifications: list[tuple[int, KYCDocument]] = []

    def enqueue_heavy_task(self, task_id: int) -> None:
        self.heavy_tasks.append(task_id)

    def enqueue_kyc_verification(self, task_id: int, document: KYCDocument) -> None:
        self.kyc_verifications.append((task_id, document))


def run_heavy_task(
    task_id: int,
    *,
    sleep: Callable[[float], None] = time.sleep,
    now: Callable[[], Any] = timezone.now,
) -> str:
    """Execute heavy task processing behind injectable sleep and clock dependencies."""
    try:
        transition_status(task_id, 'Processing')
    except TaskNotFoundError:
        return f"Task {task_id} not found."

    sleep(10)
    transition_status(
        task_id,
        'Completed',
        result_data={
            'message': 'Report generated successfully',
            'pages': 42,
            'processed_at': now().isoformat(),
        },
    )
    return f"Task {task_id} finished processing."


def run_kyc_verification(
    task_id: int,
    document: KYCDocument | dict[str, Any],
    *,
    sleep: Callable[[float], None] = time.sleep,
    now: Callable[[], Any] = timezone.now,
) -> str:
    """Execute KYC verification behind injectable sleep and clock dependencies."""
    try:
        task = transition_status(task_id, 'Processing')
    except TaskNotFoundError:
        return f"Task {task_id} not found."

    sleep(5)
    result_data = evaluate_kyc_document(document, user=task.user, now=now)
    transition_status(task_id, 'Completed', result_data=result_data)
    return f"KYC Task {task_id} completed with status verified={result_data['verified']}."
