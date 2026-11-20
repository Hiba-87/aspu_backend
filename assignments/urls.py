from django.urls import path

from .views import CourseAssignmentDetailView, CourseAssignmentListCreateView

app_name = 'assignments'

urlpatterns = [
    path(
        'course-assignments/',
        CourseAssignmentListCreateView.as_view(),
        name='course-assignment-list-create',
    ),
    path(
        'course-assignments/<uuid:assignment_id>/',
        CourseAssignmentDetailView.as_view(),
        name='course-assignment-detail',
    ),
]
