from datetime import timedelta
from unittest.mock import patch

from asgiref.sync import async_to_sync
from django.test import AsyncClient
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APITransactionTestCase
from rest_framework_simplejwt.tokens import AccessToken

from .celery_tasks import purge_completed_tasks
from .models import AuditLog, ProjectUser, Task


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

    @patch('hub.views.process_heavy_task.delay')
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
