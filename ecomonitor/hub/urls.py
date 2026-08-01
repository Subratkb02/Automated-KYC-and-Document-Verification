from django.urls import path
from . import views

urlpatterns = [
    path('tasks/', views.task_list, name='task_list'),
    path('tasks/<int:task_id>/', views.task_detail, name='task_detail'),
    path('tasks/trigger/', views.trigger_task, name='trigger_task'),
    path('tasks/status/', views.check_task_status_async, name='check_status'),
]
