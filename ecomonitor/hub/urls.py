from django.urls import path
from . import views

urlpatterns = [
    path('', views.home_view, name='home'),
    path('api/signup/', views.api_signup_view, name='api_signup'),
    path('kyc/verify/', views.trigger_kyc_verification, name='trigger_kyc_verification'),
    path('tasks/status/', views.check_task_status_async, name='check_status'),
]