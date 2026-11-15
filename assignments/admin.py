from django.contrib import admin
from .models import CourseTeacher


@admin.register(CourseTeacher)
class CourseTeacherAdmin(admin.ModelAdmin):
    list_display = ('course', 'doctor', 'assignment_type', 'assigned_at')
    list_filter = ('assignment_type', 'course__college')
    search_fields = ('course__code', 'course__name', 'doctor__full_name')
    readonly_fields = ('assigned_by', 'assigned_at')

    def save_model(self, request, obj, form, change):
        if not change:
            obj.assigned_by = request.user
        super().save_model(request, obj, form, change)