import uuid

from django.db.models.deletion import ProtectedError
from django.utils import timezone
from rest_framework import generics, mixins, status
from rest_framework.exceptions import APIException, ValidationError
from rest_framework.generics import ListCreateAPIView
from rest_framework.permissions import IsAuthenticated

from accounts.permissions import HasAnyRole, PasswordChangeNotRequired

from .models import College, Course, CourseLevel, Track
from .serializers import (
    CollegeSerializer,
    CourseLevelSerializer,
    CourseSerializer,
    TrackSerializer,
)


class TrackHasDependencies(APIException):
    status_code = status.HTTP_409_CONFLICT
    default_detail = 'لا يمكن حذف المسار لارتباطه ببيانات أخرى.'
    default_code = 'track_has_dependencies'


class CollegeListCreateView(ListCreateAPIView):
    serializer_class = CollegeSerializer
    permission_classes = (
        IsAuthenticated,
        PasswordChangeNotRequired,
        HasAnyRole,
    )
    required_roles = ('admin',)

    def get_queryset(self):
        return College.objects.filter(deleted_at__isnull=True).order_by('name')


class CourseListCreateView(ListCreateAPIView):
    serializer_class = CourseSerializer
    permission_classes = (IsAuthenticated, HasAnyRole)
    required_roles = ('admin',)

    def get_queryset(self):
        queryset = Course.objects.filter(deleted_at__isnull=True).select_related(
            'college', 'prerequisite', 'level', 'track'
        )
        college_id = self.request.query_params.get('college')
        if college_id is not None:
            try:
                college_id = uuid.UUID(college_id)
            except ValueError as exc:
                raise ValidationError(
                    {'college': 'أدخل معرّف كلية صحيحاً.'}
                ) from exc
            queryset = queryset.filter(college_id=college_id)
        return queryset.order_by('sort_order', 'code')


class CourseLevelListView(generics.ListAPIView):
    serializer_class = CourseLevelSerializer
    permission_classes = (IsAuthenticated, HasAnyRole)
    required_roles = ('admin',)

    def get_queryset(self):
        return CourseLevel.objects.all().order_by('sort_order', 'name')


class CourseDetailView(
    mixins.UpdateModelMixin,
    mixins.DestroyModelMixin,
    generics.GenericAPIView,
):
    serializer_class = CourseSerializer
    permission_classes = (IsAuthenticated, HasAnyRole)
    required_roles = ('admin',)
    lookup_url_kwarg = 'course_id'

    def get_queryset(self):
        return Course.objects.filter(deleted_at__isnull=True).select_related(
            'college', 'prerequisite', 'level', 'track'
        )

    def patch(self, request, *args, **kwargs):
        return self.partial_update(request, *args, **kwargs)

    def delete(self, request, *args, **kwargs):
        return self.destroy(request, *args, **kwargs)

    def perform_destroy(self, instance):
        instance.deleted_at = timezone.now()
        instance.save(update_fields=('deleted_at',))


class TrackListCreateView(ListCreateAPIView):
    serializer_class = TrackSerializer
    permission_classes = (IsAuthenticated, HasAnyRole)
    required_roles = ('admin',)

    def get_queryset(self):
        queryset = Track.objects.select_related(
            'college', 'department', 'reviewer'
        ).order_by('college__name', 'name')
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


class TrackDetailView(
    mixins.UpdateModelMixin,
    mixins.DestroyModelMixin,
    generics.GenericAPIView,
):
    serializer_class = TrackSerializer
    permission_classes = (IsAuthenticated, HasAnyRole)
    required_roles = ('admin',)
    lookup_url_kwarg = 'track_id'

    def get_queryset(self):
        return Track.objects.select_related('college', 'department', 'reviewer')

    def patch(self, request, *args, **kwargs):
        return self.partial_update(request, *args, **kwargs)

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
