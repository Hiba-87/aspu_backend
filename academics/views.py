import uuid

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.db.models import Prefetch, Q
from django.db.models.deletion import ProtectedError
from django.shortcuts import get_object_or_404
from django.utils import timezone
from accounts.models import AcademicProfile
from rest_framework import generics, mixins, status
from rest_framework.exceptions import APIException, PermissionDenied, ValidationError
from rest_framework.generics import ListCreateAPIView
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from accounts.permissions import (
    HasAnyRole,
    IsAdminOrReadOnlyScoped,
    PasswordChangeNotRequired,
)
from assignments.models import AssignmentType, CourseTeacher
from descriptions.models import SpecSubmission
from descriptions.serializers import submission_read_queryset

from .models import College, Course, CourseLevel, SpecState, StudentOutcome, Track
from .serializers import (
    AdminCourseProfileSerializer,
    CollegeSerializer,
    CourseLevelSerializer,
    CourseSerializer,
    ReviewerAssignmentReadSerializer,
    ReviewerAssignmentWriteSerializer,
    StudentOutcomeSerializer,
    TrackSerializer,
    TrackProfileSerializer,
)


class TrackHasDependencies(APIException):
    status_code = status.HTTP_409_CONFLICT
    default_detail = 'لا يمكن حذف المسار لارتباطه ببيانات أخرى.'
    default_code = 'track_has_dependencies'


def scope_courses_to_user_roles(queryset, user):
    role_codes = set(user.roles.values_list('code', flat=True))
    if role_codes.intersection({'admin', 'description_manager'}):
        return queryset

    scopes = []
    if 'doctor' in role_codes:
        scopes.append(Q(
            teacher_assignments__doctor=user,
            teacher_assignments__assignment_type__in=(
                AssignmentType.RESPONSIBLE,
                AssignmentType.VIEWER,
            ),
        ))
    if 'reviewer' in role_codes:
        scopes.append(Q(track__reviewer=user))

    if not scopes:
        return queryset.none()
    scope = scopes[0]
    for role_scope in scopes[1:]:
        scope |= role_scope
    return queryset.filter(scope).distinct()


def scope_tracks_to_user_roles(queryset, user):
    role_codes = set(user.roles.values_list('code', flat=True))
    if role_codes.intersection({'admin', 'description_manager'}):
        return queryset
    if 'reviewer' not in role_codes:
        return queryset.none()
    return queryset.filter(reviewer=user)


def student_outcome_college_ids_for_user(user):
    role_codes = set(user.roles.values_list('code', flat=True))
    if role_codes.intersection({'admin', 'description_manager'}):
        return None

    college_ids = set()
    if 'doctor' in role_codes:
        college_ids.update(
            CourseTeacher.objects.filter(
                doctor=user,
                assignment_type__in=(
                    AssignmentType.RESPONSIBLE,
                    AssignmentType.VIEWER,
                ),
                course__deleted_at__isnull=True,
                course__college__deleted_at__isnull=True,
            ).values_list('course__college_id', flat=True)
        )
    if 'reviewer' in role_codes:
        college_ids.update(
            Track.objects.filter(
                reviewer=user,
                college__deleted_at__isnull=True,
            ).values_list('college_id', flat=True)
        )
    return college_ids


class CollegeListCreateView(ListCreateAPIView):
    serializer_class = CollegeSerializer
    permission_classes = (
        IsAuthenticated,
        IsAdminOrReadOnlyScoped,
    )
    read_roles = ('admin', 'doctor', 'reviewer', 'description_manager')

    def get_queryset(self):
        queryset = College.objects.filter(deleted_at__isnull=True).order_by('name')
        user = self.request.user
        if not user.roles.filter(
            code__in=('admin', 'description_manager')
        ).exists():
            profile = getattr(user, 'academic_profile', None)
            user_college_id = profile.college_id if profile else None
            queryset = queryset.filter(pk=user_college_id)
        return queryset


class CourseListCreateView(ListCreateAPIView):
    serializer_class = CourseSerializer
    permission_classes = (
        IsAuthenticated,
        IsAdminOrReadOnlyScoped,
    )
    read_roles = ('admin', 'doctor', 'reviewer', 'description_manager')

    def get_queryset(self):
        queryset = Course.objects.filter(deleted_at__isnull=True).select_related(
            'college', 'prerequisite', 'level', 'track'
        )
        queryset = scope_courses_to_user_roles(queryset, self.request.user)

        college_id = self.request.query_params.get('college')
        if college_id is not None:
            try:
                college_id = uuid.UUID(college_id)
            except ValueError as exc:
                raise ValidationError(
                    {'college': 'أدخل معرّف كلية صحيحاً.'}
                ) from exc
            queryset = queryset.filter(college_id=college_id)

        course_filter = self.request.query_params.get('course')
        if course_filter:
            try:
                course_id = uuid.UUID(course_filter)
            except ValueError:
                queryset = queryset.filter(
                    Q(code__iexact=course_filter)
                    | Q(name__icontains=course_filter)
                )
            else:
                queryset = queryset.filter(pk=course_id)

        doctor_id = self.request.query_params.get('doctor')
        if doctor_id is not None:
            try:
                doctor_id = uuid.UUID(doctor_id)
            except ValueError as exc:
                raise ValidationError(
                    {'doctor': 'أدخل معرّف دكتور صحيحاً.'}
                ) from exc
            queryset = queryset.filter(
                teacher_assignments__doctor_id=doctor_id
            ).distinct()

        spec_state = self.request.query_params.get('spec_state')
        if spec_state is not None:
            if spec_state not in SpecState.values:
                raise ValidationError(
                    {'spec_state': 'أدخل حالة توصيف صحيحة.'}
                )
            queryset = queryset.filter(spec_state=spec_state)
        return queryset.order_by('sort_order', 'code')


class CourseLevelListView(generics.ListAPIView):
    serializer_class = CourseLevelSerializer
    permission_classes = (IsAuthenticated, HasAnyRole)
    required_roles = ('admin',)

    def get_queryset(self):
        return CourseLevel.objects.all().order_by('sort_order', 'name')


class CourseDetailView(
    mixins.RetrieveModelMixin,
    mixins.UpdateModelMixin,
    mixins.DestroyModelMixin,
    generics.GenericAPIView,
):
    serializer_class = CourseSerializer
    permission_classes = (
        IsAuthenticated,
        IsAdminOrReadOnlyScoped,
    )
    read_roles = ('admin', 'doctor', 'reviewer', 'description_manager')
    lookup_url_kwarg = 'course_id'

    def get_queryset(self):
        queryset = Course.objects.filter(deleted_at__isnull=True).select_related(
            'college', 'department', 'prerequisite', 'level', 'track'
        )
        if self.request.user.roles.filter(code='admin').exists():
            submissions = SpecSubmission.objects.all()
            assignments = CourseTeacher.objects.select_related(
                'doctor'
            ).prefetch_related('doctor__roles').order_by(
                'assignment_type', 'doctor__full_name'
            )
            queryset = queryset.prefetch_related(
                Prefetch(
                    'current_submission',
                    queryset=submission_read_queryset(submissions),
                ),
                Prefetch(
                    'accepted_submission',
                    queryset=submission_read_queryset(submissions),
                ),
                Prefetch(
                    'spec_submissions',
                    queryset=submission_read_queryset(
                        SpecSubmission.objects.order_by(
                            'cycle_no', 'attempt_no'
                        )
                    ),
                    to_attr='profile_submissions',
                ),
                Prefetch(
                    'teacher_assignments',
                    queryset=assignments,
                    to_attr='profile_assignments',
                )
            )
        return scope_courses_to_user_roles(queryset, self.request.user)

    def get_serializer_class(self):
        if (
            self.request.method == 'GET'
            and self.request.user.roles.filter(code='admin').exists()
        ):
            return AdminCourseProfileSerializer
        return CourseSerializer

    def get(self, request, *args, **kwargs):
        return self.retrieve(request, *args, **kwargs)

    def patch(self, request, *args, **kwargs):
        return self.partial_update(request, *args, **kwargs)

    def delete(self, request, *args, **kwargs):
        return self.destroy(request, *args, **kwargs)

    def perform_destroy(self, instance):
        instance.deleted_at = timezone.now()
        instance.save(update_fields=('deleted_at',))


class TrackListCreateView(ListCreateAPIView):
    serializer_class = TrackSerializer
    permission_classes = (
        IsAuthenticated,
        IsAdminOrReadOnlyScoped,
    )
    read_roles = ('admin', 'reviewer', 'description_manager')

    def get_queryset(self):
        queryset = Track.objects.select_related(
            'college', 'department', 'reviewer'
        ).order_by('college__name', 'name')
        queryset = scope_tracks_to_user_roles(queryset, self.request.user)

        college_id = self.request.query_params.get('college')
        if college_id is not None:
            try:
                college_id = uuid.UUID(college_id)
            except ValueError as exc:
                raise ValidationError(
                    {'college': 'أدخل معرّف كلية صحيحاً.'}
                ) from exc
            queryset = queryset.filter(college_id=college_id)
        return queryset

    def perform_create(self, serializer):
        reviewer = serializer.validated_data.get('reviewer')
        if reviewer is None:
            serializer.save()
            return

        with transaction.atomic():
            locked_reviewer = get_object_or_404(
                get_user_model().objects.select_for_update(),
                pk=reviewer.pk,
                is_active=True,
                deleted_at__isnull=True,
            )
            track = serializer.save(reviewer=None)
            validate_reviewer_assignment(track, locked_reviewer)
            track.reviewer = locked_reviewer
            track.save(update_fields=('reviewer',))


class TrackDetailView(
    mixins.RetrieveModelMixin,
    mixins.UpdateModelMixin,
    mixins.DestroyModelMixin,
    generics.GenericAPIView,
):
    serializer_class = TrackSerializer
    permission_classes = (
        IsAuthenticated,
        IsAdminOrReadOnlyScoped,
    )
    read_roles = ('admin', 'reviewer', 'description_manager')
    lookup_url_kwarg = 'track_id'

    def get_queryset(self):
        queryset = Track.objects.select_related(
            'college', 'department', 'reviewer'
        )
        if self.request.user.roles.filter(code='admin').exists():
            responsible_assignments = CourseTeacher.objects.filter(
                assignment_type=AssignmentType.RESPONSIBLE
            ).select_related('doctor').prefetch_related('doctor__roles')
            courses = Course.objects.filter(
                deleted_at__isnull=True
            ).select_related('level').prefetch_related(
                Prefetch(
                    'teacher_assignments',
                    queryset=responsible_assignments,
                    to_attr='profile_responsible_assignments',
                )
            ).order_by('sort_order', 'code')
            queryset = queryset.prefetch_related(
                'reviewer__roles',
                Prefetch(
                    'courses',
                    queryset=courses,
                    to_attr='profile_courses',
                ),
            )
        return scope_tracks_to_user_roles(queryset, self.request.user)

    def get_serializer_class(self):
        if (
            self.request.method == 'GET'
            and self.request.user.roles.filter(code='admin').exists()
        ):
            return TrackProfileSerializer
        return TrackSerializer

    def get(self, request, *args, **kwargs):
        return self.retrieve(request, *args, **kwargs)

    def patch(self, request, *args, **kwargs):
        return self.partial_update(request, *args, **kwargs)

    def perform_update(self, serializer):
        reviewer = serializer.validated_data.get(
            'reviewer', serializer.instance.reviewer
        )
        assignment_fields_changed = (
            'reviewer' in serializer.validated_data
            or 'college' in serializer.validated_data
        )
        if reviewer is None or not assignment_fields_changed:
            serializer.save()
            return

        with transaction.atomic():
            track = get_object_or_404(
                Track.objects.select_for_update().select_related('college'),
                pk=serializer.instance.pk,
            )
            locked_reviewer = get_object_or_404(
                get_user_model().objects.select_for_update(),
                pk=reviewer.pk,
                is_active=True,
                deleted_at__isnull=True,
            )
            track.college = serializer.validated_data.get(
                'college', track.college
            )
            validate_reviewer_assignment(
                track,
                locked_reviewer,
                allow_existing_track=True,
            )
            serializer.instance = track
            serializer.save()

    def delete(self, request, *args, **kwargs):
        return self.destroy(request, *args, **kwargs)

    def perform_destroy(self, instance):
        if (
            instance.courses.exists()
            or instance.department_id is not None
            or instance.reviewer_id is not None
        ):
            raise TrackHasDependencies()
        try:
            instance.delete()
        except ProtectedError as exc:
            raise TrackHasDependencies() from exc


class CollegeStudentOutcomeListCreateView(ListCreateAPIView):
    serializer_class = StudentOutcomeSerializer
    permission_classes = (
        IsAuthenticated,
        IsAdminOrReadOnlyScoped,
    )
    read_roles = ('admin', 'doctor', 'reviewer', 'description_manager')
    require_college = False

    def get_college(self):
        college_id = self.kwargs.get('college_id')
        try:
            college_uuid = uuid.UUID(str(college_id))
        except (ValueError, TypeError) as exc:
            raise ValidationError({'college': 'أدخل معرّف كلية صحيحاً.'}) from exc
        return get_object_or_404(
            College.objects.filter(deleted_at__isnull=True),
            pk=college_uuid,
        )

    def check_college_scope(self, college):
        allowed_college_ids = student_outcome_college_ids_for_user(
            self.request.user
        )
        if (
            allowed_college_ids is not None
            and college.pk not in allowed_college_ids
        ):
            raise PermissionDenied(
                'لا يمكنك استعراض مخرجات برنامج لهذه الكلية.'
            )

    def get_queryset(self):
        college = self.get_college()
        self.check_college_scope(college)
        return StudentOutcome.objects.filter(
            college=college,
            deleted_at__isnull=True,
        ).order_by('sort_order', 'code')

    def get_serializer_context(self):
        context = super().get_serializer_context()
        college_id = self.kwargs.get('college_id')
        if college_id:
            try:
                context['college'] = College.objects.filter(
                    pk=college_id, deleted_at__isnull=True
                ).first()
            except (ValueError, TypeError):
                pass
        return context

    def perform_create(self, serializer):
        college = self.get_college()
        serializer.save(college=college)


class StudentOutcomeDetailView(
    mixins.RetrieveModelMixin,
    mixins.UpdateModelMixin,
    mixins.DestroyModelMixin,
    generics.GenericAPIView,
):
    serializer_class = StudentOutcomeSerializer
    permission_classes = (
        IsAuthenticated,
        IsAdminOrReadOnlyScoped,
    )
    read_roles = ('admin', 'doctor', 'reviewer', 'description_manager')
    require_college = False
    lookup_url_kwarg = 'outcome_id'

    def get_queryset(self):
        queryset = StudentOutcome.objects.filter(
            deleted_at__isnull=True
        ).select_related('college')
        allowed_college_ids = student_outcome_college_ids_for_user(
            self.request.user
        )
        if allowed_college_ids is not None:
            queryset = queryset.filter(college_id__in=allowed_college_ids)
        return queryset

    def get(self, request, *args, **kwargs):
        return self.retrieve(request, *args, **kwargs)

    def patch(self, request, *args, **kwargs):
        return self.partial_update(request, *args, **kwargs)

    def delete(self, request, *args, **kwargs):
        return self.destroy(request, *args, **kwargs)

    def perform_destroy(self, instance):
        if instance.spec_so_links.exists():
            raise ValidationError({
                'detail': 'لا يمكن حذف مخرج البرنامج لارتباطه بتوصيف مقرر.'
            })
        instance.deleted_at = timezone.now()
        instance.save(update_fields=('deleted_at',))


def parse_assignment_filter(value, field_name):
    try:
        return uuid.UUID(value)
    except ValueError as exc:
        raise ValidationError(
            {field_name: f'أدخل معرّف {field_name} صحيحاً.'}
        ) from exc


def reviewer_assignments():
    return Track.objects.filter(reviewer__isnull=False).select_related(
        'college', 'reviewer'
    )


def validate_reviewer_assignment(
    track,
    reviewer,
    allow_existing_track=False,
    exclude_track_id=None,
):
    if not reviewer.is_active or reviewer.deleted_at is not None:
        raise ValidationError(
            {'reviewer': 'يجب اختيار حساب مراجع نشط وغير محذوف.'}
        )
    if not reviewer.roles.filter(code='reviewer').exists():
        raise ValidationError(
            {'reviewer': 'يجب أن يحمل المستخدم دور المراجع الأكاديمي.'}
        )
    if track.college.deleted_at is not None:
        raise ValidationError(
            {'track': 'لا يمكن إسناد مراجع لمسار تابع لكلية محذوفة.'}
        )
    reviewer_college_id = AcademicProfile.objects.filter(
        user=reviewer
    ).values_list('college_id', flat=True).first()
    if reviewer_college_id != track.college_id:
        raise ValidationError(
            {'reviewer': 'يجب أن تتبع كلية المراجع كلية المسار نفسها.'}
        )
    if track.reviewer_id is not None and not allow_existing_track:
        raise ValidationError(
            {'track': 'المسار لديه مراجع مكلف بالفعل.'}
        )
    other_tracks = Track.objects.filter(reviewer_id=reviewer.pk).exclude(
        pk=track.pk
    )
    if exclude_track_id is not None:
        other_tracks = other_tracks.exclude(pk=exclude_track_id)
    if other_tracks.exists():
        raise ValidationError(
            {'reviewer': 'المراجع مكلف بمسار آخر بالفعل.'}
        )


def raise_reviewer_assignment_conflict(track_id, reviewer_id, error):
    if Track.objects.filter(reviewer_id=reviewer_id).exists():
        raise ValidationError(
            {'reviewer': 'المراجع مكلف بمسار آخر بالفعل.'}
        )
    if Track.objects.filter(pk=track_id, reviewer__isnull=False).exists():
        raise ValidationError(
            {'track': 'المسار لديه مراجع مكلف بالفعل.'}
        )
    raise error


class ReviewerAssignmentListCreateView(
    mixins.ListModelMixin,
    generics.GenericAPIView,
):
    serializer_class = ReviewerAssignmentReadSerializer
    permission_classes = (IsAuthenticated, HasAnyRole)
    required_roles = ('admin',)

    def get_queryset(self):
        queryset = reviewer_assignments().order_by(
            'college__name', 'name'
        )
        reviewer_id = self.request.query_params.get('reviewer')
        college_id = self.request.query_params.get('college')
        if reviewer_id is not None:
            queryset = queryset.filter(
                reviewer_id=parse_assignment_filter(reviewer_id, 'reviewer')
            )
        if college_id is not None:
            queryset = queryset.filter(
                college_id=parse_assignment_filter(college_id, 'college')
            )
        return queryset

    def get_serializer_class(self):
        if self.request.method == 'POST':
            return ReviewerAssignmentWriteSerializer
        return ReviewerAssignmentReadSerializer

    def get(self, request, *args, **kwargs):
        return self.list(request, *args, **kwargs)

    def post(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        track_id = serializer.validated_data['track'].pk
        reviewer_id = serializer.validated_data['reviewer'].pk
        User = get_user_model()
        try:
            with transaction.atomic():
                track = get_object_or_404(
                    Track.objects.select_for_update().select_related('college'),
                    pk=track_id,
                    college__deleted_at__isnull=True,
                )
                reviewer = get_object_or_404(
                    User.objects.select_for_update(),
                    pk=reviewer_id,
                    is_active=True,
                    deleted_at__isnull=True,
                )
                validate_reviewer_assignment(track, reviewer)
                track.reviewer = reviewer
                track.save(update_fields=('reviewer',))
        except IntegrityError as exc:
            raise_reviewer_assignment_conflict(track_id, reviewer_id, exc)
        return Response(
            ReviewerAssignmentReadSerializer(
                track, context=self.get_serializer_context()
            ).data,
            status=status.HTTP_201_CREATED,
        )


class ReviewerAssignmentDetailView(generics.GenericAPIView):
    serializer_class = ReviewerAssignmentWriteSerializer
    permission_classes = (IsAuthenticated, HasAnyRole)
    required_roles = ('admin',)
    lookup_url_kwarg = 'track_id'

    def get_queryset(self):
        return reviewer_assignments()

    def patch(self, request, *args, **kwargs):
        track = self.get_object()
        serializer = self.get_serializer(
            track, data=request.data, partial=True
        )
        serializer.is_valid(raise_exception=True)
        target_track_id = serializer.validated_data['track'].pk
        reviewer_id = serializer.validated_data['reviewer'].pk
        User = get_user_model()
        try:
            with transaction.atomic():
                track_ids = {track.pk, target_track_id}
                locked_tracks = {
                    item.pk: item
                    for item in Track.objects.select_for_update()
                    .select_related('college')
                    .filter(pk__in=track_ids)
                    .order_by('pk')
                }
                locked_track = locked_tracks.get(track.pk)
                if locked_track is None or locked_track.reviewer_id is None:
                    raise ValidationError(
                        {'track': 'المسار ليس لديه مراجع مكلف.'}
                    )
                target_track = locked_tracks.get(target_track_id)
                if target_track is None:
                    raise ValidationError({'track': 'المسار غير موجود.'})
                if target_track_id != track.pk and reviewer_id != locked_track.reviewer_id:
                    raise ValidationError({
                        'reviewer': 'لا يمكن تغيير المراجع ونقل المسار في العملية نفسها.'
                    })
                reviewer = get_object_or_404(
                    User.objects.select_for_update(),
                    pk=reviewer_id,
                    is_active=True,
                    deleted_at__isnull=True,
                )
                if target_track_id == track.pk:
                    validate_reviewer_assignment(
                        locked_track, reviewer, allow_existing_track=True
                    )
                    locked_track.reviewer = reviewer
                    locked_track.save(update_fields=('reviewer',))
                else:
                    validate_reviewer_assignment(
                        target_track,
                        reviewer,
                        exclude_track_id=locked_track.pk,
                    )
                    locked_track.reviewer = None
                    locked_track.save(update_fields=('reviewer',))
                    target_track.reviewer = reviewer
                    target_track.save(update_fields=('reviewer',))
        except IntegrityError as exc:
            raise_reviewer_assignment_conflict(
                target_track_id, reviewer_id, exc
            )
        return Response(
            ReviewerAssignmentReadSerializer(
                target_track, context=self.get_serializer_context()
            ).data,
            status=status.HTTP_200_OK,
        )

    def delete(self, request, *args, **kwargs):
        track = self.get_object()
        with transaction.atomic():
            locked_track = get_object_or_404(
                Track.objects.select_for_update(),
                pk=track.pk,
                reviewer__isnull=False,
            )
            locked_track.reviewer = None
            locked_track.save(update_fields=('reviewer',))
        return Response(status=status.HTTP_204_NO_CONTENT)
