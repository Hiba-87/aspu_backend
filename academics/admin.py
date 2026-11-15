from django.contrib import admin
from .models import College, Course, CourseLevel, Department, StudentOutcome, Track


@admin.register(College)
class CollegeAdmin(admin.ModelAdmin):
    list_display = ('name',)
    search_fields = ('name',)


@admin.register(Department)
class DepartmentAdmin(admin.ModelAdmin):
    list_display = ('name', 'college')
    list_filter = ('college',)


@admin.register(Track)
class TrackAdmin(admin.ModelAdmin):
    list_display = ('name', 'college', 'department', 'reviewer')
    list_filter = ('college',)
@admin.register(CourseLevel)
class CourseLevelAdmin(admin.ModelAdmin):
    list_display = ('name', 'sort_order')


@admin.register(Course)
class CourseAdmin(admin.ModelAdmin):
    list_display = ('code', 'name', 'college', 'track', 'level', 'credit_hours', 'spec_state')
    list_filter = ('college', 'track', 'level', 'spec_state')
    search_fields = ('code', 'name')
    readonly_fields = (
        'spec_state',
        'cycle_no',
        'credit_hours',
        'current_submission',
        'accepted_submission',
    )


@admin.register(StudentOutcome)
class StudentOutcomeAdmin(admin.ModelAdmin):
    list_display = ('code', 'title', 'college', 'sort_order')
    list_filter = ('college',)
    search_fields = ('code', 'title')