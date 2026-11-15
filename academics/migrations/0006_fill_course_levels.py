from django.db import migrations

LEVELS = [
    'المستوى الأول',
    'المستوى الثاني',
    'المستوى الثالث',
    'المستوى الرابع',
    'المستوى الخامس',
    'المستوى السادس',
    'المستوى السابع',
    'المستوى الثامن',
    'المستوى التاسع',
    'المستوى العاشر',
]


def create_levels(apps, schema_editor):
    CourseLevel = apps.get_model('academics', 'CourseLevel')
    for order, name in enumerate(LEVELS, start=1):
        CourseLevel.objects.update_or_create(name=name, defaults={'sort_order': order})


def delete_levels(apps, schema_editor):
    CourseLevel = apps.get_model('academics', 'CourseLevel')
    CourseLevel.objects.filter(name__in=LEVELS).delete()


class Migration(migrations.Migration):

    dependencies = [
        ('academics', '0005_remove_course_credit_hours'),
    ]

    operations = [
        migrations.RunPython(create_levels, delete_levels),
    ]