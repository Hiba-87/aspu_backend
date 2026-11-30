from django.contrib.auth import get_user_model
from rest_framework import serializers

from academics.models import College, Course, CourseLevel, Track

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


class CourseAssignmentTrackSerializer(serializers.ModelSerializer):
    class Meta:
        model = Track
        fields = ('id', 'name')


class CourseAssignmentLevelSerializer(serializers.ModelSerializer):
    class Meta:
        model = CourseLevel
        fields = ('id', 'name')


class CourseAssignmentPrerequisiteSerializer(serializers.ModelSerializer):
    class Meta:
        model = Course
        fields = ('id', 'code', 'name')


class CourseAssignmentCourseSerializer(serializers.ModelSerializer):
    college = CourseAssignmentCollegeSerializer(read_only=True)
    track = CourseAssignmentTrackSerializer(read_only=True)
    level = CourseAssignmentLevelSerializer(read_only=True)
    prerequisite = CourseAssignmentPrerequisiteSerializer(read_only=True)
    credit_hours = serializers.DecimalField(
        max_digits=6, decimal_places=2, read_only=True
    )

    class Meta:
        model = Course
        fields = (
            'id',
            'code',
            'name',
            'college',
            'track',
            'level',
            'prerequisite',
            'theory_hours',
            'practical_hours',
            'credit_hours',
            'spec_state',
            'cycle_no',
        )


class CourseTeacherSerializer(serializers.ModelSerializer):
    course = serializers.PrimaryKeyRelatedField(
        queryset=Course.objects.filter(deleted_at__isnull=True)
    )
    doctor = serializers.PrimaryKeyRelatedField(
        queryset=User.objects.filter(deleted_at__isnull=True)
    )
    assignment_type = serializers.ChoiceField(
        choices=AssignmentType.choices,
        required=True,
    )

    class Meta:
        model = CourseTeacher
        fields = ('course', 'doctor', 'assignment_type')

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


class CourseResponsibilityTransferSerializer(serializers.Serializer):
    doctor = serializers.PrimaryKeyRelatedField(
        queryset=User.objects.filter(deleted_at__isnull=True)
    )

    def validate_doctor(self, doctor):
        if not doctor.roles.filter(code='doctor').exists():
            raise serializers.ValidationError(
                'يجب أن يحمل المستخدم دور الدكتور لإسناد مقرر إليه.'
            )
        return doctor


class CourseTeacherReadSerializer(serializers.ModelSerializer):
    doctor = CourseAssignmentDoctorSerializer(read_only=True)
    course = CourseAssignmentCourseSerializer(read_only=True)

    class Meta:
        model = CourseTeacher
        fields = ('id', 'assignment_type', 'assigned_at', 'doctor', 'course')
