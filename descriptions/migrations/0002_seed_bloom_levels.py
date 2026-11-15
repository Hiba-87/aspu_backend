from django.db import migrations

LEVELS = [
    (1, 'التذكر', 'Remember'),
    (2, 'الفهم', 'Understand'),
    (3, 'التطبيق', 'Apply'),
    (4, 'التحليل', 'Analyze'),
    (5, 'التقييم', 'Evaluate'),
    (6, 'الإبداع', 'Create'),
]


def create_levels(apps, schema_editor):
    BloomLevel = apps.get_model('descriptions', 'BloomLevel')
    for level, name_ar, name_en in LEVELS:
        BloomLevel.objects.update_or_create(
            level=level, defaults={'name_ar': name_ar, 'name_en': name_en}
        )


def delete_levels(apps, schema_editor):
    BloomLevel = apps.get_model('descriptions', 'BloomLevel')
    BloomLevel.objects.filter(level__in=[lv for lv, _, _ in LEVELS]).delete()


class Migration(migrations.Migration):

    dependencies = [
        ('descriptions', '0001_initial'),
    ]

    operations = [
        migrations.RunPython(create_levels, delete_levels),
    ]
