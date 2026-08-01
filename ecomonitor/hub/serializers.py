from rest_framework import serializers

from .models import Task


class TaskSerializer(serializers.ModelSerializer):

    class Meta:
        model = Task
        fields = ("id", "title", "status", "created_at", "result_data")
        read_only_fields = ("id", "created_at", "result_data")


class TaskCreateSerializer(serializers.ModelSerializer):

    class Meta:
        model = Task
        fields = ("title",)
