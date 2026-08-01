from rest_framework import serializers
from .models import Task, ProjectUser


class SignupSerializer(serializers.ModelSerializer):
    password = serializers.CharField(write_only=True, min_length=6)

    class Meta:
        model = ProjectUser
        fields = ('username', 'email', 'password')

    def create(self, validated_data):
        user = ProjectUser.objects.create_user(
            username=validated_data['username'],
            email=validated_data.get('email', ''),
            password=validated_data['password']
        )
        return user


class TaskSerializer(serializers.ModelSerializer):
    class Meta:
        model = Task
        fields = ("id", "title", "status", "created_at", "result_data")
        read_only_fields = ("id", "created_at", "result_data")


class TaskCreateSerializer(serializers.ModelSerializer):
    class Meta:
        model = Task
        fields = ("title",)


class KYCTaskCreateSerializer(serializers.Serializer):
    document_type = serializers.CharField(max_length=50)  # e.g., 'passport', 'drivers_license'
    document_number = serializers.CharField(max_length=100)
    image_url = serializers.URLField()