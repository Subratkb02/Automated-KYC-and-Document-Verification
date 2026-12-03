from django.urls import path

from . import views

urlpatterns = [
    path('signup/', views.api_signup_view, name='api_signup'),
    path('tasks/', views.task_list, name='task_list'),
    path('tasks/trigger/', views.trigger_task, name='trigger_task'),
    path('tasks/status/', views.check_task_status_async, name='check_status'),
    path('tasks/<int:task_id>/', views.task_detail, name='task_detail'),
    path('kyc/verify/', views.trigger_kyc_verification, name='trigger_kyc_verification'),
]
