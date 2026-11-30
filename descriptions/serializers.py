from django.db.models import Prefetch
from rest_framework import serializers

from academics.models import StudentOutcome

from .models import (
    BloomLevel,
    BloomVerb,
    SpecOutcome,
    SpecOutcomeCategory,
    SpecSoLink,
    SpecSubmission,
)


class StrictSerializerMixin:
    def to_internal_value(self, data):
        if isinstance(data, dict):
            unknown_fields = set(data) - set(self.fields)
            if unknown_fields:
                raise serializers.ValidationError({
                    field: 'هذا الحقل غير مسموح به.'
                    for field in sorted(unknown_fields)
                })
        return super().to_internal_value(data)


class BloomLevelSerializer(serializers.ModelSerializer):
    class Meta:
        model = BloomLevel
        fields = ('level', 'name_ar', 'name_en')


class BloomVerbSerializer(serializers.ModelSerializer):
    level = BloomLevelSerializer(read_only=True)

    class Meta:
        model = BloomVerb
        fields = ('id', 'verb', 'level')


class SpecOutcomeWriteSerializer(StrictSerializerMixin, serializers.Serializer):
    category = serializers.ChoiceField(choices=SpecOutcomeCategory.choices)
    position = serializers.IntegerField(min_value=1)
    text = serializers.CharField(allow_blank=False, trim_whitespace=True)
    bloom_verb = serializers.PrimaryKeyRelatedField(
        queryset=BloomVerb.objects.filter(is_active=True),
        required=False,
        allow_null=True,
    )

    def validate(self, attrs):
        category = attrs['category']
        bloom_verb = attrs.get('bloom_verb')
        if category == SpecOutcomeCategory.KNOWLEDGE and bloom_verb is None:
            raise serializers.ValidationError({
                'bloom_verb': 'يجب اختيار فعل بلوم لمخرج المعرفة.'
            })
        if (
            category in (SpecOutcomeCategory.SKILL, SpecOutcomeCategory.COMPETENCY)
            and bloom_verb is not None
        ):
            raise serializers.ValidationError({
                'bloom_verb': 'لا يُستخدم فعل بلوم لمخرج المهارة أو الكفاية.'
            })
        return attrs


class SpecSoLinkWriteSerializer(StrictSerializerMixin, serializers.Serializer):
    outcome = serializers.UUIDField()
    linked = serializers.BooleanField()


class SpecSubmissionWriteSerializer(StrictSerializerMixin, serializers.Serializer):
    knowledge_measure = serializers.CharField(allow_blank=False, trim_whitespace=True)
    skill_measure = serializers.CharField(allow_blank=False, trim_whitespace=True)
    competency_measure = serializers.CharField(allow_blank=False, trim_whitespace=True)
    teaching_method = serializers.CharField(allow_blank=False, trim_whitespace=True)
    exam_template = serializers.CharField(allow_blank=False, trim_whitespace=True)
    outcomes = SpecOutcomeWriteSerializer(many=True, allow_empty=False)
    program_outcomes = SpecSoLinkWriteSerializer(many=True)

    def validate(self, attrs):
        course = self.context['course']
        categories = {outcome['category'] for outcome in attrs['outcomes']}
        missing_categories = set(SpecOutcomeCategory.values) - categories
        if missing_categories:
            raise serializers.ValidationError({
                'outcomes': (
                    'يجب إرسال مخرج واحد على الأقل لكل فئة: المعرفة والمهارة والكفايات.'
                )
            })

        outcome_positions = set()
        for outcome in attrs['outcomes']:
            key = (outcome['category'], outcome['position'])
            if key in outcome_positions:
                raise serializers.ValidationError({
                    'outcomes': 'يجب ألا يتكرر ترتيب المخرج ضمن الفئة نفسها.'
                })
            outcome_positions.add(key)

        program_outcomes = attrs['program_outcomes']
        submitted_ids = [item['outcome'] for item in program_outcomes]
        if len(submitted_ids) != len(set(submitted_ids)):
            raise serializers.ValidationError({
                'program_outcomes': 'لا يمكن تكرار مخرج البرنامج.'
            })

        active_ids = set(StudentOutcome.objects.filter(
            college_id=course.college_id,
            deleted_at__isnull=True,
        ).values_list('pk', flat=True))
        submitted_id_set = set(submitted_ids)
        if submitted_id_set - active_ids:
            raise serializers.ValidationError({
                'program_outcomes': (
                    'تتضمن القائمة مخرجاً غير فعال أو تابعاً لكلية أخرى.'
                )
            })
        if active_ids - submitted_id_set:
            raise serializers.ValidationError({
                'program_outcomes': 'يجب إرسال قيمة linked لكل مخرج برنامج فعال.'
            })
        return attrs


class SpecSubmissionRejectSerializer(
    StrictSerializerMixin,
    serializers.Serializer,
):
    review_note = serializers.CharField(
        allow_blank=False,
        trim_whitespace=True,
    )


class SpecSubmissionDecisionReadSerializer(serializers.ModelSerializer):
    class Meta:
        model = SpecSubmission
        fields = (
            'id',
            'course',
            'cycle_no',
            'attempt_no',
            'status',
            'decided_by',
            'decided_at',
            'review_note',
        )
        read_only_fields = fields


class SpecOutcomeReadSerializer(serializers.ModelSerializer):
    bloom_verb = BloomVerbSerializer(read_only=True)

    class Meta:
        model = SpecOutcome
        fields = ('id', 'category', 'position', 'text', 'bloom_verb')


class SpecSoLinkReadSerializer(serializers.ModelSerializer):
    outcome = serializers.UUIDField(source='outcome_id', read_only=True)

    class Meta:
        model = SpecSoLink
        fields = ('outcome', 'so_code', 'so_title', 'linked')


def submission_read_queryset(queryset):
    return queryset.select_related('author').prefetch_related(
        Prefetch(
            'outcomes',
            queryset=SpecOutcome.objects.select_related(
                'bloom_verb__level'
            ).order_by('category', 'position'),
            to_attr='read_outcomes',
        ),
        Prefetch(
            'so_links',
            queryset=SpecSoLink.objects.select_related(
                'outcome'
            ).order_by('outcome__sort_order', 'so_code'),
            to_attr='read_program_outcomes',
        ),
    )


class SpecSubmissionReadSerializer(serializers.ModelSerializer):
    outcomes = serializers.SerializerMethodField()
    program_outcomes = serializers.SerializerMethodField()

    class Meta:
        model = SpecSubmission
        fields = (
            'id',
            'cycle_no',
            'attempt_no',
            'status',
            'author',
            'review_note',
            'knowledge_measure',
            'skill_measure',
            'competency_measure',
            'teaching_method',
            'exam_template',
            'created_at',
            'outcomes',
            'program_outcomes',
        )

    def get_outcomes(self, instance):
        outcomes = getattr(instance, 'read_outcomes', None)
        if outcomes is None:
            outcomes = instance.outcomes.select_related(
                'bloom_verb__level'
            ).order_by('category', 'position')
        return SpecOutcomeReadSerializer(outcomes, many=True).data

    def get_program_outcomes(self, instance):
        links = getattr(instance, 'read_program_outcomes', None)
        if links is None:
            links = instance.so_links.select_related('outcome').order_by(
                'outcome__sort_order', 'so_code'
            )
        return SpecSoLinkReadSerializer(links, many=True).data


class CourseSpecificationReadSerializer(serializers.Serializer):
    course = serializers.SerializerMethodField()
    spec_state = serializers.CharField()
    cycle_no = serializers.IntegerField()
    current_submission = SpecSubmissionReadSerializer(read_only=True)
    accepted_submission = SpecSubmissionReadSerializer(read_only=True)
    submission_history = serializers.SerializerMethodField()
    program_outcomes = serializers.SerializerMethodField()

    def get_course(self, instance):
        return {
            'id': str(instance.pk),
            'code': instance.code,
            'name': instance.name,
            'college': {
                'id': str(instance.college_id),
                'name': instance.college.name,
            },
            'track': {
                'id': str(instance.track_id),
                'name': instance.track.name,
            },
            'level': {
                'id': str(instance.level_id),
                'name': instance.level.name,
            },
            'prerequisite': (
                {
                    'id': str(instance.prerequisite_id),
                    'code': instance.prerequisite.code,
                    'name': instance.prerequisite.name,
                }
                if instance.prerequisite_id
                else None
            ),
            'theory_hours': str(instance.theory_hours),
            'practical_hours': str(instance.practical_hours),
            'credit_hours': str(instance.credit_hours),
        }

    def get_submission_history(self, instance):
        submissions = getattr(instance, 'profile_submissions', None)
        if submissions is None:
            submissions = submission_read_queryset(
                instance.spec_submissions.all().order_by(
                    'cycle_no', 'attempt_no'
                )
            )
        return SpecSubmissionReadSerializer(submissions, many=True).data

    def get_program_outcomes(self, instance):
        current_submission = instance.current_submission
        if current_submission is not None:
            links = getattr(
                current_submission, 'read_program_outcomes', None
            )
            if links is None:
                links = current_submission.so_links.select_related(
                    'outcome'
                ).order_by('outcome__sort_order', 'so_code')
            return SpecSoLinkReadSerializer(links, many=True).data

        outcomes = StudentOutcome.objects.filter(
            college_id=instance.college_id,
            deleted_at__isnull=True,
        ).order_by('sort_order', 'code')
        return [
            {
                'outcome': str(outcome.pk),
                'so_code': outcome.code,
                'so_title': outcome.title,
                'linked': None,
            }
            for outcome in outcomes
        ]
