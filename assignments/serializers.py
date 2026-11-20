from django.contrib.auth import get_user_model
from rest_framework import serializers

from academics.models import College, Course

from .models import AssignmentType, CourseTeacher

User = get_user_model()


class CourseAssignmentDoctorSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ('id', 'full_name')


class CourseAssignmentCollegeSerializer(serializers.ModelSerializer):
    class Meta:
        model = College
        fields = ('id', 'name')


class CourseAssignmentCourseSerializer(serializers.ModelSerializer):
    college = CourseAssignmentCollegeSerializer(read_only=True)

    class Meta:
        model = Course
        fields = ('id', 'code', 'name', 'college')


class CourseTeacherSerializer(serializers.ModelSerializer):
    course = serializers.PrimaryKeyRelatedField(
        queryset=Course.objects.filter(deleted_at__isnull=True)
    )
    doctor = serializers.PrimaryKeyRelatedField(
        queryset=User.objects.filter(deleted_at__isnull=True)
    )

    class Meta:
        model = CourseTeacher
        fields = ('course', 'doctor')

    def validate_doctor(self, doctor):
        if not doctor.roles.filter(code='doctor').exists():
            raise serializers.ValidationError(
                'يجب أن يحمل المستخدم دور الدكتور لإسناد مقرر إليه.'
            )
        return doctor

    def to_representation(self, instance):
        return CourseTeacherReadSerializer(
            instance, context=self.context
        ).data


class CourseTeacherReadSerializer(serializers.ModelSerializer):
    doctor = CourseAssignmentDoctorSerializer(read_only=True)
    course = CourseAssignmentCourseSerializer(read_only=True)

    class Meta:
        model = CourseTeacher
        fields = ('id', 'assignment_type', 'assigned_at', 'doctor', 'course')
