from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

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

    def save_model(self, request, obj, form, change):
        if not change:
            obj.must_change_password = True
        super().save_model(request, obj, form, change)