from django.contrib import admin

from .models import BloomLevel, BloomVerb, SpecOutcome, SpecSoLink, SpecSubmission


@admin.register(BloomLevel)
class BloomLevelAdmin(admin.ModelAdmin):
    list_display = ('level', 'name_ar', 'name_en')

    def has_add_permission(self, request):
        return request.user.is_superuser

    def has_change_permission(self, request, obj=None):
        return request.user.is_superuser

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser


@admin.register(BloomVerb)
class BloomVerbAdmin(admin.ModelAdmin):
    list_display = ('verb', 'level', 'created_by')
    list_filter = ('level',)
    search_fields = ('verb', 'normalized_verb')
    readonly_fields = ('normalized_verb', 'created_by')

    def save_model(self, request, obj, form, change):
        if not change:
            obj.created_by = request.user
        super().save_model(request, obj, form, change)


@admin.register(SpecSubmission)
class SpecSubmissionAdmin(admin.ModelAdmin):
    list_display = ('course', 'cycle_no', 'attempt_no', 'status', 'author', 'created_at')
    list_filter = ('status', 'course__college')
    search_fields = ('course__code', 'course__name', 'author__full_name')
    readonly_fields = (
        'course',
        'cycle_no',
        'attempt_no',
        'author',
        'knowledge_measure',
        'skill_measure',
        'competency_measure',
        'teaching_method',
        'exam_template',
        'created_at',
        'status',
        'decided_by',
        'decided_at',
        'review_note',
        'cancel_reason',
    )

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(SpecOutcome)
class SpecOutcomeAdmin(admin.ModelAdmin):
    list_display = ('submission', 'category', 'position', 'text', 'bloom_verb')
    list_filter = ('category',)
    search_fields = ('text', 'submission__course__code', 'submission__course__name')

    def has_delete_permission(self, request, obj=None):
        return False

    def get_readonly_fields(self, request, obj=None):
        if obj:
            return ('submission', 'category', 'position', 'text', 'bloom_verb')
        return ()


@admin.register(SpecSoLink)
class SpecSoLinkAdmin(admin.ModelAdmin):
    list_display = ('submission', 'outcome', 'so_code', 'so_title', 'linked')
    list_filter = ('linked',)
    search_fields = (
        'so_code',
        'so_title',
        'submission__course__code',
        'submission__course__name',
    )

    def has_delete_permission(self, request, obj=None):
        return False

    def get_readonly_fields(self, request, obj=None):
        if obj:
            return ('submission', 'outcome', 'so_code', 'so_title', 'linked')
        return ()
