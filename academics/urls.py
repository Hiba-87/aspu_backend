from django.urls import path

from .views import (
    CollegeListCreateView,
    CollegeStudentOutcomeListCreateView,
    CourseDetailView,
    CourseLevelListView,
    CourseListCreateView,
    ReviewerAssignmentDetailView,
    ReviewerAssignmentListCreateView,
    StudentOutcomeDetailView,
    TrackDetailView,
    TrackListCreateView,
)

app_name = 'academics'

urlpatterns = [
    path('colleges/', CollegeListCreateView.as_view(), name='college-list-create'),
    path(
        'colleges/<uuid:college_id>/student-outcomes/',
        CollegeStudentOutcomeListCreateView.as_view(),
        name='college-student-outcome-list-create',
    ),
    path(
        'student-outcomes/<uuid:outcome_id>/',
        StudentOutcomeDetailView.as_view(),
        name='student-outcome-detail',
    ),
    path('courses/', CourseListCreateView.as_view(), name='course-list-create'),
    path(
        'course-levels/',
        CourseLevelListView.as_view(),
        name='course-level-list',
    ),
    path(
        'courses/<uuid:course_id>/',
        CourseDetailView.as_view(),
        name='course-detail',
    ),
    path('tracks/', TrackListCreateView.as_view(), name='track-list-create'),
    path(
        'tracks/<uuid:track_id>/',
        TrackDetailView.as_view(),
        name='track-detail',
    ),
    path(
        'reviewer-assignments/',
        ReviewerAssignmentListCreateView.as_view(),
        name='reviewer-assignment-list-create',
    ),
    path(
        'reviewer-assignments/<uuid:track_id>/',
        ReviewerAssignmentDetailView.as_view(),
        name='reviewer-assignment-detail',
    ),
]
