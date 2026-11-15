from django.urls import path

from .views import (
    AccountTokenRefreshView,
    AdminResetPasswordView,
    ChangePasswordView,
    LoginView,
)

app_name = 'accounts'

urlpatterns = [
    path('login/', LoginView.as_view(), name='login'),
    path('token/refresh/', AccountTokenRefreshView.as_view(), name='token-refresh'),
    path('change-password/', ChangePasswordView.as_view(), name='change-password'),
    path(
        'users/<uuid:user_id>/reset-password/',
        AdminResetPasswordView.as_view(),
        name='reset-password',
    ),
]
