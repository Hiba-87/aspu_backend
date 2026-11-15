from django.contrib import admin

from .models import Notification


@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin):
    list_display = ('recipient', 'type', 'course', 'track', 'created_at', 'read_at')
    list_filter = ('type', 'read_at', 'created_at')
    search_fields = (
        'recipient__username',
        'recipient__full_name',
        'course__code',
        'course__name',
        'track__name',
    )
    readonly_fields = ('created_at',)
