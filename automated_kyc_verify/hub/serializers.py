from rest_framework import serializers
from .kyc import is_valid_aadhaar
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


class AadhaarKYCStartSerializer(serializers.Serializer):
    MAX_UPLOAD_BYTES = 5 * 1024 * 1024
    ALLOWED_EXTENSIONS = ('.pdf', '.jpg', '.jpeg', '.png')

    aadhaar_number = serializers.CharField(max_length=20)
    full_name = serializers.CharField(max_length=150)
    document = serializers.FileField()

    def validate_aadhaar_number(self, value):
        number = value.replace(' ', '').replace('-', '')
        if not is_valid_aadhaar(number):
            raise serializers.ValidationError('Enter a valid 12-digit Aadhaar number.')
        return number

    def validate_document(self, value):
        if not value.name.lower().endswith(self.ALLOWED_EXTENSIONS):
            raise serializers.ValidationError('Upload a PDF, JPG or PNG file.')
        if value.size > self.MAX_UPLOAD_BYTES:
            raise serializers.ValidationError('File must be 5 MB or smaller.')
        return value


class AadhaarOTPSerializer(serializers.Serializer):
    task_id = serializers.IntegerField()
    otp = serializers.RegexField(r'^\d{6}$', error_messages={'invalid': 'OTP must be 6 digits.'})