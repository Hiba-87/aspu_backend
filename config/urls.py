"""
URL configuration for config project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/6.1/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.contrib import admin
from django.urls import include, path

from accounts.views import (
    DoctorDetailView,
    DoctorListView,
    ReviewerDetailView,
    ReviewerListView,
    UserDetailView,
    UserListCreateView,
)

urlpatterns = [
    path('admin/', admin.site.urls),
    path('api/', include('academics.urls')),
    path('api/', include('assignments.urls')),
    path('api/', include('descriptions.urls')),
    path(
        'api/doctors/<uuid:doctor_id>/',
        DoctorDetailView.as_view(),
        name='doctor-detail',
    ),
    path('api/doctors/', DoctorListView.as_view(), name='doctor-list'),
    path(
        'api/reviewers/<uuid:reviewer_id>/',
        ReviewerDetailView.as_view(),
        name='reviewer-detail',
    ),
    path('api/reviewers/', ReviewerListView.as_view(), name='reviewer-list'),
    path('api/users/', UserListCreateView.as_view(), name='user-create'),
    path(
        'api/users/<uuid:user_id>/',
        UserDetailView.as_view(),
        name='user-college-update',
    ),
    path('api/auth/', include('accounts.urls')),
]
