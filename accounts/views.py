from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Prefetch, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import generics, status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView

from .permissions import (
    HasAnyRole,
    MustChangePassword,
    PasswordChangeNotRequired,
)
from .models import AcademicProfile, Role
from .serializers import (
    AccountTokenRefreshSerializer,
    AdminResetPasswordSerializer,
    ChangePasswordSerializer,
    CurrentUserSerializer,
    DoctorListSerializer,
    LoginSerializer,
    ReviewerDetailSerializer,
    ReviewerListSerializer,
    UserCreateSerializer,
    UserManagementSerializer,
    UserUpdateSerializer,
)
from academics.models import Course, Track
from assignments.models import AssignmentType, CourseTeacher


def profile_courses_queryset():
    responsible_assignments = CourseTeacher.objects.filter(
        assignment_type=AssignmentType.RESPONSIBLE
    ).select_related('doctor').prefetch_related('doctor__roles')
    return Course.objects.filter(
        deleted_at__isnull=True
    ).select_related('level').prefetch_related(
        Prefetch(
            'teacher_assignments',
            queryset=responsible_assignments,
            to_attr='profile_responsible_assignments',
        )
    ).order_by('sort_order', 'code')


def doctor_profiles_queryset():
    return (
        get_user_model()
        .objects.filter(
            deleted_at__isnull=True,
            roles__code='doctor',
        )
        .distinct()
        .select_related('academic_profile__college')
        .prefetch_related(
            'roles',
            'course_assignments__doctor',
            'course_assignments__course__college',
            'course_assignments__course__track',
            'course_assignments__course__level',
            'course_assignments__course__prerequisite',
        )
        .order_by('full_name', 'username')
    )


def reviewer_profiles_queryset(include_track_courses=False):
    queryset = (
        get_user_model()
        .objects.filter(
            deleted_at__isnull=True,
            roles__code='reviewer',
        )
        .distinct()
        .select_related(
            'academic_profile__college',
            'reviewed_track__college',
            'reviewed_track__department',
            'reviewed_track__reviewer',
        )
        .prefetch_related('roles')
        .order_by('full_name', 'username')
    )
    if include_track_courses:
        queryset = queryset.prefetch_related(
            Prefetch(
                'reviewed_track__courses',
                queryset=profile_courses_queryset(),
                to_attr='profile_courses',
            )
        )
    return queryset


class LoginView(TokenObtainPairView):
    permission_classes = (AllowAny,)
    serializer_class = LoginSerializer


class AccountTokenRefreshView(TokenRefreshView):
    permission_classes = (AllowAny,)
    serializer_class = AccountTokenRefreshSerializer


class CurrentUserView(generics.RetrieveAPIView):
    permission_classes = (IsAuthenticated,)
    serializer_class = CurrentUserSerializer

    def get_object(self):
        return self.request.user


class ChangePasswordView(generics.GenericAPIView):
    permission_classes = (IsAuthenticated, MustChangePassword)
    serializer_class = ChangePasswordSerializer

    def post(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        user = request.user
        user.set_password(serializer.validated_data['new_password'])
        user.must_change_password = False
        user.save(update_fields=('password', 'must_change_password'))

        return Response(
            {'detail': 'تم تغيير كلمة المرور بنجاح. سجّل الدخول مجدداً.'},
            status=status.HTTP_200_OK,
        )


class AdminResetPasswordView(generics.GenericAPIView):
    permission_classes = (
        IsAuthenticated,
        PasswordChangeNotRequired,
        HasAnyRole,
    )
    required_roles = ('admin',)
    serializer_class = AdminResetPasswordSerializer

    def post(self, request, user_id, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        user = get_object_or_404(
            get_user_model(),
            pk=user_id,
            deleted_at__isnull=True,
        )
        if user.pk == request.user.pk:
            raise PermissionDenied(
                'لا يمكنك إعادة تعيين كلمة مرور حسابك عبر هذه الواجهة.'
            )
        user.set_password(serializer.validated_data['new_password'])
        user.must_change_password = True
        user.save(update_fields=('password', 'must_change_password'))

        return Response(
            {'detail': 'تم تعيين كلمة المرور. يجب على المستخدم تغييرها عند الدخول.'},
            status=status.HTTP_200_OK,
        )


class UserListCreateView(generics.ListCreateAPIView):
    permission_classes = (IsAuthenticated, HasAnyRole)
    required_roles = ('admin',)

    def get_queryset(self):
        return (
            get_user_model()
            .objects.filter(deleted_at__isnull=True)
            .select_related('academic_profile__college')
            .prefetch_related('roles')
            .order_by('full_name', 'username')
        )

    def get_serializer_class(self):
        if self.request.method == 'POST':
            return UserCreateSerializer
        return UserManagementSerializer


class DoctorListView(generics.ListAPIView):
    permission_classes = (IsAuthenticated, HasAnyRole)
    required_roles = ('admin', 'description_manager')
    serializer_class = DoctorListSerializer

    def get_queryset(self):
        return doctor_profiles_queryset()


class DoctorDetailView(generics.RetrieveAPIView):
    permission_classes = (IsAuthenticated, HasAnyRole)
    required_roles = ('admin',)
    serializer_class = DoctorListSerializer
    lookup_url_kwarg = 'doctor_id'

    def get_queryset(self):
        return doctor_profiles_queryset()


class ReviewerListView(generics.ListAPIView):
    permission_classes = (IsAuthenticated, HasAnyRole)
    required_roles = ('admin',)
    serializer_class = ReviewerListSerializer

    def get_queryset(self):
        return reviewer_profiles_queryset()


class ReviewerDetailView(generics.RetrieveAPIView):
    permission_classes = (IsAuthenticated, HasAnyRole)
    required_roles = ('admin',)
    serializer_class = ReviewerDetailSerializer
    lookup_url_kwarg = 'reviewer_id'

    def get_queryset(self):
        return reviewer_profiles_queryset(include_track_courses=True)


class UserDetailView(generics.GenericAPIView):
    permission_classes = (IsAuthenticated, HasAnyRole)
    required_roles = ('admin',)
    serializer_class = UserUpdateSerializer

    def get_queryset(self):
        return get_user_model().objects.filter(deleted_at__isnull=True)

    def patch(self, request, user_id, *args, **kwargs):
        user_model = get_user_model()
        with transaction.atomic():
            user = get_object_or_404(
                user_model.objects.select_for_update().filter(
                    deleted_at__isnull=True
                ),
                pk=user_id,
            )
            serializer = self.get_serializer(
                user, data=request.data, partial=True
            )
            serializer.is_valid(raise_exception=True)
            roles = serializer.validated_data.get(
                'roles', list(user.roles.all())
            )
            role_codes = {role.code for role in roles}
            current_role_codes = set(
                user.roles.values_list('code', flat=True)
            )

            if (
                'doctor' in current_role_codes
                and 'doctor' not in role_codes
                and CourseTeacher.objects.filter(doctor=user).exists()
            ):
                raise ValidationError({
                    'roles': 'لا يمكن إزالة دور الدكتور قبل إلغاء تكليفاته.'
                })
            if (
                'reviewer' in current_role_codes
                and 'reviewer' not in role_codes
                and Track.objects.filter(reviewer=user).exists()
            ):
                raise ValidationError({
                    'roles': 'لا يمكن إزالة دور المراجع قبل إلغاء تكليف المسار.'
                })

            profile = getattr(user, 'academic_profile', None)
            college = serializer.validated_data.get(
                'college', profile.college if profile is not None else None
            )
            assigned_track = Track.objects.filter(reviewer=user).first()
            if (
                'reviewer' in role_codes
                and assigned_track is not None
                and college != assigned_track.college
            ):
                raise ValidationError({
                    'college': 'يجب أن تطابق كلية المراجع كلية المسار المكلف به.'
                })

            if (
                'admin' in current_role_codes
                and 'admin' not in role_codes
            ):
                Role.objects.select_for_update().filter(code='admin').first()
                if user_model.objects.filter(
                    is_active=True,
                    deleted_at__isnull=True,
                    roles__code='admin',
                ).distinct().count() <= 1:
                    raise ValidationError({
                        'roles': 'لا يمكن إزالة دور مدير النظام من حساب الإدارة الوحيد.'
                    })
            serializer.save()
            updated_user = user_model.objects.select_related(
                'academic_profile__college'
            ).prefetch_related('roles').get(pk=user.pk)

        return Response(UserManagementSerializer(updated_user).data)

    def delete(self, request, user_id, *args, **kwargs):
        user_model = get_user_model()
        with transaction.atomic():
            user = get_object_or_404(
                user_model.objects.select_for_update().filter(
                    deleted_at__isnull=True
                ),
                pk=user_id,
            )
            if user.roles.filter(code='admin').exists() or user.is_superuser:
                Role.objects.select_for_update().filter(code='admin').first()
                active_admins = user_model.objects.filter(
                    is_active=True,
                    deleted_at__isnull=True,
                ).filter(Q(roles__code='admin') | Q(is_superuser=True))
                if active_admins.distinct().count() <= 1:
                    raise ValidationError(
                        {'detail': 'لا يمكن حذف حساب مدير النظام الوحيد.'}
                    )

            if CourseTeacher.objects.filter(doctor=user).exists():
                raise ValidationError({
                    'detail': 'لا يمكن حذف الحساب قبل إلغاء تكليفاته للمقررات.'
                })
            if Track.objects.filter(reviewer=user).exists():
                raise ValidationError({
                    'detail': 'لا يمكن حذف الحساب قبل إلغاء تكليف المراجع.'
                })

            user.deleted_at = timezone.now()
            user.is_active = False
            user.save(update_fields=('deleted_at', 'is_active'))
        return Response(status=status.HTTP_204_NO_CONTENT)
