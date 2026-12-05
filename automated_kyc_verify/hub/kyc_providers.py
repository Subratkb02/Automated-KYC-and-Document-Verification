"""Online Aadhaar verification providers.

A provider runs the UIDAI OTP consent flow: ``request_otp`` sends an OTP to the
Aadhaar-linked mobile and returns a provider reference, ``verify_otp`` exchanges
that reference + OTP for the holder's profile as recorded by UIDAI.
"""
import json
import urllib.error
import urllib.request
from typing import Any, Protocol

from django.conf import settings


class VerificationError(Exception):
    """The provider rejected the request (bad number, wrong OTP, outage...)."""


class AadhaarProvider(Protocol):
    name: str

    def request_otp(self, aadhaar_number: str) -> str: ...

    def verify_otp(self, reference: str, otp: str) -> dict[str, Any]: ...


class MockAadhaarProvider:
    """Offline stand-in. Any checksum-valid number gets an OTP; OTP 123456 succeeds."""

    name = 'mock'
    OTP = '123456'
    HOLDER_NAME = 'Test User'

    def request_otp(self, aadhaar_number: str) -> str:
        return f'mock-{aadhaar_number[-4:]}'

    def verify_otp(self, reference: str, otp: str) -> dict[str, Any]:
        if otp != self.OTP:
            raise VerificationError('Invalid OTP.')
        return {
            'full_name': self.HOLDER_NAME,
            'dob': '1990-01-01',
            'gender': 'M',
            'state': 'Odisha',
            'aadhaar_last4': reference[-4:],
        }


class SurepassAadhaarProvider:
    """Surepass Aadhaar OTP API (https://surepass.io). Paths are configurable via settings."""

    name = 'surepass'

    def __init__(self, *, token: str, base_url: str, timeout: float = 30) -> None:
        if not token:
            raise VerificationError('SUREPASS_API_TOKEN is not configured.')
        self.token = token
        self.base_url = base_url.rstrip('/')
        self.timeout = timeout

    def request_otp(self, aadhaar_number: str) -> str:
        data = self._post(settings.SUREPASS_GENERATE_OTP_PATH, {'id_number': aadhaar_number})
        client_id = data.get('client_id')
        if not client_id:
            raise VerificationError('Provider did not return a client_id.')
        return str(client_id)

    def verify_otp(self, reference: str, otp: str) -> dict[str, Any]:
        data = self._post(settings.SUREPASS_SUBMIT_OTP_PATH, {'client_id': reference, 'otp': otp})
        address = data.get('address') or {}
        return {
            'full_name': data.get('full_name', ''),
            'dob': data.get('dob', ''),
            'gender': data.get('gender', ''),
            'state': address.get('state', '') if isinstance(address, dict) else '',
            'aadhaar_last4': str(data.get('aadhaar_number', ''))[-4:],
        }

    def _post(self, path: str, body: dict[str, str]) -> dict[str, Any]:
        request = urllib.request.Request(
            self.base_url + path,
            data=json.dumps(body).encode(),
            headers={
                'Authorization': f'Bearer {self.token}',
                'Content-Type': 'application/json',
            },
            method='POST',
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                payload = json.loads(response.read() or b'{}')
        except urllib.error.HTTPError as exc:
            try:
                payload = json.loads(exc.read() or b'{}')
            except ValueError:
                payload = {}
            raise VerificationError(payload.get('message') or f'Provider error (HTTP {exc.code}).') from exc
        except (urllib.error.URLError, TimeoutError, ValueError) as exc:
            raise VerificationError('Verification provider is unreachable.') from exc

        if not payload.get('success'):
            raise VerificationError(payload.get('message') or 'Verification failed.')
        return payload.get('data') or {}


def get_aadhaar_provider() -> AadhaarProvider:
    """Return the provider selected by the KYC_PROVIDER setting."""
    if settings.KYC_PROVIDER == 'surepass':
        return SurepassAadhaarProvider(
            token=settings.SUREPASS_API_TOKEN,
            base_url=settings.SUREPASS_BASE_URL,
        )
    return MockAadhaarProvider()
