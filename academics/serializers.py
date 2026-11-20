from rest_framework import serializers

from django.contrib.auth import get_user_model

from .models import College, Course, CourseLevel, Department, Track


class CollegeSerializer(serializers.ModelSerializer):
    class Meta:
        model = College
        fields = ('id', 'name')
        read_only_fields = ('id',)


class CourseLevelSerializer(serializers.ModelSerializer):
    class Meta:
        model = CourseLevel
        fields = ('id', 'name')


class CourseSerializer(serializers.ModelSerializer):
    prerequisite = serializers.PrimaryKeyRelatedField(
        queryset=Course.objects.filter(deleted_at__isnull=True),
        allow_null=True,
        required=False,
    )
    level = serializers.PrimaryKeyRelatedField(queryset=CourseLevel.objects.all())
    college = serializers.PrimaryKeyRelatedField(
        queryset=College.objects.filter(deleted_at__isnull=True)
    )
    track = serializers.PrimaryKeyRelatedField(queryset=Track.objects.all())
    credit_hours = serializers.DecimalField(
        max_digits=6, decimal_places=2, read_only=True
    )

    class Meta:
        model = Course
        fields = (
            'code',
            'name',
            'prerequisite',
            'level',
            'college',
            'theory_hours',
            'practical_hours',
            'credit_hours',
            'track',
            'id',
        )
        read_only_fields = ('credit_hours', 'id')

    def validate_code(self, value):
        courses = Course.objects.filter(code=value, deleted_at__isnull=True)
        if self.instance is not None:
            courses = courses.exclude(pk=self.instance.pk)
        if courses.exists():
            raise serializers.ValidationError('رمز المقرر مستخدم مسبقاً.')
        return value

    def validate(self, attrs):
        college = attrs.get(
            'college', self.instance.college if self.instance is not None else None
        )
        track = attrs.get(
            'track', self.instance.track if self.instance is not None else None
        )
        prerequisite = attrs.get(
            'prerequisite',
            self.instance.prerequisite if self.instance is not None else None,
        )

        if college is not None and track is not None:
            if track.college_id != college.pk:
                raise serializers.ValidationError(
                    {'track': 'يجب أن يتبع المسار الكلية نفسها.'}
                )
        if self.instance is not None and prerequisite is not None:
            if prerequisite.pk == self.instance.pk:
                raise serializers.ValidationError(
                    {'prerequisite': 'لا يمكن أن يكون المقرر متطلباً لنفسه.'}
                )
        return attrs


class TrackSerializer(serializers.ModelSerializer):
    college = serializers.PrimaryKeyRelatedField(
        queryset=College.objects.filter(deleted_at__isnull=True)
    )
    department = serializers.PrimaryKeyRelatedField(
        queryset=Department.objects.filter(deleted_at__isnull=True),
        allow_null=True,
        required=False,
    )
    reviewer = serializers.PrimaryKeyRelatedField(
        queryset=get_user_model().objects.filter(deleted_at__isnull=True),
        allow_null=True,
        required=False,
    )

    class Meta:
        model = Track
        fields = ('id', 'name', 'college', 'department', 'reviewer')
        read_only_fields = ('id',)

    def validate(self, attrs):
        college = attrs.get(
            'college', self.instance.college if self.instance is not None else None
        )
        department = attrs.get(
            'department',
            self.instance.department if self.instance is not None else None,
        )
        reviewer = attrs.get(
            'reviewer', self.instance.reviewer if self.instance is not None else None
        )
        name = attrs.get('name', self.instance.name if self.instance is not None else None)

        errors = {}
        if department is not None and college is not None:
            if department.college_id != college.pk:
                errors['department'] = 'يجب أن يتبع القسم كلية المسار نفسها.'
        if reviewer is not None and not reviewer.roles.filter(code='reviewer').exists():
            errors['reviewer'] = 'هذا الحساب ليس له دور المراجع الأكاديمي.'
        if name is not None and college is not None:
            tracks = Track.objects.filter(college=college, name=name)
            if self.instance is not None:
                tracks = tracks.exclude(pk=self.instance.pk)
            if tracks.exists():
                errors['name'] = 'اسم المسار مستخدم مسبقاً في هذه الكلية.'
        if errors:
            raise serializers.ValidationError(errors)
        return attrs
