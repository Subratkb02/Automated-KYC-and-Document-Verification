import json
import shutil
import tempfile
from datetime import datetime, timedelta, timezone as dt_timezone
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APITransactionTestCase
from rest_framework_simplejwt.tokens import AccessToken

from .kyc import is_valid_aadhaar, name_match_score, run_aadhaar_verification
from .kyc_providers import MockAadhaarProvider, SurepassAadhaarProvider, VerificationError
from .models import KYCSubmission, ProjectUser, Task
from .task_execution import InMemoryTaskDispatcher, run_kyc_verification
from .task_lifecycle import create_task, purge_completed_tasks, transition_status

VALID_AADHAAR = '234567890124'
FIXED_NOW = datetime(2026, 12, 5, 12, 0, tzinfo=dt_timezone.utc)


def upload(name='aadhaar.png', content=b'fake-image-bytes'):
    return SimpleUploadedFile(name, content, content_type='application/octet-stream')


class AadhaarRulesTests(APITransactionTestCase):
    def test_aadhaar_checksum(self):
        self.assertTrue(is_valid_aadhaar(VALID_AADHAAR))
        self.assertTrue(is_valid_aadhaar('499118665246'))
        self.assertFalse(is_valid_aadhaar('234567890123'))  # bad check digit
        self.assertFalse(is_valid_aadhaar('123456789012'))  # cannot start with 1
        self.assertFalse(is_valid_aadhaar('23456789012'))   # 11 digits

    def test_name_match_ignores_case_order_and_punctuation(self):
        self.assertEqual(name_match_score('Subrat Kumar Behera', 'BEHERA, SUBRAT KUMAR'), 1.0)
        self.assertLess(name_match_score('Subrat Behera', 'Ravi Sharma'), 0.85)


class AadhaarKYCFlowTests(APITransactionTestCase):
    def setUp(self):
        self.media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.media, ignore_errors=True)
        override = override_settings(MEDIA_ROOT=self.media, KYC_PROVIDER='mock')
        override.enable()
        self.addCleanup(override.disable)

        self.user = ProjectUser.objects.create_user(username='kyc-user', password='pw')
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {AccessToken.for_user(self.user)}')

    def start(self, **overrides):
        data = {'aadhaar_number': '2345 6789 0124', 'full_name': 'Test User', 'document': upload()}
        data.update(overrides)
        return self.client.post(reverse('kyc_aadhaar_start'), data, format='multipart')

    def test_start_stores_document_and_only_last4_digits(self):
        response = self.start()
        self.assertEqual(response.status_code, 201, response.content)
        task = Task.objects.get(id=response.json()['task_id'])
        self.assertEqual(task.status, 'Pending')
        kyc = task.kyc
        self.assertEqual(kyc.aadhaar_last4, '0124')
        self.assertEqual(kyc.provider, 'mock')
        self.assertTrue(kyc.document.name.startswith('kyc/'))
        self.assertNotIn(VALID_AADHAAR, json.dumps(list(KYCSubmission.objects.values()), default=str))

    def test_start_rejects_bad_number_and_file_type(self):
        response = self.start(aadhaar_number='234567890123', document=upload('a.exe'))
        self.assertEqual(response.status_code, 400)
        self.assertIn('aadhaar_number', response.json())
        self.assertIn('document', response.json())
        self.assertFalse(Task.objects.exists())

    def test_provider_rejection_creates_no_task(self):
        with patch.object(MockAadhaarProvider, 'request_otp', side_effect=VerificationError('Invalid Aadhaar')):
            response = self.start()
        self.assertEqual(response.status_code, 502)
        self.assertFalse(Task.objects.exists())

    @patch('hub.celery_tasks.process_kyc_verification.delay')
    def test_otp_submission_queues_once(self, mocked_delay):
        task_id = self.start().json()['task_id']
        url = reverse('kyc_aadhaar_verify_otp')

        response = self.client.post(url, {'task_id': task_id, 'otp': '123456'}, format='json')
        self.assertEqual(response.status_code, 202)
        self.assertEqual(Task.objects.get(id=task_id).status, 'Processing')
        mocked_delay.assert_called_once_with(task_id, '123456')

        again = self.client.post(url, {'task_id': task_id, 'otp': '123456'}, format='json')
        self.assertEqual(again.status_code, 409)
        self.assertEqual(mocked_delay.call_count, 1)

    def test_otp_for_another_users_task_is_404(self):
        other = ProjectUser.objects.create_user(username='other', password='pw')
        task = create_task(user=other, title='Aadhaar KYC')
        KYCSubmission.objects.create(task=task, document='x.png', aadhaar_last4='0124',
                                     full_name='X', provider='mock', provider_reference='r')
        response = self.client.post(reverse('kyc_aadhaar_verify_otp'),
                                    {'task_id': task.id, 'otp': '123456'}, format='json')
        self.assertEqual(response.status_code, 404)

    def _processing_task(self, full_name='Test User'):
        task_id = self.start(full_name=full_name).json()['task_id']
        transition_status(task_id, 'Processing')
        return task_id

    def test_correct_otp_and_matching_name_verifies(self):
        task_id = self._processing_task()
        message = run_kyc_verification(task_id, '123456', now=lambda: FIXED_NOW)
        task = Task.objects.get(id=task_id)
        self.assertEqual(task.status, 'Completed')
        self.assertTrue(task.result_data['verified'])
        self.assertEqual(task.result_data['official_name'], 'Test User')
        self.assertEqual(task.result_data['processed_at'], FIXED_NOW.isoformat())
        self.assertIn('verified=True', message)

    def test_wrong_otp_or_name_mismatch_fails(self):
        wrong_otp = self._processing_task()
        result = run_aadhaar_verification(wrong_otp, '000000')
        self.assertFalse(result['verified'])
        self.assertEqual(result['reason'], 'Invalid OTP.')

        mismatch = self._processing_task(full_name='Somebody Else')
        result = run_aadhaar_verification(mismatch, '123456')
        self.assertFalse(result['verified'])
        self.assertIn('Name does not match', result['reason'])

    def test_purge_keeps_kyc_records(self):
        task_id = self._processing_task()
        run_aadhaar_verification(task_id, '123456')
        plain = create_task(user=self.user, title='Report')
        transition_status(plain.id, 'Processing')
        transition_status(plain.id, 'Completed')
        Task.objects.update(created_at=timezone.now() - timedelta(hours=25))

        self.assertEqual(purge_completed_tasks(), 1)
        self.assertTrue(Task.objects.filter(id=task_id).exists())

    def test_in_memory_dispatcher_records_otp(self):
        dispatcher = InMemoryTaskDispatcher()
        dispatcher.enqueue_kyc_verification(7, '123456')
        self.assertEqual(dispatcher.kyc_verifications, [(7, '123456')])


class SurepassProviderTests(APITransactionTestCase):
    def setUp(self):
        self.provider = SurepassAadhaarProvider(token='t', base_url='https://example.test/')

    def test_requires_token(self):
        with self.assertRaises(VerificationError):
            SurepassAadhaarProvider(token='', base_url='https://example.test')

    def test_maps_provider_responses(self):
        with patch.object(SurepassAadhaarProvider, '_post', return_value={'client_id': 'abc'}):
            self.assertEqual(self.provider.request_otp(VALID_AADHAAR), 'abc')

        data = {'full_name': 'Test User', 'dob': '1990-01-01', 'gender': 'M',
                'address': {'state': 'Odisha'}, 'aadhaar_number': 'XXXXXXXX0124'}
        with patch.object(SurepassAadhaarProvider, '_post', return_value=data) as post:
            profile = self.provider.verify_otp('abc', '123456')
        post.assert_called_once_with('/api/v1/aadhaar-v2/submit-otp', {'client_id': 'abc', 'otp': '123456'})
        self.assertEqual(profile['state'], 'Odisha')
        self.assertEqual(profile['aadhaar_last4'], '0124')

    def test_unsuccessful_payload_raises(self):
        class FakeResponse:
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def read(self): return b'{"success": false, "message": "Invalid OTP"}'

        with patch('hub.kyc_providers.urllib.request.urlopen', return_value=FakeResponse()):
            with self.assertRaisesMessage(VerificationError, 'Invalid OTP'):
                self.provider.verify_otp('abc', '000000')
