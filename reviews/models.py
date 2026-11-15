import uuid

from django.conf import settings
from django.db import models


class NotificationType(models.TextChoices):
    SPEC_SUBMITTED = 'spec_submitted', 'إرسال توصيف'


class Notification(models.Model):
    id = models.UUIDField(
        primary_key=True, default=uuid.uuid4, editable=False, verbose_name='المعرّف'
    )
    recipient = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
        related_name='notifications', verbose_name='الحساب المستلم'
    )
    type = models.CharField(
        max_length=30, choices=NotificationType.choices, verbose_name='نوع الإشعار'
    )
    course = models.ForeignKey(
        'academics.Course', on_delete=models.PROTECT,
        null=True, blank=True, related_name='notifications',
        verbose_name='المقرر'
    )
    track = models.ForeignKey(
        'academics.Track', on_delete=models.PROTECT,
        null=True, blank=True, related_name='notifications',
        verbose_name='المسار'
    )
    params = models.JSONField(default=dict, verbose_name='المعاملات')
    created_at = models.DateTimeField(auto_now_add=True, verbose_name='تاريخ الإنشاء')
    read_at = models.DateTimeField(
        null=True, blank=True, verbose_name='وقت القراءة'
    )

    class Meta:
        verbose_name = 'إشعار'
        verbose_name_plural = 'الإشعارات'
        ordering = ['-created_at']
        constraints = [
            models.CheckConstraint(
                condition=models.Q(type__in=NotificationType.values),
                name='ck_notification_type_valid',
            )
        ]

    def __str__(self):
        return f'{self.get_type_display()} - {self.recipient}'
