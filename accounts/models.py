import uuid
from django.contrib.auth.models import AbstractUser
from django.db import models


class Role(models.Model):
    name = models.CharField(max_length=50, unique=True, verbose_name='اسم الدور')
    code = models.CharField(max_length=50, unique=True, verbose_name='رمز الدور')

    def __str__(self):
        return self.name


class CustomUser(AbstractUser):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    full_name = models.CharField(max_length=150, verbose_name='الاسم الكامل')
    roles = models.ManyToManyField(
        Role, related_name='users', blank=True, verbose_name='أدوار المستخدم'
    )
    must_change_password = models.BooleanField(
        default=True, verbose_name='يجب تغيير كلمة المرور'
    )
    deleted_at = models.DateTimeField(null=True, blank=True)

    REQUIRED_FIELDS = ['full_name']

    def __str__(self):
        return self.full_name
    
class AcademicProfile(models.Model):
    user = models.OneToOneField(
        CustomUser, on_delete=models.CASCADE,
        primary_key=True, related_name='academic_profile',
        verbose_name='الحساب'
    )
    college = models.ForeignKey(
        'academics.College', on_delete=models.PROTECT,
        null=True, blank=True, related_name='profiles',
        verbose_name='الكلية'
    )
    thesis_title = models.TextField(blank=True, verbose_name='عنوان الأطروحة')
    general_specialization = models.CharField(
        max_length=200, blank=True, verbose_name='الاختصاص العام'
    )
    specific_specialization = models.CharField(
        max_length=200, blank=True, verbose_name='الاختصاص الدقيق'
    )

    def __str__(self):
        return f'ملف {self.user.full_name}'