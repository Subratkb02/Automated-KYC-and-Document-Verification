from typing import Any, cast
from asgiref.sync import sync_to_async
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, render
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework.response import Response

from .celery_tasks import process_heavy_task, process_kyc_verification
from .models import Task, ProjectUser
from .serializers import (
    TaskCreateSerializer, 
    TaskSerializer, 
    KYCTaskCreateSerializer, 
    SignupSerializer
)


def home_view(request):
    """Renders the unified authentication and KYC dashboard UI."""
    return render(request, 'kyc_dashboard.html')


def auth_page_view(request):
    """Renders the standalone authentication view if needed."""
    return render(request, 'auth.html')


@api_view(['POST'])
def api_signup_view(request):
    """Handles new user registration."""
    serializer = SignupSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    user = cast(ProjectUser, serializer.save())
    return Response(
        {
            'message': 'Account created successfully! Please log in.',
            'username': user.username
        },
        status=201
    )


@api_view(['GET', 'POST'])
@authentication_classes([JWTAuthentication])
@permission_classes([IsAuthenticated])
def task_list(request):
    """Lists or creates generic tasks for the authenticated user."""
    if request.method == 'GET':
        tasks = Task.objects.filter(user=request.user).order_by('-created_at')
        return Response(TaskSerializer(tasks, many=True).data)

    serializer = TaskCreateSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    task = serializer.save(user=request.user, status='Pending')
    return Response(TaskSerializer(task).data, status=201)


@api_view(['GET', 'PATCH', 'DELETE'])
@authentication_classes([JWTAuthentication])
@permission_classes([IsAuthenticated])
def task_detail(request, task_id):
    """Retrieves, updates, or deletes a specific task."""
    task = get_object_or_404(Task, id=task_id, user=request.user)

    if request.method == 'GET':
        return Response(TaskSerializer(task).data)

    if request.method == 'PATCH':
        serializer = TaskSerializer(task, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)

    task.delete()
    return Response(status=204)


@api_view(['POST'])
@authentication_classes([JWTAuthentication])
@permission_classes([IsAuthenticated])
def trigger_task(request):
    """Triggers a heavy background processing task via Celery."""
    serializer = TaskCreateSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    task = cast(Task, serializer.save(user=request.user, status='Pending'))
    process_heavy_task.delay(task.pk)
    return Response(
        {'message': 'Task created and queued successfully.', 'task_id': task.pk, 'status': task.status},
        status=201,
    )


@api_view(['POST'])
@authentication_classes([JWTAuthentication])
@permission_classes([IsAuthenticated])
def trigger_kyc_verification(request):
    """Triggers an asynchronous KYC document verification task."""
    serializer = KYCTaskCreateSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    doc_data = cast(dict[str, Any], serializer.validated_data)
    document_type = str(doc_data.get('document_type', '')).capitalize()
    
    task = Task.objects.create(
        title=f"KYC Verification - {document_type}",
        status='Pending',
        user=request.user,
    )
    process_kyc_verification.delay(task.pk, doc_data)
    return Response(
        {
            'message': 'KYC verification task queued successfully.',
            'task_id': task.pk,
            'status': task.status,
        },
        status=201,
    )


async def check_task_status_async(request):
    """Asynchronous endpoint to poll live task status and results."""
    if request.method != 'GET':
        return JsonResponse({'detail': 'Method not allowed.'}, status=405)

    if not request.META.get('HTTP_AUTHORIZATION'):
        return JsonResponse({'detail': 'Authentication credentials were not provided.'}, status=401)

    user = await _authenticate_async(request)
    if user is None:
        return JsonResponse({'detail': 'Authentication credentials were not provided.'}, status=401)

    ids_param = request.GET.get('ids', '')
    try:
        task_ids = [int(value.strip()) for value in ids_param.split(',') if value.strip()]
    except ValueError:
        return JsonResponse(
            {'detail': 'ids must be a comma-separated list of integers.'}, status=400
        )

    @sync_to_async(thread_sensitive=False)
    def get_tasks():
        queryset = Task.objects.filter(user=user).order_by('id')
        if task_ids:
            queryset = queryset.filter(id__in=task_ids)
        return list(queryset.values('id', 'title', 'status', 'result_data', 'created_at'))

    tasks = await get_tasks()
    return JsonResponse({'tasks': tasks}, status=200)


async def _authenticate_async(request):
    """Helper method to validate JWT tokens asynchronously for async views."""
    try:
        authentication = JWTAuthentication()
        raw_token = authentication.get_raw_token(authentication.get_header(request))
        if not raw_token:
            return None
        validated_token = cast(dict[str, Any], authentication.get_validated_token(raw_token))
        user_id = validated_token.get('user_id')
        if user_id is None:
            return None
        return await ProjectUser.objects.aget(pk=user_id, is_active=True)
    except Exception:
        return None