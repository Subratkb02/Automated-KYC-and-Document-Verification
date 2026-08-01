from asgiref.sync import sync_to_async
from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework.response import Response

from .celery_tasks import process_heavy_task
from .models import Task
from .serializers import TaskCreateSerializer, TaskSerializer

from django.http import HttpResponse

def home_view(request):
    _ = request
    return HttpResponse("<h1>EcoMonitor is running</h1>", status=200)

@api_view(['GET', 'POST'])
@authentication_classes([JWTAuthentication])
@permission_classes([IsAuthenticated])
def task_list(request):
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
    serializer = TaskCreateSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    task = serializer.save(user=request.user, status='Pending')

    process_heavy_task.delay(task.id)

    return Response(
        {
            'message': 'Task created and queued successfully.',
            'task_id': task.id,
            'status': task.status,
        },
        status=201,
    )


async def check_task_status_async(request):
    if request.method != 'GET':
        return JsonResponse({'detail': 'Method not allowed.'}, status=405)

    ids_param = request.GET.get('ids', '')
    task_ids = []
    
    if ids_param:
        try:
            task_ids = [
                int(value.strip()) for value in ids_param.split(',') if value.strip()
            ]
        except ValueError:
            return JsonResponse(
                {'detail': 'ids must be a comma-separated list of integers.'},
                status=400,
            )

    @sync_to_async
    def get_tasks_from_db():
        queryset = Task.objects.all().order_by('id')
        if task_ids:
            queryset = queryset.filter(id__in=task_ids)
        return list(queryset.values('id', 'title', 'status', 'result_data', 'created_at'))

    tasks = await get_tasks_from_db()
    
    return JsonResponse({'tasks': tasks}, status=200)