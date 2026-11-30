from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from django.core.exceptions import PermissionDenied

from .models import AcademicProfile, CustomUser, Role


class AcademicProfileInline(admin.StackedInline):
    model = AcademicProfile
    extra = 0
    verbose_name_plural = 'الملف الأكاديمي'


@admin.register(Role)
class RoleAdmin(admin.ModelAdmin):
    list_display = ('name', 'code')


@admin.register(CustomUser)
class CustomUserAdmin(UserAdmin):
    list_display = ('username', 'full_name', 'is_active', 'must_change_password')
    inlines = [AcademicProfileInline]
    fieldsets = UserAdmin.fieldsets + (
        ('بيانات النظام', {'fields': ('full_name', 'roles', 'must_change_password', 'deleted_at')}),
    )
    add_fieldsets = UserAdmin.add_fieldsets + (
        ('بيانات النظام', {'fields': ('full_name', 'roles', 'must_change_password')}),
    )

    @staticmethod
    def _is_application_admin(request):
        user = request.user
        return (
            user.is_authenticated
            and user.roles.filter(code='admin').exists()
        )

    def has_add_permission(self, request):
        return (
            self._is_application_admin(request)
            and super().has_add_permission(request)
        )

    def has_change_permission(self, request, obj=None):
        return (
            self._is_application_admin(request)
            and super().has_change_permission(request, obj)
        )

    def get_readonly_fields(self, request, obj=None):
        readonly_fields = super().get_readonly_fields(request, obj)
        if obj is None or 'must_change_password' in readonly_fields:
            return readonly_fields
        return tuple(readonly_fields) + ('must_change_password',)

    def user_change_password(self, request, id, form_url=''):
        raise PermissionDenied(
            'استخدم واجهة إعادة تعيين كلمة المرور الإدارية.'
        )

    def save_model(self, request, obj, form, change):
        if not change:
            obj.must_change_password = True
        super().save_model(request, obj, form, change)