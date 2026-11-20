from django.urls import path

from .views import (
    CollegeListCreateView,
    CourseDetailView,
    CourseLevelListView,
    CourseListCreateView,
    TrackDetailView,
    TrackListCreateView,
)

app_name = 'academics'

urlpatterns = [
    path('colleges/', CollegeListCreateView.as_view(), name='college-list-create'),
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
]
