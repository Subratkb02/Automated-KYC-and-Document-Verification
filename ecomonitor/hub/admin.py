from django.contrib import admin
from .models import ProjectUser, Task, AuditLog

@admin.register(ProjectUser)
class ProjectUserAdmin(admin.ModelAdmin):
    list_display = ('username', 'email', 'is_staff', 'is_active')

@admin.register(Task)
class TaskAdmin(admin.ModelAdmin):
    list_display = ('id', 'title', 'status', 'user', 'created_at')
    list_filter = ('status', 'created_at')
    search_fields = ('title', 'user__username')

@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    list_display = ('id', 'task', 'previous_status', 'new_status', 'changed_at')
    list_filter = ('changed_at',)