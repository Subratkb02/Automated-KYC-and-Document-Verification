from dataclasses import dataclass
from typing import Any

from django.utils import timezone

from .models import Task
from .task_lifecycle import create_task


@dataclass(frozen=True)
class KYCDocument:
    """Typed KYC verification payload."""

    document_type: str
    document_number: str
    image_url: str

    @classmethod
    def from_payload(cls, data: dict[str, Any]) -> 'KYCDocument':
        return cls(
            document_type=str(data.get('document_type', '')),
            document_number=str(data.get('document_number', '')),
            image_url=str(data.get('image_url', '')),
        )

    def to_payload(self) -> dict[str, str]:
        return {
            'document_type': self.document_type,
            'document_number': self.document_number,
            'image_url': self.image_url,
        }


def submit_kyc_verification(user: Any, document: KYCDocument, *, dispatcher: Any) -> Task:
    """Create a pending KYC Task and enqueue it via the provided dispatcher."""
    title = f"KYC Verification - {document.document_type.capitalize()}"
    task = create_task(user=user, title=title)
    dispatcher.enqueue_kyc_verification(task.pk, document)
    return task


def evaluate_kyc_document(
    document: KYCDocument | dict[str, Any],
    *,
    user: Any,
    now: Any = timezone.now,
) -> dict[str, Any]:
    """Evaluate a KYC document and return the structured verification result."""
    doc = document if isinstance(document, KYCDocument) else KYCDocument.from_payload(document)
    is_valid = not doc.document_number.endswith('999')
    return {
        'document_type': doc.document_type,
        'document_number': doc.document_number,
        'verified': is_valid,
        'confidence_score': 0.98 if is_valid else 0.45,
        'matched_name': user.get_full_name() or user.username,
        'processed_at': now().isoformat(),
    }
