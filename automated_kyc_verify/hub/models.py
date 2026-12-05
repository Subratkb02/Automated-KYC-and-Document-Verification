from django.db import models
from django.contrib.auth.models import AbstractUser

class ProjectUser(AbstractUser):
    pass

class Task(models.Model):
    STATUS_CHOICES = [
        ('Pending', 'Pending'),
        ('Processing', 'Processing'),
        ('Completed', 'Completed'),
    ]

    title = models.CharField(max_length=255)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='Pending')
    created_at = models.DateTimeField(auto_now_add=True)
    result_data = models.JSONField(null=True, blank=True)
    user = models.ForeignKey(ProjectUser, on_delete=models.CASCADE, related_name='tasks')

    def __str__(self):
        return f"Task {self.id}: {self.title} ({self.status})"

class KYCSubmission(models.Model):
    """An Aadhaar document uploaded for online verification. Only the last 4 digits are kept."""

    task = models.OneToOneField(Task, on_delete=models.CASCADE, related_name='kyc')
    document = models.FileField(upload_to='kyc/%Y/%m/')
    aadhaar_last4 = models.CharField(max_length=4)
    full_name = models.CharField(max_length=150)
    provider = models.CharField(max_length=30)
    provider_reference = models.CharField(max_length=255)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"KYC {self.id}: XXXX{self.aadhaar_last4} ({self.full_name})"


class AuditLog(models.Model):
    task = models.ForeignKey(Task, on_delete=models.CASCADE, related_name='logs')
    previous_status = models.CharField(max_length=20, null=True, blank=True)
    new_status = models.CharField(max_length=20)
    changed_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"AuditLog {self.id} for Task {self.task_id}: {self.previous_status} -> {self.new_status}"

