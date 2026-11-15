import uuid
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q


class AssignmentType(models.TextChoices):
    RESPONSIBLE = 'responsible', 'مسؤول عن التوصيف'
    VIEWER = 'viewer', 'للاطلاع فقط'


class CourseTeacher(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    course = models.ForeignKey(
        'academics.Course', on_delete=models.CASCADE,
        related_name='teacher_assignments', verbose_name='المقرر'
    )
    doctor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
        related_name='course_assignments', verbose_name='الدكتور',
        limit_choices_to={'roles__code': 'doctor'},
    )
    assignment_type = models.CharField(
        max_length=20, choices=AssignmentType.choices,
        default=AssignmentType.VIEWER, verbose_name='نوع الصلاحية'
    )
    assigned_at = models.DateTimeField(auto_now_add=True, verbose_name='وقت الإسناد')
    assigned_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='+', verbose_name='أُسند بواسطة'
    )

    class Meta:
        verbose_name = 'إسناد'
        verbose_name_plural = 'إسناد الدكاترة'
        constraints = [
            models.UniqueConstraint(
                fields=['course', 'doctor'], name='uq_course_doctor'
            ),
            models.UniqueConstraint(
                fields=['course'],
                condition=Q(assignment_type='responsible'),
                name='uq_one_responsible_per_course',
            ),
        ]

    def clean(self):
        if self.doctor_id and not self.doctor.roles.filter(code='doctor').exists():
            raise ValidationError({'doctor': 'هذا الحساب ليس له دور الدكتور.'})

    def __str__(self):
        return f'{self.doctor.full_name} - {self.course.code} ({self.get_assignment_type_display()})'