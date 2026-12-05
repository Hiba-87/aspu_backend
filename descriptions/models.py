import re
import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models

from .workflow_context import _submission_workflow_write_allowed


def normalize_arabic(text):
    """يوحّد صيغة النص العربي لمنع تكرار الفعل: يزيل التشكيل والتطويل ويوحّد الهمزات."""
    text = re.sub(r'[\u0617-\u061A\u064B-\u0652\u0640]', '', text)
    text = re.sub(r'[إأآٱ]', 'ا', text)
    return re.sub(r'\s+', ' ', text).strip()


class BloomLevel(models.Model):
    level = models.PositiveSmallIntegerField(primary_key=True, verbose_name='رقم المستوى')
    name_ar = models.CharField(max_length=50, verbose_name='الاسم بالعربية')
    name_en = models.CharField(max_length=50, verbose_name='الاسم بالإنجليزية')

    class Meta:
        verbose_name = 'مستوى بلوم'
        verbose_name_plural = 'مستويات بلوم'
        ordering = ['level']

    def __str__(self):
        return f'{self.level}. {self.name_ar}'


class BloomVerb(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    level = models.ForeignKey(
        BloomLevel, on_delete=models.PROTECT,
        related_name='verbs', verbose_name='مستوى بلوم'
    )
    verb = models.CharField(max_length=100, verbose_name='الفعل')
    normalized_verb = models.CharField(
        max_length=100, editable=False, verbose_name='الفعل بعد التطبيع'
    )
    is_active = models.BooleanField(
        default=True,
        verbose_name='فعال للاختيار في التوصيف',
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='+', verbose_name='أضافه'
    )

    class Meta:
        verbose_name = 'فعل بلوم'
        verbose_name_plural = 'أفعال بلوم'
        ordering = ['level', 'verb']
        constraints = [
            models.UniqueConstraint(
                fields=('level', 'normalized_verb'),
                name='uq_bloom_verb_per_level',
            )
        ]

    def clean(self):
        self.normalized_verb = normalize_arabic(self.verb)
        clash = BloomVerb.objects.filter(
            level_id=self.level_id,
            normalized_verb=self.normalized_verb,
        ).exclude(pk=self.pk)
        if clash.exists():
            raise ValidationError({'verb': 'هذا الفعل موجود مسبقاً (قد يكون بتشكيل أو همزة مختلفة).'})

    def save(self, *args, **kwargs):
        self.normalized_verb = normalize_arabic(self.verb)
        super().save(*args, **kwargs)

    def __str__(self):
        return self.verb


class SpecSubmissionStatus(models.TextChoices):
    SUBMITTED = 'submitted', 'قيد المراجعة'
    ACCEPTED = 'accepted', 'مقبول'
    REJECTED = 'rejected', 'مرفوض'
    CANCELLED = 'cancelled', 'ملغى'


class SpecSubmissionQuerySet(models.QuerySet):
    workflow_fields = {
        'status',
        'decided_by',
        'decided_by_id',
        'decided_at',
        'review_note',
        'cancel_reason',
    }

    def bulk_create(self, objs, *args, **kwargs):
        if kwargs.get('update_conflicts'):
            raise ValidationError('لا يمكن استخدام الإدراج المتعارض لتعديل نسخة محفوظة.')
        raise ValidationError(
            'لا يمكن إنشاء نسخ التوصيف باستخدام bulk_create؛ استخدم مسار دورة العمل.'
        )

    def update(self, **kwargs):
        if set(kwargs).intersection(self.workflow_fields):
            raise ValidationError(
                'لا يمكن تغيير حالة النسخة أو قرار المراجع عبر QuerySet.update().'
            )
        raise ValidationError(
            'استخدم مسار دورة العمل لتغيير بيانات نسخة التوصيف.'
        )

    def bulk_update(self, objs, fields, batch_size=None):
        if set(fields).intersection(self.workflow_fields):
            raise ValidationError(
                'لا يمكن تغيير حالة النسخة أو قرار المراجع عبر bulk_update().'
            )
        raise ValidationError(
            'استخدم مسار دورة العمل لتغيير بيانات نسخة التوصيف.'
        )

    def delete(self):
        raise ValidationError('لا يمكن حذف نسخة التوصيف.')


class SpecSubmission(models.Model):
    id = models.UUIDField(
        primary_key=True, default=uuid.uuid4, editable=False, verbose_name='المعرّف'
    )
    course = models.ForeignKey(
        'academics.Course', on_delete=models.PROTECT,
        related_name='spec_submissions', verbose_name='المقرر'
    )
    cycle_no = models.PositiveIntegerField(verbose_name='رقم الدورة')
    attempt_no = models.PositiveIntegerField(verbose_name='رقم المحاولة')
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
        related_name='authored_spec_submissions', verbose_name='مؤلف النسخة'
    )
    knowledge_measure = models.TextField(verbose_name='طرق قياس المعرفة')
    skill_measure = models.TextField(verbose_name='طرق قياس المهارة')
    competency_measure = models.TextField(verbose_name='طرق قياس الكفاية')
    teaching_method = models.TextField(verbose_name='طريقة التدريس')
    exam_template = models.TextField(verbose_name='قالب أسئلة الامتحان')
    status = models.CharField(
        max_length=20, choices=SpecSubmissionStatus.choices,
        default=SpecSubmissionStatus.SUBMITTED, verbose_name='الحالة'
    )
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
        null=True, blank=True, related_name='decided_spec_submissions',
        verbose_name='صاحب القرار'
    )
    decided_at = models.DateTimeField(
        null=True, blank=True, verbose_name='تاريخ القرار'
    )
    review_note = models.TextField(
        blank=True, default='', verbose_name='ملاحظة المراجع'
    )
    cancel_reason = models.TextField(
        blank=True, default='', verbose_name='سبب الإلغاء'
    )
    created_at = models.DateTimeField(auto_now_add=True, verbose_name='تاريخ الإنشاء')

    objects = SpecSubmissionQuerySet.as_manager()

    IMMUTABLE_FIELDS = (
        'course_id',
        'cycle_no',
        'attempt_no',
        'author_id',
        'knowledge_measure',
        'skill_measure',
        'competency_measure',
        'teaching_method',
        'exam_template',
        'created_at',
    )
    WORKFLOW_FIELDS = (
        'status',
        'decided_by_id',
        'decided_at',
        'review_note',
        'cancel_reason',
    )

    class Meta:
        verbose_name = 'نسخة توصيف'
        verbose_name_plural = 'نسخ التوصيف'
        base_manager_name = 'objects'
        constraints = [
            models.UniqueConstraint(
                fields=['course'],
                condition=models.Q(status=SpecSubmissionStatus.SUBMITTED),
                name='uq_one_submitted_per_course',
            ),
            models.UniqueConstraint(
                fields=['course', 'cycle_no', 'attempt_no'],
                name='uq_submission_course_cycle_attempt',
            ),
            models.CheckConstraint(
                condition=(
                    ~models.Q(status=SpecSubmissionStatus.REJECTED)
                    | ~models.Q(review_note='')
                ),
                name='ck_rejected_submission_review_note',
            ),
            models.CheckConstraint(
                condition=models.Q(status__in=SpecSubmissionStatus.values),
                name='ck_spec_submission_status_valid',
            ),
        ]

    def clean(self):
        super().clean()
        if (
            self.status == SpecSubmissionStatus.REJECTED
            and not self.review_note.strip()
        ):
            raise ValidationError({
                'review_note': 'يجب إدخال ملاحظة عند رفض نسخة التوصيف.'
            })

    def save(self, *args, **kwargs):
        using = kwargs.get('using') or self._state.db or 'default'
        existing = type(self)._default_manager.using(using).filter(
            pk=self.pk
        ).values(*self.IMMUTABLE_FIELDS, *self.WORKFLOW_FIELDS).first()
        if existing is None and not self._state.adding:
            raise ValidationError('لا يمكن تغيير معرّف نسخة التوصيف أو حفظ نسخة محذوفة.')
        if existing is None:
            if (
                not _submission_workflow_write_allowed()
                or self.status != SpecSubmissionStatus.SUBMITTED
                or self.decided_by_id is not None
                or self.decided_at is not None
                or self.review_note
                or self.cancel_reason
            ):
                raise ValidationError(
                    'يجب إنشاء النسخة بحالة submitted ودون بيانات قرار.'
                )
        if existing is not None:
            changed_fields = [
                field for field in self.IMMUTABLE_FIELDS
                if getattr(self, field) != existing[field]
            ]
            if changed_fields:
                raise ValidationError(
                    'لا يمكن تعديل محتوى نسخة التوصيف أو تاريخ إنشائها بعد حفظها.'
                )
            update_fields = kwargs.get('update_fields')
            persisted_workflow_fields = set(self.WORKFLOW_FIELDS)
            if update_fields is not None:
                update_fields = set(update_fields)
                kwargs['update_fields'] = update_fields
                persisted_workflow_fields = {
                    field for field in self.WORKFLOW_FIELDS
                    if field in update_fields
                    or field.removesuffix('_id') in update_fields
                }
            changed_workflow_fields = [
                field for field in persisted_workflow_fields
                if getattr(self, field) != existing[field]
            ]
            if (
                changed_workflow_fields
                and not _submission_workflow_write_allowed()
            ):
                raise ValidationError(
                    'لا يمكن تغيير حالة النسخة أو قرار المراجع خارج مسار دورة العمل.'
                )
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError('لا يمكن حذف نسخة التوصيف.')

    def __str__(self):
        return f'{self.course} - {self.cycle_no}/{self.attempt_no}'


class SpecOutcomeCategory(models.TextChoices):
    KNOWLEDGE = 'knowledge', 'معرفة'
    SKILL = 'skill', 'مهارة'
    COMPETENCY = 'competency', 'كفاية'


class ImmutableSpecChildQuerySet(models.QuerySet):
    def bulk_create(self, objs, *args, **kwargs):
        if kwargs.get('update_conflicts'):
            raise ValidationError('لا يمكن استخدام الإدراج المتعارض لتعديل بيانات نسخة محفوظة.')
        return super().bulk_create(objs, *args, **kwargs)

    def update(self, **kwargs):
        raise ValidationError('لا يمكن تعديل بيانات نسخة التوصيف بعد حفظها.')

    def bulk_update(self, objs, fields, batch_size=None):
        raise ValidationError('لا يمكن تعديل بيانات نسخة التوصيف بعد حفظها.')

    def delete(self):
        raise ValidationError('لا يمكن حذف بيانات نسخة التوصيف.')


class SpecSoLinkQuerySet(ImmutableSpecChildQuerySet):
    def bulk_create(self, objs, *args, **kwargs):
        objs = list(objs)
        outcome_model = self.model._meta.get_field('outcome').remote_field.model
        outcome_ids = {obj.outcome_id for obj in objs}
        outcomes = outcome_model._default_manager.using(self.db).in_bulk(outcome_ids)
        for obj in objs:
            outcome = outcomes.get(obj.outcome_id)
            if outcome is None:
                raise ValidationError('يجب ربط النسخة بمخرج برنامج محفوظ.')
            obj.so_code = outcome.code
            obj.so_title = outcome.title
        return super().bulk_create(objs, *args, **kwargs)


class SpecOutcome(models.Model):
    id = models.UUIDField(
        primary_key=True, default=uuid.uuid4, editable=False, verbose_name='المعرّف'
    )
    submission = models.ForeignKey(
        SpecSubmission, on_delete=models.PROTECT,
        related_name='outcomes', verbose_name='نسخة التوصيف'
    )
    category = models.CharField(
        max_length=20, choices=SpecOutcomeCategory.choices,
        verbose_name='الفئة'
    )
    position = models.IntegerField(verbose_name='ترتيب المخرج ضمن فئته')
    text = models.TextField(verbose_name='نص المخرج')
    bloom_verb = models.ForeignKey(
        BloomVerb, on_delete=models.PROTECT,
        null=True, blank=True, related_name='spec_outcomes',
        verbose_name='فعل بلوم'
    )

    objects = ImmutableSpecChildQuerySet.as_manager()

    class Meta:
        verbose_name = 'مخرج مقرر'
        verbose_name_plural = 'مخرجات المقرر'
        constraints = [
            models.UniqueConstraint(
                fields=['submission', 'category', 'position'],
                name='uq_spec_outcome_category_position',
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(
                        category=SpecOutcomeCategory.KNOWLEDGE,
                        bloom_verb__isnull=False,
                    )
                    | (
                        models.Q(
                            category__in=[
                                SpecOutcomeCategory.SKILL,
                                SpecOutcomeCategory.COMPETENCY,
                            ]
                        )
                        & models.Q(bloom_verb__isnull=True)
                    )
                ),
                name='ck_spec_outcome_bloom_verb_by_category',
            ),
        ]

    def clean(self):
        super().clean()
        if self.category == SpecOutcomeCategory.KNOWLEDGE and not self.bloom_verb_id:
            raise ValidationError({
                'bloom_verb': 'يجب اختيار فعل بلوم لمخرج المعرفة.'
            })
        if (
            self.category in (
                SpecOutcomeCategory.SKILL,
                SpecOutcomeCategory.COMPETENCY,
            )
            and self.bloom_verb_id
        ):
            raise ValidationError({
                'bloom_verb': 'لا يُستخدم فعل بلوم لمخرج المهارة أو الكفاية.'
            })

    def save(self, *args, **kwargs):
        using = kwargs.get('using') or self._state.db or 'default'
        existing = type(self)._default_manager.using(using).filter(
            pk=self.pk
        ).values(
            'submission_id', 'category', 'position', 'text', 'bloom_verb_id'
        ).first()
        if existing is None and not self._state.adding:
            raise ValidationError('لا يمكن تغيير معرّف المخرج أو حفظ مخرج محذوف.')
        if existing is not None and any((
            self.submission_id != existing['submission_id'],
            self.category != existing['category'],
            self.position != existing['position'],
            self.text != existing['text'],
            self.bloom_verb_id != existing['bloom_verb_id'],
        )):
            raise ValidationError('لا يمكن تعديل مخرج التوصيف بعد حفظه.')
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError('لا يمكن حذف مخرج التوصيف.')

    def __str__(self):
        return f'{self.get_category_display()} - {self.position}'


class SpecSoLink(models.Model):
    id = models.UUIDField(
        primary_key=True, default=uuid.uuid4, editable=False, verbose_name='المعرّف'
    )
    submission = models.ForeignKey(
        SpecSubmission, on_delete=models.PROTECT,
        related_name='so_links', verbose_name='نسخة التوصيف'
    )
    outcome = models.ForeignKey(
        'academics.StudentOutcome', on_delete=models.PROTECT,
        related_name='spec_so_links', verbose_name='مخرج البرنامج الأصلي'
    )
    so_code = models.TextField(verbose_name='رمز مخرج البرنامج وقت الإرسال')
    so_title = models.TextField(verbose_name='عنوان مخرج البرنامج وقت الإرسال')
    linked = models.BooleanField(verbose_name='هل يغطي المقرر هذا المخرج؟')

    objects = SpecSoLinkQuerySet.as_manager()

    class Meta:
        verbose_name = 'ربط مخرج برنامج'
        verbose_name_plural = 'روابط مخرجات البرنامج'
        constraints = [
            models.UniqueConstraint(
                fields=['submission', 'outcome'],
                name='uq_spec_so_link_submission_outcome',
            )
        ]

    def save(self, *args, **kwargs):
        using = kwargs.get('using') or self._state.db or 'default'
        existing = type(self)._default_manager.using(using).filter(
            pk=self.pk
        ).values(
            'submission_id', 'outcome_id', 'so_code', 'so_title', 'linked'
        ).first()
        if existing is None and not self._state.adding:
            raise ValidationError('لا يمكن تغيير معرّف الربط أو حفظ ربط محذوف.')
        if existing is None:
            outcome_model = type(self)._meta.get_field(
                'outcome'
            ).remote_field.model
            try:
                outcome = outcome_model._default_manager.using(using).get(
                    pk=self.outcome_id
                )
            except outcome_model.DoesNotExist as exc:
                raise ValidationError(
                    {'outcome': 'يجب اختيار مخرج برنامج محفوظ.'}
                ) from exc
            self.so_code = outcome.code
            self.so_title = outcome.title
        if existing is not None and any((
            self.submission_id != existing['submission_id'],
            self.outcome_id != existing['outcome_id'],
            self.so_code != existing['so_code'],
            self.so_title != existing['so_title'],
            self.linked != existing['linked'],
        )):
            raise ValidationError('لا يمكن تعديل ربط مخرجات البرنامج بعد حفظه.')
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError('لا يمكن حذف ربط مخرجات البرنامج.')

    def __str__(self):
        return f'{self.submission} - {self.so_code}'
