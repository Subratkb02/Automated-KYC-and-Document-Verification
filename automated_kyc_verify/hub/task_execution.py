import time
from typing import Any, Callable, Protocol

from django.utils import timezone

from .kyc import run_aadhaar_verification
from .models import KYCSubmission
from .task_lifecycle import TaskNotFoundError, transition_status


class TaskDispatcher(Protocol):
    """Seam for queueing background task execution."""

    def enqueue_heavy_task(self, task_id: int) -> None: ...

    def enqueue_kyc_verification(self, task_id: int, otp: str) -> None: ...


class CeleryTaskDispatcher:
    """Production adapter that enqueues tasks onto Celery."""

    def enqueue_heavy_task(self, task_id: int) -> None:
        from .celery_tasks import process_heavy_task

        process_heavy_task.delay(task_id)

    def enqueue_kyc_verification(self, task_id: int, otp: str) -> None:
        from .celery_tasks import process_kyc_verification

        process_kyc_verification.delay(task_id, otp)


class InMemoryTaskDispatcher:
    """Test adapter that records queued tasks in memory without a broker."""

    def __init__(self) -> None:
        self.heavy_tasks: list[int] = []
        self.kyc_verifications: list[tuple[int, str]] = []

    def enqueue_heavy_task(self, task_id: int) -> None:
        self.heavy_tasks.append(task_id)

    def enqueue_kyc_verification(self, task_id: int, otp: str) -> None:
        self.kyc_verifications.append((task_id, otp))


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


def run_kyc_verification(task_id: int, otp: str, **kwargs: Any) -> str:
    """Execute the online Aadhaar OTP verification for a Processing KYC Task."""
    try:
        result = run_aadhaar_verification(task_id, otp, **kwargs)
    except KYCSubmission.DoesNotExist:
        return f"Task {task_id} not found."
    return f"KYC Task {task_id} completed with status verified={result['verified']}."
