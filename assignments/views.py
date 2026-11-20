import uuid

from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404
from rest_framework import generics, mixins, status
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from accounts.permissions import HasAnyRole
from academics.models import Course

from .models import AssignmentType, CourseTeacher
from .serializers import CourseTeacherReadSerializer, CourseTeacherSerializer


def responsible_assignments():
    return CourseTeacher.objects.filter(
        assignment_type=AssignmentType.RESPONSIBLE
    ).select_related(
        'doctor', 'course', 'course__college'
    )


def raise_assignment_conflict(course_id, doctor_id):
    if CourseTeacher.objects.filter(
        course_id=course_id, doctor_id=doctor_id
    ).exists():
        raise ValidationError(
            {'doctor': 'يوجد إسناد لهذا الدكتور والمقرر مسبقاً.'}
        )
    raise ValidationError(
        {'course': 'المقرر مسند بالفعل إلى دكتور مسؤول.'}
    )


class CourseAssignmentListCreateView(generics.ListCreateAPIView):
    permission_classes = (IsAuthenticated, HasAnyRole)
    required_roles = ('admin',)

    def get_serializer_class(self):
        if self.request.method == 'POST':
            return CourseTeacherSerializer
        return CourseTeacherReadSerializer

    def get_queryset(self):
        queryset = responsible_assignments().order_by(
            'course__code', 'doctor__full_name'
        )
        doctor_id = self.request.query_params.get('doctor')
        if doctor_id is not None:
            try:
                doctor_id = uuid.UUID(doctor_id)
            except ValueError as exc:
                raise ValidationError(
                    {'doctor': 'أدخل معرّف دكتور صحيحاً.'}
                ) from exc
            queryset = queryset.filter(doctor_id=doctor_id)
        return queryset

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        self.perform_create(serializer)
        headers = self.get_success_headers(serializer.data)
        return Response(
            serializer.data, status=status.HTTP_201_CREATED, headers=headers
        )

    def perform_create(self, serializer):
        course_id = serializer.validated_data['course'].pk
        doctor_id = serializer.validated_data['doctor'].pk
        try:
            with transaction.atomic():
                get_object_or_404(
                    Course.objects.select_for_update(),
                    pk=course_id,
                    deleted_at__isnull=True,
                )
                if CourseTeacher.objects.filter(
                    course_id=course_id,
                    assignment_type=AssignmentType.RESPONSIBLE,
                ).exists():
                    raise_assignment_conflict(course_id, doctor_id)
                serializer.save(
                    assignment_type=AssignmentType.RESPONSIBLE,
                    assigned_by=self.request.user,
                )
        except IntegrityError:
            raise_assignment_conflict(course_id, doctor_id)


class CourseAssignmentDetailView(
    mixins.UpdateModelMixin,
    mixins.DestroyModelMixin,
    generics.GenericAPIView,
):
    serializer_class = CourseTeacherSerializer
    permission_classes = (IsAuthenticated, HasAnyRole)
    required_roles = ('admin',)
    lookup_url_kwarg = 'assignment_id'

    def get_queryset(self):
        return responsible_assignments()

    def patch(self, request, *args, **kwargs):
        return self.partial_update(request, *args, **kwargs)

    def delete(self, request, *args, **kwargs):
        return self.destroy(request, *args, **kwargs)

    def perform_update(self, serializer):
        assignment = serializer.instance
        course_id = assignment.course_id
        doctor_id = serializer.validated_data.get(
            'doctor', assignment.doctor
        ).pk
        try:
            with transaction.atomic():
                get_object_or_404(
                    Course.objects.select_for_update(),
                    pk=course_id,
                    deleted_at__isnull=True,
                )
                locked_assignment = get_object_or_404(
                    CourseTeacher.objects.select_for_update(),
                    pk=assignment.pk,
                    assignment_type=AssignmentType.RESPONSIBLE,
                )
                if CourseTeacher.objects.filter(
                    course_id=course_id,
                    doctor_id=doctor_id,
                ).exclude(pk=locked_assignment.pk).exists():
                    raise_assignment_conflict(course_id, doctor_id)
                serializer.instance = locked_assignment
                serializer.save(assigned_by=self.request.user)
        except IntegrityError:
            raise_assignment_conflict(course_id, doctor_id)

    def update(self, request, *args, **kwargs):
        partial = kwargs.pop('partial', False)
        instance = self.get_object()
        serializer = self.get_serializer(
            instance, data=request.data, partial=partial
        )
        serializer.is_valid(raise_exception=True)
        self.perform_update(serializer)
        return Response(serializer.data)

    def perform_destroy(self, instance):
        with transaction.atomic():
            get_object_or_404(
                Course.objects.select_for_update(), pk=instance.course_id
            )
            assignment = get_object_or_404(
                CourseTeacher.objects.select_for_update(),
                pk=instance.pk,
                assignment_type=AssignmentType.RESPONSIBLE,
            )
            assignment.delete()
