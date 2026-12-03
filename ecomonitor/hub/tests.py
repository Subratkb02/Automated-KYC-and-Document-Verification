from datetime import datetime, timedelta, timezone as dt_timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from asgiref.sync import async_to_sync
from django.test import AsyncClient
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APITransactionTestCase
from rest_framework_simplejwt.tokens import AccessToken

from ecomonitor.settings import parse_env_file
from .celery_tasks import purge_completed_tasks
from .kyc import KYCDocument, evaluate_kyc_document, submit_kyc_verification
from .models import AuditLog, ProjectUser, Task
from .task_execution import InMemoryTaskDispatcher, run_heavy_task, run_kyc_verification
from .task_lifecycle import (
    InvalidTaskTransitionError,
    TaskNotFoundError,
    create_task,
    list_user_tasks,
    transition_status,
)


class TaskModelAndApiTests(APITransactionTestCase):
    def setUp(self):
        self.user = ProjectUser.objects.create_user(
            username='alice', password='secure-test-password'
        )
        self.other_user = ProjectUser.objects.create_user(
            username='bob', password='secure-test-password'
        )
        self.access_token = str(AccessToken.for_user(self.user))
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {self.access_token}')
        self.async_client = AsyncClient()

    def async_get(self, url):
        return async_to_sync(self.async_client.get)(
            url,
            headers={'Authorization': f'Bearer {self.access_token}'},
        )

    def test_jwt_authentication_returns_an_access_token(self):
        self.client.credentials()
        response = self.client.post(
            reverse('token_obtain_pair'),
            {'username': 'alice', 'password': 'secure-test-password'},
            content_type='application/json',
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn('access', response.json())

    def test_sync_crud_is_scoped_to_the_authenticated_user(self):
        response = self.client.post(
            reverse('task_list'), {'title': 'Quarterly report'}, content_type='application/json'
        )
        self.assertEqual(response.status_code, 201)
        task_id = response.json()['id']
        self.assertEqual(Task.objects.get(id=task_id).user, self.user)

        response = self.client.get(reverse('task_list'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()[0]['id'], task_id)

        response = self.client.patch(
            reverse('task_detail', args=[task_id]),
            {'title': 'Updated report', 'status': 'Processing'},
            content_type='application/json',
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['status'], 'Processing')
        self.assertTrue(
            AuditLog.objects.filter(
                task_id=task_id, previous_status='Pending', new_status='Processing'
            ).exists()
        )

        response = self.client.delete(reverse('task_detail', args=[task_id]))
        self.assertEqual(response.status_code, 204)
        self.assertFalse(Task.objects.filter(id=task_id).exists())

    def test_task_detail_does_not_expose_another_users_task(self):
        task = Task.objects.create(title='Private task', user=self.other_user)
        response = self.client.get(reverse('task_detail', args=[task.id]))
        self.assertEqual(response.status_code, 404)

    @patch('hub.celery_tasks.process_heavy_task.delay')
    def test_trigger_queues_a_pending_task(self, mocked_delay):
        response = self.client.post(
            reverse('trigger_task'), {'title': 'Generated report'}, content_type='application/json'
        )
        self.assertEqual(response.status_code, 201)
        task = Task.objects.get(id=response.json()['task_id'])
        self.assertEqual(task.status, 'Pending')
        mocked_delay.assert_called_once_with(task.id)

    def test_async_status_endpoint_returns_multiple_owned_tasks(self):
        first = Task.objects.create(title='First', user=self.user, status='Processing')
        second = Task.objects.create(title='Second', user=self.user, status='Completed')
        Task.objects.create(title='Hidden', user=self.other_user, status='Completed')
        response = self.async_get(
            f"{reverse('check_status')}?ids={first.id},{second.id}",
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual([task['id'] for task in response.json()['tasks']], [first.id, second.id])

    def test_async_status_endpoint_rejects_invalid_ids_and_missing_authentication(self):
        response = async_to_sync(self.async_client.get)(
            f"{reverse('check_status')}?ids=not-a-number"
        )
        self.assertEqual(response.status_code, 401)

        response = self.async_get(f"{reverse('check_status')}?ids=invalid")
        self.assertEqual(response.status_code, 400)

    def test_periodic_purge_removes_only_completed_tasks_older_than_24_hours(self):
        old_completed = Task.objects.create(title='Old', user=self.user, status='Completed')
        recent_completed = Task.objects.create(title='Recent', user=self.user, status='Completed')
        old_pending = Task.objects.create(title='Waiting', user=self.user, status='Pending')
        Task.objects.filter(id__in=[old_completed.id, old_pending.id]).update(
            created_at=timezone.now() - timedelta(hours=25)
        )

        purge_completed_tasks.run()

        self.assertFalse(Task.objects.filter(id=old_completed.id).exists())
        self.assertTrue(Task.objects.filter(id=recent_completed.id).exists())
        self.assertTrue(Task.objects.filter(id=old_pending.id).exists())


class TaskLifecycleTests(APITransactionTestCase):
    def setUp(self):
        self.user = ProjectUser.objects.create_user(
            username='lifecycle-user', password='secure-test-password'
        )

    def test_create_and_forward_transitions_record_audit_logs(self):
        task = create_task(user=self.user, title='Generate report')
        self.assertEqual(task.status, 'Pending')

        processing = transition_status(task.id, 'Processing')
        self.assertEqual(processing.status, 'Processing')

        # Same-status call is a no-op and does not append a duplicate AuditLog
        same = transition_status(task.id, 'Processing')
        self.assertEqual(same.status, 'Processing')

        completed = transition_status(task.id, 'Completed', result_data={'ok': True})
        self.assertEqual(completed.status, 'Completed')
        self.assertEqual(completed.result_data, {'ok': True})

        logs = list(AuditLog.objects.filter(task=task).order_by('id').values_list('previous_status', 'new_status'))
        self.assertEqual(
            logs,
            [
                (None, 'Pending'),
                ('Pending', 'Processing'),
                ('Processing', 'Completed'),
            ],
        )

    def test_invalid_transition_and_missing_task_raise_domain_errors(self):
        task = create_task(user=self.user, title='Report')
        with self.assertRaises(InvalidTaskTransitionError):
            transition_status(task.id, 'Completed')

        transition_status(task.id, 'Processing')
        transition_status(task.id, 'Completed')
        with self.assertRaises(InvalidTaskTransitionError):
            transition_status(task.id, 'Pending')

        with self.assertRaises(TaskNotFoundError):
            transition_status(999999, 'Processing')

    def test_list_user_tasks_scopes_by_user_and_ids(self):
        first = create_task(user=self.user, title='First')
        second = create_task(user=self.user, title='Second')
        other = ProjectUser.objects.create_user(username='other', password='pw')
        create_task(user=other, title='Other')

        all_mine = list_user_tasks(self.user)
        self.assertEqual([t['id'] for t in all_mine], [first.id, second.id])

        filtered = list_user_tasks(self.user, task_ids=[second.id])
        self.assertEqual([t['id'] for t in filtered], [second.id])


class TaskExecutionAndKYCTests(APITransactionTestCase):
    def setUp(self):
        self.user = ProjectUser.objects.create_user(
            username='kyc-user', first_name='Ada', last_name='Lovelace', password='pw'
        )
        self.fixed_now = datetime(2026, 11, 28, 12, 0, tzinfo=dt_timezone.utc)

    def test_run_heavy_task_executes_with_injected_sleep_and_clock(self):
        task = create_task(user=self.user, title='Heavy job')
        slept: list[float] = []

        message = run_heavy_task(task.id, sleep=slept.append, now=lambda: self.fixed_now)

        task.refresh_from_db()
        self.assertEqual(slept, [10])
        self.assertEqual(task.status, 'Completed')
        self.assertEqual(task.result_data['processed_at'], self.fixed_now.isoformat())
        self.assertIn('finished processing', message)
        self.assertEqual(run_heavy_task(999999, sleep=slept.append), 'Task 999999 not found.')

    def test_submit_and_run_kyc_verification_with_in_memory_dispatcher(self):
        dispatcher = InMemoryTaskDispatcher()
        valid_doc = KYCDocument(
            document_type='passport',
            document_number='P12345',
            image_url='https://example.com/p.png',
        )
        task = submit_kyc_verification(self.user, valid_doc, dispatcher=dispatcher)
        self.assertEqual(task.title, 'KYC Verification - Passport')
        self.assertEqual(dispatcher.kyc_verifications, [(task.id, valid_doc)])

        slept: list[float] = []
        run_kyc_verification(task.id, valid_doc, sleep=slept.append, now=lambda: self.fixed_now)
        task.refresh_from_db()
        self.assertEqual(slept, [5])
        self.assertEqual(task.status, 'Completed')
        self.assertTrue(task.result_data['verified'])
        self.assertEqual(task.result_data['confidence_score'], 0.98)
        self.assertEqual(task.result_data['matched_name'], 'Ada Lovelace')

        rejected = evaluate_kyc_document(
            {'document_type': 'passport', 'document_number': 'X999', 'image_url': 'https://example.com/r.png'},
            user=self.user,
            now=lambda: self.fixed_now,
        )
        self.assertFalse(rejected['verified'])
        self.assertEqual(rejected['confidence_score'], 0.45)

    def test_parse_env_file_is_pure_and_handles_quotes_and_exports(self):
        with TemporaryDirectory() as tmpdir:
            env_file = Path(tmpdir) / '.env'
            env_file.write_text(
                "# comment\nexport FOO='bar'\nBAZ=\"qux\"\nFOO=ignored\n",
                encoding='utf-8',
            )
            self.assertEqual(parse_env_file(env_file), {'FOO': 'bar', 'BAZ': 'qux'})
            self.assertEqual(parse_env_file(Path(tmpdir) / 'missing.env'), {})
