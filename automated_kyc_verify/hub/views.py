from typing import Any, cast
from asgiref.sync import sync_to_async
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, render
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework_simplejwt.exceptions import InvalidToken, TokenError

from .kyc import KYCStateError, start_aadhaar_kyc, submit_aadhaar_otp
from .kyc_providers import VerificationError
from .models import Task, ProjectUser
from .task_execution import CeleryTaskDispatcher
from .task_lifecycle import (
    InvalidTaskTransitionError,
    create_task,
    list_user_tasks,
    transition_status,
)
from .serializers import (
    AadhaarKYCStartSerializer,
    AadhaarOTPSerializer,
    SignupSerializer,
    TaskCreateSerializer,
    TaskSerializer,
)


def home_view(request):
    """Renders the unified authentication and KYC dashboard UI."""
    return render(request, 'kyc_dashboard.html')


def _create_task_from_request(request) -> Task:
    serializer = TaskCreateSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    return create_task(
        user=request.user,
        title=cast(dict[str, Any], serializer.validated_data)['title'],
    )


@api_view(['POST'])
@authentication_classes([])
@permission_classes([AllowAny])
def api_signup_view(request):
    """Handles new user registration."""
    serializer = SignupSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    user = cast(ProjectUser, serializer.save())
    return Response(
        {
            'message': 'Account created successfully! Please log in.',
            'username': user.username,
        },
        status=201,
    )


@api_view(['GET', 'POST'])
def task_list(request):
    """Lists or creates generic tasks for the authenticated user."""
    if request.method == 'GET':
        tasks = Task.objects.filter(user=request.user).order_by('-created_at')
        return Response(TaskSerializer(tasks, many=True).data)

    return Response(TaskSerializer(_create_task_from_request(request)).data, status=201)


@api_view(['GET', 'PATCH', 'DELETE'])
def task_detail(request, task_id):
    """Retrieves, updates, or deletes a specific task."""
    task = get_object_or_404(Task, id=task_id, user=request.user)

    if request.method == 'GET':
        return Response(TaskSerializer(task).data)

    if request.method == 'PATCH':
        serializer = TaskSerializer(task, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        validated = cast(dict[str, Any], serializer.validated_data)
        try:
            updated_task = transition_status(
                task.pk,
                validated.get('status', task.status),
                title=validated.get('title'),
            )
        except InvalidTaskTransitionError as exc:
            return Response({'detail': str(exc)}, status=400)
        return Response(TaskSerializer(updated_task).data)

    task.delete()
    return Response(status=204)


@api_view(['POST'])
def trigger_task(request):
    """Triggers a heavy background processing task via the configured dispatcher."""
    task = _create_task_from_request(request)
    CeleryTaskDispatcher().enqueue_heavy_task(task.pk)
    return Response(
        {'message': 'Task created and queued successfully.', 'task_id': task.pk, 'status': task.status},
        status=201,
    )


@api_view(['POST'])
def start_aadhaar_kyc_view(request):
    """Step 1: upload the Aadhaar document and have UIDAI send an OTP to the linked mobile."""
    serializer = AadhaarKYCStartSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    data = cast(dict[str, Any], serializer.validated_data)
    try:
        task = start_aadhaar_kyc(
            request.user,
            aadhaar_number=data['aadhaar_number'],
            full_name=data['full_name'],
            document=data['document'],
        )
    except VerificationError as exc:
        return Response({'detail': str(exc)}, status=502)
    return Response(
        {
            'message': 'OTP sent to the mobile number linked with this Aadhaar.',
            'task_id': task.pk,
            'status': task.status,
        },
        status=201,
    )


@api_view(['POST'])
def submit_aadhaar_otp_view(request):
    """Step 2: submit the OTP; verification against UIDAI runs in the background."""
    serializer = AadhaarOTPSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    data = cast(dict[str, Any], serializer.validated_data)
    try:
        task = submit_aadhaar_otp(
            request.user, data['task_id'], data['otp'], dispatcher=CeleryTaskDispatcher()
        )
    except Task.DoesNotExist:
        return Response({'detail': 'KYC task not found.'}, status=404)
    except KYCStateError as exc:
        return Response({'detail': str(exc)}, status=409)
    return Response(
        {'message': 'OTP submitted, verifying.', 'task_id': task.pk, 'status': task.status},
        status=202,
    )


async def check_task_status_async(request):
    """Asynchronous endpoint to poll live task status and results."""
    if request.method != 'GET':
        return JsonResponse({'detail': 'Method not allowed.'}, status=405)

    authentication = JWTAuthentication()
    header = authentication.get_header(request)
    raw_token = authentication.get_raw_token(header) if header else None
    if not raw_token:
        return JsonResponse({'detail': 'Authentication credentials were not provided.'}, status=401)

    try:
        validated_token = cast(dict[str, Any], authentication.get_validated_token(raw_token))
        user_id = validated_token.get('user_id')
        if user_id is None:
            return JsonResponse({'detail': 'Authentication credentials were not provided.'}, status=401)
        user = await ProjectUser.objects.aget(pk=user_id, is_active=True)
    except (InvalidToken, TokenError, ProjectUser.DoesNotExist):
        return JsonResponse({'detail': 'Authentication credentials were not provided.'}, status=401)

    ids_param = request.GET.get('ids', '')
    try:
        task_ids = [int(value.strip()) for value in ids_param.split(',') if value.strip()]
    except ValueError:
        return JsonResponse({'detail': 'ids must be a comma-separated list of integers.'}, status=400)

    tasks = await sync_to_async(list_user_tasks, thread_sensitive=False)(
        user, task_ids=task_ids or None
    )
    return JsonResponse({'tasks': tasks}, status=200)
