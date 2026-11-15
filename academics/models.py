import uuid
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import F, Q, Value

# كل ساعة عملية تُحسب نصف ساعة معتمدة
PRACTICAL_CREDIT_FACTOR = Decimal('0.5')


class College(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=200, unique=True, verbose_name='اسم الكلية')
    deleted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = 'كلية'
        verbose_name_plural = 'الكليات'

    def __str__(self):
        return self.name


class StudentOutcome(models.Model):
    id = models.UUIDField(
        primary_key=True, default=uuid.uuid4, editable=False, verbose_name='المعرّف'
    )
    college = models.ForeignKey(
        College, on_delete=models.PROTECT,
        related_name='student_outcomes', verbose_name='الكلية'
    )
    code = models.TextField(verbose_name='الرمز')
    title = models.TextField(verbose_name='نص المخرج')
    sort_order = models.PositiveIntegerField(default=0, verbose_name='ترتيب العرض')
    deleted_at = models.DateTimeField(
        null=True, blank=True, verbose_name='تاريخ الحذف'
    )

    class Meta:
        verbose_name = 'مخرج برنامج'
        verbose_name_plural = 'مخرجات البرنامج'
        constraints = [
            models.UniqueConstraint(
                fields=['college', 'code'],
                name='uq_student_outcome_code_per_college',
            )
        ]

    def __str__(self):
        return f'{self.code} - {self.title}'


class Department(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    college = models.ForeignKey(
        College, on_delete=models.PROTECT,
        related_name='departments', verbose_name='الكلية'
    )
    name = models.CharField(max_length=200, verbose_name='اسم القسم')
    deleted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = 'قسم'
        verbose_name_plural = 'الأقسام'
        constraints = [
            models.UniqueConstraint(
                fields=['college', 'name'], name='uq_department_name_per_college'
            )
        ]

    def __str__(self):
        return f'{self.name} - {self.college.name}'


class Track(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=200, verbose_name='اسم المسار')
    college = models.ForeignKey(
        College, on_delete=models.PROTECT,
        related_name='tracks', verbose_name='الكلية'
    )
    department = models.ForeignKey(
        Department, on_delete=models.PROTECT,
        null=True, blank=True, related_name='tracks', verbose_name='القسم'
    )
    reviewer = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='reviewed_track',
        verbose_name='المراجع الأكاديمي'
    )

    class Meta:
        verbose_name = 'مسار'
        verbose_name_plural = 'المسارات'
        constraints = [
            models.UniqueConstraint(
                fields=['college', 'name'], name='uq_track_name_per_college'
            )
        ]

    def clean(self):
        if self.department and self.department.college_id != self.college_id:
            raise ValidationError({'department': 'القسم يجب أن يتبع كلية المسار نفسها.'})
        if self.reviewer and not self.reviewer.roles.filter(code='reviewer').exists():
            raise ValidationError({'reviewer': 'هذا الحساب ليس له دور المراجع الأكاديمي.'})

    def __str__(self):
        return f'{self.name} - {self.college.name}'


class CourseLevel(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=100, unique=True, verbose_name='اسم المستوى')
    sort_order = models.PositiveIntegerField(default=0, verbose_name='الترتيب')

    class Meta:
        verbose_name = 'مستوى'
        verbose_name_plural = 'المستويات'
        ordering = ['sort_order']

    def __str__(self):
        return self.name


class SpecState(models.TextChoices):
    NOT_SUBMITTED = 'not_submitted', 'لم يُقدَّم'
    PENDING = 'pending', 'قيد الانتظار'
    ACCEPTED = 'accepted', 'مقبول'
    REJECTED = 'rejected', 'مرفوض'
    REOPENED = 'reopened', 'قيد التعديل'


class Course(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    code = models.CharField(max_length=50, verbose_name='رمز المقرر')
    name = models.CharField(max_length=200, verbose_name='اسم المقرر')
    college = models.ForeignKey(
        College, on_delete=models.PROTECT,
        related_name='courses', verbose_name='الكلية'
    )
    department = models.ForeignKey(
        Department, on_delete=models.PROTECT,
        null=True, blank=True, related_name='courses', verbose_name='القسم'
    )
    track = models.ForeignKey(
        Track, on_delete=models.PROTECT,
        related_name='courses', verbose_name='المسار'
    )
    prerequisite = models.ForeignKey(
        'self', on_delete=models.SET_NULL,
        null=True, blank=True, related_name='required_for',
        verbose_name='المتطلب السابق'
    )
    level = models.ForeignKey(
        CourseLevel, on_delete=models.PROTECT,
        related_name='courses', verbose_name='المستوى'
    )
    theory_hours = models.DecimalField(
        max_digits=4, decimal_places=1, default=0,
        validators=[MinValueValidator(0)], verbose_name='الساعات النظرية'
    )
    practical_hours = models.DecimalField(
        max_digits=4, decimal_places=1, default=0,
        validators=[MinValueValidator(0)], verbose_name='الساعات العملية'
    )
    credit_hours = models.GeneratedField(
        expression=F('theory_hours') + F('practical_hours') * Value(PRACTICAL_CREDIT_FACTOR),
        output_field=models.DecimalField(max_digits=6, decimal_places=2),
        db_persist=True,
        verbose_name='الساعات المعتمدة',
    )
    sort_order = models.PositiveIntegerField(default=0, verbose_name='الترتيب داخل المسار')
    spec_state = models.CharField(
        max_length=20, choices=SpecState.choices,
        default=SpecState.NOT_SUBMITTED, verbose_name='حالة التوصيف'
    )
    cycle_no = models.PositiveIntegerField(default=0, verbose_name='رقم دورة التوصيف')
    current_submission = models.ForeignKey(
        'descriptions.SpecSubmission', on_delete=models.SET_NULL,
        null=True, blank=True, related_name='+',
        verbose_name='نسخة التوصيف الحالية'
    )
    accepted_submission = models.ForeignKey(
        'descriptions.SpecSubmission', on_delete=models.SET_NULL,
        null=True, blank=True, related_name='+',
        verbose_name='آخر نسخة مقبولة'
    )
    deleted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = 'مقرر'
        verbose_name_plural = 'المقررات'
        ordering = ['sort_order', 'code']
        constraints = [
            models.UniqueConstraint(
                fields=['code'], condition=Q(deleted_at__isnull=True),
                name='uq_course_code_active'
            )
        ]

   
    def clean(self):
        if self.track_id and self.college_id and self.track.college_id != self.college_id:
            raise ValidationError({'track': 'المسار يجب أن يتبع كلية المقرر نفسها.'})
        if self.department_id and self.college_id and self.department.college_id != self.college_id:
            raise ValidationError({'department': 'القسم يجب أن يتبع كلية المقرر نفسها.'})
        if self.prerequisite_id and self.prerequisite_id == self.id:
            raise ValidationError({'prerequisite': 'لا يمكن أن يكون المقرر متطلباً سابقاً لنفسه.'})

    def __str__(self):
        return f'{self.code} - {self.name}'