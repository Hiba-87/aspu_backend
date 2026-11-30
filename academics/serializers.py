from rest_framework import serializers

from django.contrib.auth import get_user_model
from accounts.models import AcademicProfile
from assignments.models import AssignmentType, CourseTeacher
from descriptions.serializers import CourseSpecificationReadSerializer

from .models import College, Course, CourseLevel, Department, StudentOutcome, Track

User = get_user_model()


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
            'spec_state',
            'cycle_no',
        )
        read_only_fields = ('credit_hours', 'id', 'spec_state', 'cycle_no')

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
        if (
            prerequisite is not None
            and college is not None
            and prerequisite.college_id != college.pk
        ):
            raise serializers.ValidationError(
                {'prerequisite': 'يجب أن يتبع المتطلب السابق الكلية نفسها.'}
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
        if reviewer is not None and (
            'reviewer' in attrs or 'college' in attrs
        ):
            if not reviewer.is_active or reviewer.deleted_at is not None:
                errors['reviewer'] = 'يجب اختيار حساب مراجع نشط وغير محذوف.'
            reviewer_college_id = AcademicProfile.objects.filter(
                user=reviewer
            ).values_list('college_id', flat=True).first()
            if reviewer_college_id != college.pk:
                errors['reviewer'] = (
                    'يجب أن تتبع كلية المراجع كلية المسار نفسها.'
                )
            assigned_tracks = Track.objects.filter(reviewer=reviewer)
            if self.instance is not None:
                assigned_tracks = assigned_tracks.exclude(pk=self.instance.pk)
            if assigned_tracks.exists():
                errors['reviewer'] = 'المراجع مكلف بمسار آخر بالفعل.'
        if name is not None and college is not None:
            tracks = Track.objects.filter(college=college, name=name)
            if self.instance is not None:
                tracks = tracks.exclude(pk=self.instance.pk)
            if tracks.exists():
                errors['name'] = 'اسم المسار مستخدم مسبقاً في هذه الكلية.'
        if errors:
            raise serializers.ValidationError(errors)
        return attrs


class ProfileCollegeSerializer(serializers.ModelSerializer):
    class Meta:
        model = College
        fields = ('id', 'name')


class ProfileDepartmentSerializer(serializers.ModelSerializer):
    class Meta:
        model = Department
        fields = ('id', 'name')


class ProfileCourseLevelSerializer(serializers.ModelSerializer):
    class Meta:
        model = CourseLevel
        fields = ('id', 'name')


class ProfileUserSerializer(serializers.ModelSerializer):
    roles = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = ('id', 'full_name', 'username', 'is_active', 'roles')

    def get_roles(self, user):
        roles = sorted(user.roles.all(), key=lambda role: role.code)
        return [{'code': role.code, 'name': role.name} for role in roles]


class CourseAssignmentProfileSerializer(serializers.ModelSerializer):
    doctor = ProfileUserSerializer(read_only=True)

    class Meta:
        model = CourseTeacher
        fields = ('id', 'doctor', 'assignment_type', 'assigned_at')


class AdminCourseProfileSerializer(CourseSpecificationReadSerializer):
    teacher_assignments = serializers.SerializerMethodField()

    def get_course(self, instance):
        data = super().get_course(instance)
        data['department'] = (
            ProfileDepartmentSerializer(instance.department).data
            if instance.department_id
            else None
        )
        return data

    def get_teacher_assignments(self, instance):
        assignments = getattr(instance, 'profile_assignments', None)
        if assignments is None:
            assignments = instance.teacher_assignments.select_related(
                'doctor'
            ).prefetch_related('doctor__roles').order_by(
                'assignment_type', 'doctor__full_name'
            )
        return CourseAssignmentProfileSerializer(
            assignments, many=True, context=self.context
        ).data


class TrackCourseProfileSerializer(serializers.ModelSerializer):
    level = ProfileCourseLevelSerializer(read_only=True)
    responsible_doctor = serializers.SerializerMethodField()

    class Meta:
        model = Course
        fields = (
            'id',
            'code',
            'name',
            'level',
            'spec_state',
            'cycle_no',
            'responsible_doctor',
        )

    def get_responsible_doctor(self, course):
        assignments = getattr(course, 'profile_responsible_assignments', None)
        if assignments is None:
            assignment = course.teacher_assignments.filter(
                assignment_type=AssignmentType.RESPONSIBLE
            ).select_related('doctor').prefetch_related('doctor__roles').first()
        else:
            assignment = assignments[0] if assignments else None
        if assignment is None:
            return None
        return ProfileUserSerializer(
            assignment.doctor, context=self.context
        ).data


class TrackProfileSerializer(serializers.ModelSerializer):
    college = ProfileCollegeSerializer(read_only=True)
    department = ProfileDepartmentSerializer(read_only=True)
    reviewer = ProfileUserSerializer(read_only=True)
    courses = serializers.SerializerMethodField()

    class Meta:
        model = Track
        fields = ('id', 'name', 'college', 'department', 'reviewer', 'courses')

    def get_courses(self, track):
        courses = getattr(track, 'profile_courses', None)
        if courses is None:
            courses = track.courses.filter(
                deleted_at__isnull=True
            ).select_related('level').order_by('sort_order', 'code')
        return TrackCourseProfileSerializer(
            courses, many=True, context=self.context
        ).data


class ReviewerAssignmentCollegeSerializer(serializers.ModelSerializer):
    class Meta:
        model = College
        fields = ('id', 'name')


class ReviewerAssignmentTrackSerializer(serializers.ModelSerializer):
    college = ReviewerAssignmentCollegeSerializer(read_only=True)

    class Meta:
        model = Track
        fields = ('id', 'name', 'college')


class ReviewerAssignmentReviewerSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ('id', 'full_name', 'username')


class ReviewerAssignmentReadSerializer(serializers.ModelSerializer):
    id = serializers.UUIDField(source='pk', read_only=True)
    track = serializers.SerializerMethodField()
    reviewer = ReviewerAssignmentReviewerSerializer(read_only=True)

    class Meta:
        model = Track
        fields = ('id', 'track', 'reviewer')

    def get_track(self, instance):
        return ReviewerAssignmentTrackSerializer(instance).data


class ReviewerAssignmentWriteSerializer(serializers.Serializer):
    track = serializers.PrimaryKeyRelatedField(
        queryset=Track.objects.all(),
        required=False,
    )
    reviewer = serializers.PrimaryKeyRelatedField(queryset=User.objects.all())

    def validate_reviewer(self, reviewer):
        if not reviewer.is_active or reviewer.deleted_at is not None:
            raise serializers.ValidationError(
                'يجب اختيار حساب مراجع نشط وغير محذوف.'
            )
        if not reviewer.roles.filter(code='reviewer').exists():
            raise serializers.ValidationError(
                'يجب أن يحمل المستخدم دور المراجع الأكاديمي.'
            )
        return reviewer

    def validate(self, attrs):
        track = attrs.get(
            'track', self.instance if self.instance is not None else None
        )
        reviewer = attrs.get(
            'reviewer',
            self.instance.reviewer
            if self.instance is not None
            else None,
        )

        if track is None:
            raise serializers.ValidationError(
                {'track': 'المسار مطلوب لإسناد المراجع.'}
            )
        if reviewer is None:
            raise serializers.ValidationError(
                {'reviewer': 'المراجع مطلوب لإسناد المسار.'}
            )
        if track.college.deleted_at is not None:
            raise serializers.ValidationError(
                {'track': 'لا يمكن إسناد مراجع لمسار تابع لكلية محذوفة.'}
            )
        reviewer_college_id = AcademicProfile.objects.filter(
            user=reviewer
        ).values_list('college_id', flat=True).first()
        if reviewer_college_id != track.college_id:
            raise serializers.ValidationError(
                {'reviewer': 'يجب أن تتبع كلية المراجع كلية المسار نفسها.'}
            )
        is_moving_assignment = (
            self.instance is not None and track.pk != self.instance.pk
        )
        if (
            (self.instance is None or is_moving_assignment)
            and Track.objects.filter(pk=track.pk, reviewer__isnull=False).exists()
        ):
            raise serializers.ValidationError(
                {'track': 'المسار لديه مراجع مكلف بالفعل.'}
            )

        assigned_tracks = Track.objects.filter(reviewer=reviewer)
        if self.instance is not None:
            assigned_tracks = assigned_tracks.exclude(pk=self.instance.pk)
        if assigned_tracks.exists():
            raise serializers.ValidationError(
                {'reviewer': 'المراجع مكلف بمسار آخر بالفعل.'}
            )

        attrs['track'] = track
        attrs['reviewer'] = reviewer
        return attrs


class StudentOutcomeSerializer(serializers.ModelSerializer):
    college = serializers.UUIDField(source='college_id', read_only=True)

    class Meta:
        model = StudentOutcome
        fields = ('id', 'college', 'code', 'title', 'sort_order')
        read_only_fields = ('id', 'college')

    def validate_code(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError('رمز المخرج مطلوب.')
        college = self.context.get('college')
        if college is None and self.instance is not None:
            college = self.instance.college
        if college is not None:
            query = StudentOutcome.objects.filter(
                college=college,
                code=value,
                deleted_at__isnull=True,
            )
            if self.instance is not None:
                query = query.exclude(pk=self.instance.pk)
            if query.exists():
                raise serializers.ValidationError(
                    'رمز مخرج البرنامج مستخدم مسبقاً في هذه الكلية.'
                )
        return value

    def validate_title(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError('نص المخرج مطلوب.')
        return value
