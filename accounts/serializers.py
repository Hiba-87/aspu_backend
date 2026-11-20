from django.contrib.auth import get_user_model
from django.db import transaction
from rest_framework import serializers
from rest_framework.exceptions import AuthenticationFailed
from rest_framework_simplejwt.serializers import (
    TokenObtainPairSerializer,
    TokenRefreshSerializer,
)
from rest_framework_simplejwt.settings import api_settings
from rest_framework_simplejwt.utils import get_md5_hash_password
from rest_framework_simplejwt.tokens import RefreshToken

from academics.models import College

from .models import AcademicProfile, Role

User = get_user_model()
CREATABLE_ROLE_CODES = {'doctor', 'reviewer', 'description_manager'}


class UserSummarySerializer(serializers.ModelSerializer):
    roles = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = ('id', 'username', 'full_name', 'roles', 'must_change_password')

    def get_roles(self, user):
        return list(user.roles.order_by('code').values('code', 'name'))


class DoctorListSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ('id', 'full_name', 'username')


class LoginSerializer(TokenObtainPairSerializer):
    def validate(self, attrs):
        data = super().validate(attrs)
        if self.user.deleted_at is not None:
            raise AuthenticationFailed(
                self.error_messages['no_active_account'],
                code='no_active_account',
            )
        data['user'] = UserSummarySerializer(self.user).data
        return data


class AccountTokenRefreshSerializer(TokenRefreshSerializer):
    default_error_messages = {
        **TokenRefreshSerializer.default_error_messages,
        'no_active_account': 'لا يوجد حساب نشط لهذا الرمز.',
        'password_changed': 'تم تغيير كلمة المرور؛ سجّل الدخول مجدداً.',
    }

    def validate(self, attrs):
        refresh = RefreshToken(attrs['refresh'])
        user_id = refresh.payload.get(api_settings.USER_ID_CLAIM)
        try:
            user = User._default_manager.get(
                **{api_settings.USER_ID_FIELD: user_id}
            )
        except User.DoesNotExist as exc:
            raise AuthenticationFailed(
                self.error_messages['no_active_account'],
                code='no_active_account',
            ) from exc

        if not api_settings.USER_AUTHENTICATION_RULE(user) or user.deleted_at:
            raise AuthenticationFailed(
                self.error_messages['no_active_account'],
                code='no_active_account',
            )

        if api_settings.CHECK_REVOKE_TOKEN:
            token_password_hash = refresh.payload.get(
                api_settings.REVOKE_TOKEN_CLAIM
            )
            if token_password_hash != get_md5_hash_password(user.password):
                raise AuthenticationFailed(
                    self.error_messages['password_changed'],
                    code='password_changed',
                )

        return super().validate(attrs)


class ChangePasswordSerializer(serializers.Serializer):
    current_password = serializers.CharField(
        required=False, write_only=True, trim_whitespace=False
    )
    new_password = serializers.CharField(
        write_only=True, trim_whitespace=False, allow_blank=False
    )

    def validate(self, attrs):
        user = self.context['request'].user
        if not user.must_change_password:
            current_password = attrs.get('current_password')
            if not current_password:
                raise serializers.ValidationError({
                    'current_password': 'أدخل كلمة المرور الحالية.'
                })
            if not user.check_password(current_password):
                raise serializers.ValidationError({
                    'current_password': 'كلمة المرور الحالية غير صحيحة.'
                })
        return attrs


class AdminResetPasswordSerializer(serializers.Serializer):
    new_password = serializers.CharField(
        write_only=True, trim_whitespace=False, allow_blank=False
    )


class UserCreateSerializer(serializers.Serializer):
    username = serializers.CharField(
        max_length=150,
        validators=User._meta.get_field('username').validators,
    )
    password = serializers.CharField(write_only=True, trim_whitespace=False)
    full_name = serializers.CharField(max_length=150)
    roles = serializers.ListField(
        child=serializers.CharField(), allow_empty=False
    )
    college = serializers.PrimaryKeyRelatedField(
        queryset=College.objects.filter(deleted_at__isnull=True),
        required=False,
        allow_null=True,
    )
    thesis_title = serializers.CharField(
        required=False, allow_blank=True, default=''
    )
    general_specialization = serializers.CharField(
        required=False, allow_blank=True, default=''
    )
    specific_specialization = serializers.CharField(
        required=False, allow_blank=True, default=''
    )

    def validate_username(self, value):
        if User._default_manager.filter(username=value).exists():
            raise serializers.ValidationError('اسم المستخدم مستخدم مسبقاً.')
        return value

    def validate_roles(self, value):
        if len(value) != len(set(value)):
            raise serializers.ValidationError('لا يمكن تكرار الدور.')
        if 'admin' in value:
            raise serializers.ValidationError(
                'لا يمكن إنشاء حساب جديد بدور مدير النظام.'
            )

        invalid_codes = set(value) - CREATABLE_ROLE_CODES
        if invalid_codes:
            raise serializers.ValidationError(
                f'الأدوار غير صحيحة: {", ".join(sorted(invalid_codes))}.'
            )

        roles = list(Role.objects.filter(code__in=value))
        existing_codes = {role.code for role in roles}
        invalid_codes = set(value) - existing_codes
        if invalid_codes:
            raise serializers.ValidationError(
                f'الأدوار غير صحيحة: {", ".join(sorted(invalid_codes))}.'
            )
        return roles

    def validate(self, attrs):
        role_codes = {role.code for role in attrs['roles']}
        if role_codes.intersection({'doctor', 'reviewer'}) and not attrs.get('college'):
            raise serializers.ValidationError({
                'college': 'الكلية مطلوبة للدكتور والمراجع الأكاديمي.'
            })

        if 'doctor' in role_codes:
            required_academic_fields = (
                'thesis_title',
                'general_specialization',
                'specific_specialization',
            )
            missing_fields = [
                field for field in required_academic_fields
                if not attrs.get(field, '').strip()
            ]
            if missing_fields:
                raise serializers.ValidationError({
                    field: 'هذا الحقل مطلوب للدكتور.'
                    for field in missing_fields
                })
        return attrs

    @transaction.atomic
    def create(self, validated_data):
        roles = validated_data.pop('roles')
        profile_data = {
            'college': validated_data.pop('college', None),
            'thesis_title': validated_data.pop('thesis_title', ''),
            'general_specialization': validated_data.pop(
                'general_specialization', ''
            ),
            'specific_specialization': validated_data.pop(
                'specific_specialization', ''
            ),
        }
        password = validated_data.pop('password')

        user = User._default_manager.create_user(
            password=password,
            must_change_password=True,
            **validated_data,
        )
        user.roles.set(roles)
        AcademicProfile.objects.create(user=user, **profile_data)
        return user

    def to_representation(self, instance):
        profile = instance.academic_profile
        return {
            **UserSummarySerializer(instance).data,
            'college': profile.college_id,
            'thesis_title': profile.thesis_title,
            'general_specialization': profile.general_specialization,
            'specific_specialization': profile.specific_specialization,
        }
