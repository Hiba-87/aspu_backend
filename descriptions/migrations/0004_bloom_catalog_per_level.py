import re
import uuid

from django.db import migrations, models
from django.db.migrations.exceptions import IrreversibleError
from django.db.models import Count


LEVELS = (
    (1, 'التذكر', 'Remember'),
    (2, 'الفهم', 'Understand'),
    (3, 'التطبيق', 'Apply'),
    (4, 'التحليل', 'Analyze'),
    (5, 'التقييم', 'Evaluate'),
    (6, 'الإبداع', 'Create'),
)

VERBS = {
    1: (
        'يعرّف', 'يذكر', 'يعدد', 'يسمي', 'يحدد',
        'يتعرف على', 'يسترجع', 'يسرد', 'يصف', 'يطابق',
    ),
    2: (
        'يشرح', 'يفسر', 'يلخص', 'يوضح', 'يصنف',
        'يعطي أمثلة', 'يعيد صياغة', 'يقارن', 'يستنتج', 'يميز',
    ),
    3: (
        'يطبق', 'يستخدم', 'ينفذ', 'يحسب', 'يحل',
        'يشغل', 'يوظف', 'يرسم', 'يبرمج', 'يجري',
    ),
    4: (
        'يحلل', 'يميز', 'يقارن', 'يربط', 'يفكك',
        'يصنف', 'يستكشف', 'يستدل', 'يحدد العلاقات', 'يكتشف الأسباب',
    ),
    5: (
        'يقيّم', 'ينقد', 'يبرر', 'يحكم', 'يتحقق من',
        'يدافع عن', 'يراجع', 'يختار بناءً على معايير', 'يوصي',
        'يستنتج مدى الفاعلية',
    ),
    6: (
        'يصمم', 'ينشئ', 'يطور', 'يبتكر', 'يؤلف',
        'يخطط', 'يبني', 'ينتج', 'يركب', 'يقترح حلاً',
    ),
}


def normalize_arabic(text):
    text = re.sub(r'[\u0617-\u061A\u064B-\u0652\u0640]', '', text)
    text = re.sub(r'[إأآٱ]', 'ا', text)
    return re.sub(r'\s+', ' ', text).strip()


def seed_bloom_catalog(apps, schema_editor):
    BloomLevel = apps.get_model('descriptions', 'BloomLevel')
    BloomVerb = apps.get_model('descriptions', 'BloomVerb')

    for level, name_ar, name_en in LEVELS:
        BloomLevel.objects.update_or_create(
            level=level,
            defaults={'name_ar': name_ar, 'name_en': name_en},
        )

    BloomVerb.objects.all().update(is_active=False)
    for level, verbs in VERBS.items():
        for verb in verbs:
            BloomVerb.objects.update_or_create(
                level_id=level,
                normalized_verb=normalize_arabic(verb),
                defaults={
                    'verb': verb,
                    'is_active': True,
                },
            )


def reverse_seed_bloom_catalog(apps, schema_editor):
    BloomVerb = apps.get_model('descriptions', 'BloomVerb')
    duplicates = (
        BloomVerb.objects.values('normalized_verb')
        .annotate(count=Count('pk'))
        .filter(count__gt=1)
    )
    if duplicates.exists():
        raise IrreversibleError(
            'Bloom verbs in multiple levels cannot be restored to global uniqueness.'
        )
    BloomVerb.objects.all().update(is_active=True)


class Migration(migrations.Migration):

    dependencies = [
        ('descriptions', '0003_specsubmission_specsolink_specoutcome_and_more'),
    ]

    operations = [
        migrations.AlterField(
            model_name='bloomverb',
            name='normalized_verb',
            field=models.CharField(
                editable=False,
                max_length=100,
                verbose_name='الفعل بعد التطبيع',
            ),
        ),
        migrations.AddField(
            model_name='bloomverb',
            name='is_active',
            field=models.BooleanField(
                default=True,
                verbose_name='فعال للاختيار في التوصيف',
            ),
        ),
        migrations.AddConstraint(
            model_name='bloomverb',
            constraint=models.UniqueConstraint(
                fields=('level', 'normalized_verb'),
                name='uq_bloom_verb_per_level',
            ),
        ),
        migrations.RunPython(
            seed_bloom_catalog,
            reverse_seed_bloom_catalog,
        ),
    ]
