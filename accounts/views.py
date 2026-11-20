from django.contrib.auth import get_user_model
from django.shortcuts import get_object_or_404
from rest_framework import generics, status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView

from .permissions import HasAnyRole, PasswordChangeNotRequired
from .serializers import (
    AccountTokenRefreshSerializer,
    AdminResetPasswordSerializer,
    ChangePasswordSerializer,
    DoctorListSerializer,
    LoginSerializer,
    UserCreateSerializer,
)


class LoginView(TokenObtainPairView):
    permission_classes = (AllowAny,)
    serializer_class = LoginSerializer


class AccountTokenRefreshView(TokenRefreshView):
    permission_classes = (AllowAny,)
    serializer_class = AccountTokenRefreshSerializer


class ChangePasswordView(generics.GenericAPIView):
    permission_classes = (IsAuthenticated,)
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
        user.set_password(serializer.validated_data['new_password'])
        user.must_change_password = True
        user.save(update_fields=('password', 'must_change_password'))

        return Response(
            {'detail': 'تم تعيين كلمة المرور. يجب على المستخدم تغييرها عند الدخول.'},
            status=status.HTTP_200_OK,
        )


class UserCreateView(generics.CreateAPIView):
    permission_classes = (
        IsAuthenticated,
        PasswordChangeNotRequired,
        HasAnyRole,
    )
    required_roles = ('admin',)
    serializer_class = UserCreateSerializer


class DoctorListView(generics.ListAPIView):
    permission_classes = (IsAuthenticated, HasAnyRole)
    required_roles = ('admin',)
    serializer_class = DoctorListSerializer

    def get_queryset(self):
        return (
            get_user_model()
            .objects.filter(
                is_active=True,
                deleted_at__isnull=True,
                roles__code='doctor',
            )
            .distinct()
            .order_by('full_name', 'username')
        )
