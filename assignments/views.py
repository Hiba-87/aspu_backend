import uuid

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404
from rest_framework import generics, mixins, status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated, SAFE_METHODS
from rest_framework.response import Response

from accounts.permissions import HasAnyRole
from academics.models import Course

from .models import AssignmentType, CourseTeacher
from .serializers import (
    CourseResponsibilityTransferSerializer,
    CourseTeacherReadSerializer,
    CourseTeacherSerializer,
)


def course_assignments():
    return CourseTeacher.objects.select_related(
        'doctor',
        'course',
        'course__college',
        'course__track',
        'course__level',
        'course__prerequisite',
    )


def validate_assignment_uniqueness(
    course_id, doctor_id, assignment_type, exclude_id=None
):
    duplicate = CourseTeacher.objects.filter(
        course_id=course_id,
        doctor_id=doctor_id,
    )
    if exclude_id is not None:
        duplicate = duplicate.exclude(pk=exclude_id)
    if duplicate.exists():
        raise ValidationError(
            {'doctor': 'يوجد إسناد لهذا الدكتور والمقرر مسبقاً.'}
        )
    if assignment_type == AssignmentType.RESPONSIBLE:
        responsible = CourseTeacher.objects.filter(
            course_id=course_id,
            assignment_type=AssignmentType.RESPONSIBLE,
        )
        if exclude_id is not None:
            responsible = responsible.exclude(pk=exclude_id)
        if responsible.exists():
            raise ValidationError(
                {'course': 'المقرر مسند بالفعل إلى دكتور مسؤول.'}
            )


class CourseAssignmentListCreateView(generics.ListCreateAPIView):
    permission_classes = (IsAuthenticated, HasAnyRole)
    required_roles = ('admin',)

    def get_permissions(self):
        if self.request.method in SAFE_METHODS:
            self.required_roles = ('admin', 'doctor', 'description_manager')
        return super().get_permissions()

    def get_serializer_class(self):
        if self.request.method == 'POST':
            return CourseTeacherSerializer
        return CourseTeacherReadSerializer

    def get_queryset(self):
        queryset = course_assignments().order_by(
            'course__code', 'assignment_type', 'doctor__full_name'
        )
        user = self.request.user
        doctor_id = self.request.query_params.get('doctor')
        role_codes = set(user.roles.values_list('code', flat=True))
        if not role_codes.intersection({'admin', 'description_manager'}):
            if doctor_id is not None:
                try:
                    requested_doctor_id = uuid.UUID(doctor_id)
                except ValueError as exc:
                    raise ValidationError(
                        {'doctor': 'أدخل معرّف دكتور صحيحاً.'}
                    ) from exc
                if requested_doctor_id != user.pk:
                    raise PermissionDenied(
                        'يمكنك استعراض تكليفاتك فقط.'
                    )
            queryset = queryset.filter(
                doctor=user,
                course__deleted_at__isnull=True,
            )
        elif doctor_id is not None:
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
                validate_assignment_uniqueness(
                    course_id,
                    doctor_id,
                    serializer.validated_data['assignment_type'],
                )
                serializer.save(
                    assigned_by=self.request.user,
                )
        except IntegrityError:
            validate_assignment_uniqueness(
                course_id,
                doctor_id,
                serializer.validated_data['assignment_type'],
            )
            raise


class CourseAssignmentDetailView(
    mixins.RetrieveModelMixin,
    mixins.UpdateModelMixin,
    mixins.DestroyModelMixin,
    generics.GenericAPIView,
):
    permission_classes = (IsAuthenticated, HasAnyRole)
    required_roles = ('admin',)
    lookup_url_kwarg = 'assignment_id'

    def get_permissions(self):
        if self.request.method in SAFE_METHODS:
            self.required_roles = ('admin', 'description_manager')
        return super().get_permissions()

    def get_serializer_class(self):
        if self.request.method in ('PUT', 'PATCH'):
            return CourseTeacherSerializer
        return CourseTeacherReadSerializer

    def get_queryset(self):
        return course_assignments()

    def get(self, request, *args, **kwargs):
        return self.retrieve(request, *args, **kwargs)

    def patch(self, request, *args, **kwargs):
        return self.partial_update(request, *args, **kwargs)

    def delete(self, request, *args, **kwargs):
        return self.destroy(request, *args, **kwargs)

    def perform_update(self, serializer):
        assignment = serializer.instance
        course_id = serializer.validated_data.get(
            'course', assignment.course
        ).pk
        doctor_id = serializer.validated_data.get(
            'doctor', assignment.doctor
        ).pk
        assignment_type = serializer.validated_data.get(
            'assignment_type', assignment.assignment_type
        )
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
                )
                validate_assignment_uniqueness(
                    course_id,
                    doctor_id,
                    assignment_type,
                    exclude_id=locked_assignment.pk,
                )
                serializer.instance = locked_assignment
                serializer.save(assigned_by=self.request.user)
        except IntegrityError:
            validate_assignment_uniqueness(
                course_id,
                doctor_id,
                assignment_type,
                exclude_id=assignment.pk,
            )
            raise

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
            )
            assignment.delete()


class CourseResponsibilityTransferView(generics.GenericAPIView):
    permission_classes = (IsAuthenticated, HasAnyRole)
    required_roles = ('admin',)
    serializer_class = CourseResponsibilityTransferSerializer
    lookup_url_kwarg = 'assignment_id'

    def post(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        doctor_id = serializer.validated_data['doctor'].pk

        with transaction.atomic():
            assignment_ref = get_object_or_404(
                CourseTeacher.objects.only('course_id'),
                pk=self.kwargs['assignment_id'],
            )
            get_object_or_404(
                Course.objects.select_for_update(),
                pk=assignment_ref.course_id,
                deleted_at__isnull=True,
            )
            assignment = get_object_or_404(
                CourseTeacher.objects.select_for_update().select_related(
                    'doctor', 'course'
                ),
                pk=assignment_ref.pk,
            )
            if assignment.assignment_type != AssignmentType.RESPONSIBLE:
                raise ValidationError({
                    'assignment_id': 'يمكن نقل المسؤولية من إسناد الدكتور المسؤول فقط.'
                })

            doctor = get_object_or_404(
                get_user_model().objects.select_for_update(),
                pk=doctor_id,
                deleted_at__isnull=True,
            )
            if not doctor.roles.filter(code='doctor').exists():
                raise ValidationError({
                    'doctor': 'يجب أن يحمل المستخدم دور الدكتور.'
                })
            if doctor.pk == assignment.doctor_id:
                transferred_assignment = assignment
            else:
                target_assignment = CourseTeacher.objects.select_for_update().filter(
                    course_id=assignment.course_id,
                    doctor_id=doctor.pk,
                ).first()
                if (
                    target_assignment is not None
                    and target_assignment.assignment_type
                    == AssignmentType.RESPONSIBLE
                ):
                    raise ValidationError({
                        'doctor': 'الدكتور المستهدف مسؤول بالفعل عن المقرر.'
                    })

                if target_assignment is not None:
                    assignment.delete()
                    target_assignment.assignment_type = AssignmentType.RESPONSIBLE
                    target_assignment.assigned_by = request.user
                    target_assignment.save(
                        update_fields=('assignment_type', 'assigned_by')
                    )
                    transferred_assignment = target_assignment
                else:
                    assignment.doctor = doctor
                    assignment.assigned_by = request.user
                    assignment.save(update_fields=('doctor', 'assigned_by'))
                    transferred_assignment = assignment

        return Response(
            CourseTeacherReadSerializer(
                transferred_assignment, context=self.get_serializer_context()
            ).data,
            status=status.HTTP_200_OK,
        )
