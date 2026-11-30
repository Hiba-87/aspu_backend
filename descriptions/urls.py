from django.urls import path

from .views import (
    AcceptSubmissionView,
    BloomLevelListView,
    BloomVerbListView,
    CourseSpecificationView,
    RejectSubmissionView,
    ReopenCourseSpecificationView,
)

app_name = 'descriptions'

urlpatterns = [
    path('bloom-levels/', BloomLevelListView.as_view(), name='bloom-level-list'),
    path('bloom-verbs/', BloomVerbListView.as_view(), name='bloom-verb-list'),
    path(
        'courses/<uuid:course_id>/specification/',
        CourseSpecificationView.as_view(),
        name='course-specification',
    ),
    path(
        'courses/<uuid:course_id>/specification/reopen/',
        ReopenCourseSpecificationView.as_view(),
        name='course-specification-reopen',
    ),
    path(
        'submissions/<uuid:submission_id>/accept/',
        AcceptSubmissionView.as_view(),
        name='submission-accept',
    ),
    path(
        'submissions/<uuid:submission_id>/reject/',
        RejectSubmissionView.as_view(),
        name='submission-reject',
    ),
]
