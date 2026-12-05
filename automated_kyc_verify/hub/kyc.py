import re
import unicodedata
from difflib import SequenceMatcher
from typing import Any, Callable

from django.db import transaction
from django.utils import timezone

from .kyc_providers import AadhaarProvider, VerificationError, get_aadhaar_provider
from .models import KYCSubmission, Task
from .task_lifecycle import create_task, transition_status

NAME_MATCH_THRESHOLD = 0.85

# Verhoeff tables, used by UIDAI for the Aadhaar check digit.
_D = [
    [0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 2, 3, 4, 0, 6, 7, 8, 9, 5],
    [2, 3, 4, 0, 1, 7, 8, 9, 5, 6], [3, 4, 0, 1, 2, 8, 9, 5, 6, 7],
    [4, 0, 1, 2, 3, 9, 5, 6, 7, 8], [5, 9, 8, 7, 6, 0, 4, 3, 2, 1],
    [6, 5, 9, 8, 7, 1, 0, 4, 3, 2], [7, 6, 5, 9, 8, 2, 1, 0, 4, 3],
    [8, 7, 6, 5, 9, 3, 2, 1, 0, 4], [9, 8, 7, 6, 5, 4, 3, 2, 1, 0],
]
_P = [
    [0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 5, 7, 6, 2, 8, 3, 0, 9, 4],
    [5, 8, 0, 3, 7, 9, 6, 1, 4, 2], [8, 9, 1, 6, 0, 4, 3, 5, 2, 7],
    [9, 4, 5, 3, 1, 2, 6, 8, 7, 0], [4, 2, 8, 6, 5, 7, 3, 9, 0, 1],
    [2, 7, 9, 3, 8, 0, 6, 4, 1, 5], [7, 0, 4, 6, 9, 1, 3, 2, 5, 8],
]


class KYCStateError(Exception):
    """The KYC Task is not in a state that allows the requested step."""


def is_valid_aadhaar(number: str) -> bool:
    """12 digits, not starting with 0/1, with a valid Verhoeff check digit."""
    if not re.fullmatch(r'[2-9]\d{11}', number):
        return False
    checksum = 0
    for i, digit in enumerate(reversed(number)):
        checksum = _D[checksum][_P[i % 8][int(digit)]]
    return checksum == 0


def _normalize_name(name: str) -> str:
    name = unicodedata.normalize('NFKD', name).casefold()
    return ' '.join(sorted(re.sub(r'[^a-z ]', ' ', name).split()))


def name_match_score(submitted: str, official: str) -> float:
    """Order-insensitive fuzzy similarity of two person names, 0..1."""
    return round(SequenceMatcher(None, _normalize_name(submitted), _normalize_name(official)).ratio(), 2)


def start_aadhaar_kyc(
    user: Any,
    *,
    aadhaar_number: str,
    full_name: str,
    document: Any,
    provider: AadhaarProvider | None = None,
) -> Task:
    """Ask the provider to send an OTP, then record a Pending KYC Task awaiting it.

    Raises VerificationError when the provider rejects the number.
    The full Aadhaar number is never stored, only its last 4 digits.
    """
    provider = provider or get_aadhaar_provider()
    reference = provider.request_otp(aadhaar_number)
    with transaction.atomic():
        task = create_task(user=user, title=f'Aadhaar KYC - XXXX XXXX {aadhaar_number[-4:]}')
        KYCSubmission.objects.create(
            task=task,
            document=document,
            aadhaar_last4=aadhaar_number[-4:],
            full_name=full_name,
            provider=provider.name,
            provider_reference=reference,
        )
    return task


def submit_aadhaar_otp(user: Any, task_id: int, otp: str, *, dispatcher: Any) -> Task:
    """Move a Pending KYC Task to Processing and enqueue the OTP check exactly once."""
    with transaction.atomic():
        task = (
            Task.objects.select_for_update()
            .filter(id=task_id, user=user, kyc__isnull=False)
            .first()
        )
        if task is None:
            raise Task.DoesNotExist(f'KYC task {task_id} not found.')
        if task.status != 'Pending':
            raise KYCStateError(f'KYC task {task_id} is already {task.status}.')
        task = transition_status(task.pk, 'Processing')
        transaction.on_commit(lambda: dispatcher.enqueue_kyc_verification(task_id, otp))
    return task


def run_aadhaar_verification(
    task_id: int,
    otp: str,
    *,
    provider: AadhaarProvider | None = None,
    now: Callable[[], Any] = timezone.now,
) -> dict[str, Any]:
    """Exchange the OTP for the UIDAI profile, compare names, and complete the Task."""
    kyc = KYCSubmission.objects.select_related('task').get(task_id=task_id)
    provider = provider or get_aadhaar_provider()
    result: dict[str, Any] = {
        'document_type': 'aadhaar',
        'aadhaar_last4': kyc.aadhaar_last4,
        'submitted_name': kyc.full_name,
        'provider': kyc.provider,
    }
    try:
        profile = provider.verify_otp(kyc.provider_reference, otp)
    except VerificationError as exc:
        result.update(verified=False, reason=str(exc))
    else:
        score = name_match_score(kyc.full_name, profile.get('full_name', ''))
        verified = score >= NAME_MATCH_THRESHOLD
        result.update(
            verified=verified,
            reason='' if verified else 'Name does not match Aadhaar records.',
            official_name=profile.get('full_name', ''),
            name_match_score=score,
            dob=profile.get('dob', ''),
            gender=profile.get('gender', ''),
            state=profile.get('state', ''),
        )
    result['processed_at'] = now().isoformat()
    transition_status(task_id, 'Completed', result_data=result)
    return result
