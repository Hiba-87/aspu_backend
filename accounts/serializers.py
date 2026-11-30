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

from academics.models import College, Track
from academics.serializers import TrackProfileSerializer
from assignments.serializers import CourseTeacherReadSerializer

from .models import AcademicProfile, Role

User = get_user_model()
CREATABLE_ROLE_CODES = {'doctor', 'reviewer', 'description_manager'}


def serialized_roles(user):
    roles = sorted(user.roles.all(), key=lambda role: role.code)
    return [{'code': role.code, 'name': role.name} for role in roles]


class UserSummarySerializer(serializers.ModelSerializer):
    roles = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = ('id', 'username', 'full_name', 'roles', 'must_change_password')

    def get_roles(self, user):
        return serialized_roles(user)


class DoctorListSerializer(serializers.ModelSerializer):
    roles = serializers.SerializerMethodField()
    college = serializers.SerializerMethodField()
    thesis_title = serializers.SerializerMethodField()
    general_specialization = serializers.SerializerMethodField()
    specific_specialization = serializers.SerializerMethodField()
    course_assignments = CourseTeacherReadSerializer(many=True, read_only=True)
    is_active = serializers.BooleanField(read_only=True)

    class Meta:
        model = User
        fields = (
            'id',
            'full_name',
            'username',
            'roles',
            'college',
            'thesis_title',
            'general_specialization',
            'specific_specialization',
            'course_assignments',
            'is_active',
        )

    def get_fields(self):
        fields = super().get_fields()
        request = self.context.get('request')
        is_admin = (
            request is not None
            and request.user.roles.filter(code='admin').exists()
        )
        is_description_manager = (
            request is not None
            and request.user.roles.filter(code='description_manager').exists()
        )
        if not is_admin:
            fields.pop('roles', None)
        if (
            not is_admin
            and not is_description_manager
        ):
            fields.pop('is_active', None)
        return fields

    def get_roles(self, user):
        return serialized_roles(user)

    @staticmethod
    def _get_profile(user):
        try:
            return user.academic_profile
        except AcademicProfile.DoesNotExist:
            return None

    def get_college(self, user):
        profile = self._get_profile(user)
        if profile is None or profile.college is None:
            return None
        return ReviewerCollegeSerializer(profile.college).data

    def get_thesis_title(self, user):
        profile = self._get_profile(user)
        return profile.thesis_title if profile is not None else ''

    def get_general_specialization(self, user):
        profile = self._get_profile(user)
        return profile.general_specialization if profile is not None else ''

    def get_specific_specialization(self, user):
        profile = self._get_profile(user)
        return profile.specific_specialization if profile is not None else ''


class ReviewerCollegeSerializer(serializers.ModelSerializer):
    class Meta:
        model = College
        fields = ('id', 'name')


class CurrentUserSerializer(serializers.ModelSerializer):
    roles = serializers.SerializerMethodField()
    college = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = (
            'id',
            'username',
            'full_name',
            'roles',
            'college',
            'must_change_password',
        )

    def get_roles(self, user):
        return serialized_roles(user)

    def get_college(self, user):
        try:
            profile = user.academic_profile
        except AcademicProfile.DoesNotExist:
            return None
        if profile is None or profile.college is None:
            return None
        return ReviewerCollegeSerializer(profile.college).data


class ReviewerListSerializer(serializers.ModelSerializer):
    college = serializers.SerializerMethodField()
    roles = serializers.SerializerMethodField()
    is_active = serializers.BooleanField(read_only=True)

    class Meta:
        model = User
        fields = (
            'id',
            'full_name',
            'username',
            'roles',
            'college',
            'is_active',
        )

    def get_roles(self, user):
        return serialized_roles(user)

    def get_college(self, user):
        try:
            college = user.academic_profile.college
        except AcademicProfile.DoesNotExist:
            return None
        if college is None:
            return None
        return ReviewerCollegeSerializer(college).data


class ReviewerDetailSerializer(ReviewerListSerializer):
    thesis_title = serializers.SerializerMethodField()
    general_specialization = serializers.SerializerMethodField()
    specific_specialization = serializers.SerializerMethodField()
    track = serializers.SerializerMethodField()

    class Meta(ReviewerListSerializer.Meta):
        fields = ReviewerListSerializer.Meta.fields + (
            'thesis_title',
            'general_specialization',
            'specific_specialization',
            'track',
        )

    @staticmethod
    def _get_profile(user):
        try:
            return user.academic_profile
        except AcademicProfile.DoesNotExist:
            return None

    def get_thesis_title(self, user):
        profile = self._get_profile(user)
        return profile.thesis_title if profile is not None else ''

    def get_general_specialization(self, user):
        profile = self._get_profile(user)
        return profile.general_specialization if profile is not None else ''

    def get_specific_specialization(self, user):
        profile = self._get_profile(user)
        return profile.specific_specialization if profile is not None else ''

    def get_track(self, user):
        try:
            track = user.reviewed_track
        except Track.DoesNotExist:
            return None
        return TrackProfileSerializer(track, context=self.context).data


class UserManagementSerializer(serializers.ModelSerializer):
    roles = serializers.SerializerMethodField()
    college = serializers.SerializerMethodField()
    thesis_title = serializers.SerializerMethodField()
    general_specialization = serializers.SerializerMethodField()
    specific_specialization = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = (
            'id',
            'full_name',
            'username',
            'roles',
            'college',
            'is_active',
            'thesis_title',
            'general_specialization',
            'specific_specialization',
        )

    def get_roles(self, user):
        return serialized_roles(user)

    def get_college(self, user):
        profile = self._get_profile(user)
        if profile is None or profile.college is None:
            return None
        return ReviewerCollegeSerializer(profile.college).data

    def get_thesis_title(self, user):
        profile = self._get_profile(user)
        return profile.thesis_title if profile is not None else ''

    def get_general_specialization(self, user):
        profile = self._get_profile(user)
        return profile.general_specialization if profile is not None else ''

    def get_specific_specialization(self, user):
        profile = self._get_profile(user)
        return profile.specific_specialization if profile is not None else ''

    @staticmethod
    def _get_profile(user):
        try:
            return user.academic_profile
        except AcademicProfile.DoesNotExist:
            return None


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
            raise serializers.ValidationError(
                'لا يوجد تغيير إجباري لكلمة المرور لهذا الحساب.'
            )
        current_password = attrs.get('current_password')
        if current_password and not user.check_password(current_password):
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


class UserUpdateSerializer(serializers.Serializer):
    full_name = serializers.CharField(max_length=150, required=False)
    username = serializers.CharField(
        max_length=150,
        required=False,
        validators=User._meta.get_field('username').validators,
    )
    roles = serializers.ListField(
        child=serializers.CharField(), required=False, allow_empty=False
    )
    college = serializers.PrimaryKeyRelatedField(
        queryset=College.objects.filter(deleted_at__isnull=True),
        required=False,
        allow_null=True,
    )
    thesis_title = serializers.CharField(
        required=False, allow_blank=True
    )
    general_specialization = serializers.CharField(
        max_length=200, required=False, allow_blank=True
    )
    specific_specialization = serializers.CharField(
        max_length=200, required=False, allow_blank=True
    )

    def to_internal_value(self, data):
        if hasattr(data, 'keys'):
            unknown_fields = set(data.keys()) - set(self.fields)
            if unknown_fields:
                raise serializers.ValidationError({
                    field: 'هذا الحقل غير مدعوم.'
                    for field in sorted(unknown_fields)
                })
        return super().to_internal_value(data)

    def validate_username(self, value):
        users = User._default_manager.filter(username=value)
        if self.instance is not None:
            users = users.exclude(pk=self.instance.pk)
        if users.exists():
            raise serializers.ValidationError('اسم المستخدم مستخدم مسبقاً.')
        return value

    def validate_roles(self, value):
        if len(value) != len(set(value)):
            raise serializers.ValidationError('لا يمكن تكرار الدور.')

        invalid_codes = set(value) - CREATABLE_ROLE_CODES - {'admin'}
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
        instance = self.instance
        current_roles = list(instance.roles.all())
        roles = attrs.get('roles', current_roles)
        role_codes = {role.code for role in roles}

        current_role_codes = {role.code for role in current_roles}
        if 'admin' not in current_role_codes and 'admin' in role_codes:
            raise serializers.ValidationError({
                'roles': 'لا يمكن منح دور مدير النظام لحساب قائم.'
            })
        if (
            'admin' in current_role_codes
            and 'admin' not in role_codes
            and User._default_manager.filter(
                is_active=True,
                deleted_at__isnull=True,
                roles__code='admin',
            ).distinct().count() <= 1
        ):
            raise serializers.ValidationError({
                'roles': 'لا يمكن إزالة دور مدير النظام من حساب الإدارة الوحيد.'
            })

        profile = self._get_profile(instance)
        college = attrs.get(
            'college', profile.college if profile is not None else None
        )
        if role_codes.intersection({'doctor', 'reviewer'}) and college is None:
            raise serializers.ValidationError({
                'college': 'الكلية مطلوبة للدكتور والمراجع الأكاديمي.'
            })

        if 'doctor' in role_codes:
            academic_fields = (
                'thesis_title',
                'general_specialization',
                'specific_specialization',
            )
            missing_fields = []
            for field in academic_fields:
                value = attrs.get(
                    field, getattr(profile, field, '') if profile else ''
                )
                if not value.strip():
                    missing_fields.append(field)
            if missing_fields:
                raise serializers.ValidationError({
                    field: 'هذا الحقل مطلوب للدكتور.'
                    for field in missing_fields
                })

        return attrs

    @staticmethod
    def _get_profile(user):
        try:
            return user.academic_profile
        except AcademicProfile.DoesNotExist:
            return None

    @transaction.atomic
    def update(self, instance, validated_data):
        roles = validated_data.pop('roles', None)
        profile_fields = {
            field: validated_data.pop(field)
            for field in (
                'college',
                'thesis_title',
                'general_specialization',
                'specific_specialization',
            )
            if field in validated_data
        }

        for field in ('full_name', 'username'):
            if field in validated_data:
                setattr(instance, field, validated_data[field])
        if validated_data:
            instance.save(update_fields=tuple(validated_data))
        if roles is not None:
            instance.roles.set(roles)

        if profile_fields:
            profile, _ = AcademicProfile.objects.get_or_create(user=instance)
            for field, value in profile_fields.items():
                setattr(profile, field, value)
            profile.save(update_fields=tuple(profile_fields))
        return instance
