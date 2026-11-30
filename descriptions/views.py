from django.db import IntegrityError, transaction
from django.db.models import Max
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import generics, status
from rest_framework.exceptions import APIException, PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import HasAnyRole, PasswordChangeNotRequired
from academics.models import Course, SpecState, StudentOutcome
from assignments.models import AssignmentType, CourseTeacher

from .models import (
    BloomLevel,
    BloomVerb,
    SpecOutcome,
    SpecSoLink,
    SpecSubmission,
    SpecSubmissionStatus,
)
from .serializers import (
    BloomLevelSerializer,
    BloomVerbSerializer,
    CourseSpecificationReadSerializer,
    SpecSubmissionDecisionReadSerializer,
    SpecSubmissionRejectSerializer,
    SpecSubmissionReadSerializer,
    SpecSubmissionWriteSerializer,
)


class SpecificationConflict(APIException):
    status_code = status.HTTP_409_CONFLICT
    default_detail = 'لا يمكن إرسال توصيف جديد في حالة المقرر الحالية.'
    default_code = 'specification_conflict'


class SubmissionDecisionConflict(APIException):
    status_code = status.HTTP_409_CONFLICT
    default_detail = 'اتُّخذ قرار على النسخة أو لم تعد هي النسخة الحالية.'
    default_code = 'submission_decision_conflict'


class CourseSpecificationAccessMixin:
    def get_course(self, request, course_id):
        course = get_object_or_404(
            Course.objects.select_related(
                'college',
                'track',
                'level',
                'prerequisite',
                'current_submission',
                'accepted_submission',
            ).filter(deleted_at__isnull=True),
            pk=course_id,
        )
        user = request.user
        roles = set(user.roles.values_list('code', flat=True))
        if roles.intersection({'admin', 'description_manager'}):
            return course

        if (
            'doctor' in roles
            and CourseTeacher.objects.filter(
                course=course,
                doctor=user,
                assignment_type__in=(
                    AssignmentType.RESPONSIBLE,
                    AssignmentType.VIEWER,
                ),
            ).exists()
        ):
            return course

        if 'reviewer' in roles and course.track.reviewer_id == user.pk:
            return course

        raise PermissionDenied('لا يمكنك الوصول إلى توصيف هذا المقرر.')

    def require_responsible_doctor(self, course):
        user = self.request.user
        if not user.roles.filter(code='doctor').exists():
            raise PermissionDenied('يجب أن تحمل دور الدكتور لإرسال التوصيف.')
        assignment = CourseTeacher.objects.filter(
            course=course,
            doctor=user,
        ).values_list('assignment_type', flat=True).first()
        if assignment == AssignmentType.VIEWER:
            raise PermissionDenied('تكليفك يسمح بالاطلاع فقط.')
        if assignment != AssignmentType.RESPONSIBLE:
            raise PermissionDenied(
                'يجب أن تكون الدكتور المسؤول عن المقرر لإرسال التوصيف.'
            )


class BloomLevelListView(generics.ListAPIView):
    queryset = BloomLevel.objects.all().order_by('level')
    serializer_class = BloomLevelSerializer
    permission_classes = (IsAuthenticated, HasAnyRole)
    required_roles = ('admin', 'doctor', 'reviewer', 'description_manager')


class BloomVerbListView(generics.ListAPIView):
    serializer_class = BloomVerbSerializer
    permission_classes = (IsAuthenticated, HasAnyRole)
    required_roles = ('admin', 'doctor', 'reviewer', 'description_manager')

    def get_queryset(self):
        queryset = BloomVerb.objects.filter(is_active=True).select_related(
            'level'
        ).order_by('level__level', 'verb')
        level = self.request.query_params.get('level')
        if level is not None:
            try:
                level_id = int(level)
            except ValueError as exc:
                raise ValidationError(
                    {'level': 'أدخل رقم مستوى بلوم صحيحاً.'}
                ) from exc
            queryset = queryset.filter(level_id=level_id)
        return queryset


class CourseSpecificationView(
    CourseSpecificationAccessMixin,
    APIView,
):
    permission_classes = (IsAuthenticated, PasswordChangeNotRequired)

    def get(self, request, course_id):
        course = self.get_course(request, course_id)
        data = CourseSpecificationReadSerializer(course).data
        return Response(data)

    def post(self, request, course_id):
        course = get_object_or_404(
            Course.objects.select_related('track').filter(deleted_at__isnull=True),
            pk=course_id,
        )
        self.require_responsible_doctor(course)

        serializer = SpecSubmissionWriteSerializer(
            data=request.data,
            context={'course': course},
        )
        serializer.is_valid(raise_exception=True)

        try:
            with transaction.atomic():
                course = get_object_or_404(
                    Course.objects.select_for_update().select_related('track'),
                    pk=course_id,
                    deleted_at__isnull=True,
                )
                self.require_responsible_doctor(course)
                cycle_no, attempt_no = self.next_version(course)

                active_outcomes = list(
                    StudentOutcome.objects.select_for_update().filter(
                        college_id=course.college_id,
                        deleted_at__isnull=True,
                    ).order_by('sort_order', 'code')
                )
                submitted_links = serializer.validated_data['program_outcomes']
                submitted_ids = {item['outcome'] for item in submitted_links}
                active_ids = {outcome.pk for outcome in active_outcomes}
                if submitted_ids != active_ids:
                    raise ValidationError(
                        'تغيرت مخرجات البرنامج الفعالة؛ أعد تحميل القائمة ثم أرسلها مجدداً.'
                    )

                values = serializer.validated_data
                submission = SpecSubmission.objects.create(
                    course=course,
                    cycle_no=cycle_no,
                    attempt_no=attempt_no,
                    author=request.user,
                    knowledge_measure=values['knowledge_measure'],
                    skill_measure=values['skill_measure'],
                    competency_measure=values['competency_measure'],
                    teaching_method=values['teaching_method'],
                    exam_template=values['exam_template'],
                )

                for outcome in values['outcomes']:
                    SpecOutcome.objects.create(
                        submission=submission,
                        category=outcome['category'],
                        position=outcome['position'],
                        text=outcome['text'],
                        bloom_verb=outcome.get('bloom_verb'),
                    )

                outcome_by_id = {outcome.pk: outcome for outcome in active_outcomes}
                for link in submitted_links:
                    SpecSoLink.objects.create(
                        submission=submission,
                        outcome=outcome_by_id[link['outcome']],
                        linked=link['linked'],
                    )

                course.current_submission = submission
                course.cycle_no = cycle_no
                course.spec_state = SpecState.PENDING
                course.save(update_fields=(
                    'current_submission',
                    'cycle_no',
                    'spec_state',
                ))
        except IntegrityError as exc:
            raise SpecificationConflict() from exc

        return Response(
            SpecSubmissionReadSerializer(submission).data,
            status=status.HTTP_201_CREATED,
        )

    @staticmethod
    def next_version(course):
        current = course.current_submission
        if course.spec_state == SpecState.NOT_SUBMITTED and current is None:
            if course.spec_submissions.exists():
                raise SpecificationConflict()
            return max(course.cycle_no, 0) + 1, 1

        if (
            course.spec_state == SpecState.REJECTED
            and current is not None
            and current.status == SpecSubmissionStatus.REJECTED
            and current.cycle_no == course.cycle_no
        ):
            last_attempt = SpecSubmission.objects.filter(
                course=course,
                cycle_no=course.cycle_no,
            ).aggregate(last_attempt=Max('attempt_no'))['last_attempt']
            return course.cycle_no, (last_attempt or current.attempt_no) + 1

        if (
            course.spec_state == SpecState.REOPENED
            and current is not None
        ):
            if (
                current.status == SpecSubmissionStatus.REJECTED
                and current.cycle_no == course.cycle_no
            ):
                last_attempt = SpecSubmission.objects.filter(
                    course=course,
                    cycle_no=course.cycle_no,
                ).aggregate(last_attempt=Max('attempt_no'))['last_attempt']
                return course.cycle_no, (last_attempt or current.attempt_no) + 1
            if (
                current.status == SpecSubmissionStatus.ACCEPTED
                and course.accepted_submission_id == current.pk
            ):
                return max(course.cycle_no, current.cycle_no) + 1, 1

        raise SpecificationConflict()


class ReopenCourseSpecificationView(APIView):
    permission_classes = (IsAuthenticated, HasAnyRole)
    required_roles = ('admin',)

    def post(self, request, course_id):
        with transaction.atomic():
            course = get_object_or_404(
                Course.objects.select_for_update().filter(
                    deleted_at__isnull=True
                ),
                pk=course_id,
            )
            accepted_submission = None
            if course.accepted_submission_id is not None:
                accepted_submission = SpecSubmission.objects.select_for_update().filter(
                    pk=course.accepted_submission_id,
                    course_id=course.pk,
                    status=SpecSubmissionStatus.ACCEPTED,
                ).first()
            if (
                course.spec_state != SpecState.ACCEPTED
                or accepted_submission is None
                or course.current_submission_id != accepted_submission.pk
            ):
                raise SpecificationConflict()

            course.spec_state = SpecState.REOPENED
            course.save(update_fields=('spec_state',))

        return Response(
            {
                'course': str(course.pk),
                'spec_state': course.spec_state,
                'cycle_no': course.cycle_no,
                'accepted_submission': str(accepted_submission.pk),
            },
            status=status.HTTP_200_OK,
        )


class SubmissionDecisionView(APIView):
    permission_classes = (IsAuthenticated, HasAnyRole)
    required_roles = ('reviewer',)
    decision_status = None

    def post(self, request, submission_id):
        review_note = ''
        if self.decision_status == SpecSubmissionStatus.REJECTED:
            serializer = SpecSubmissionRejectSerializer(data=request.data)
            serializer.is_valid(raise_exception=True)
            review_note = serializer.validated_data['review_note']
        submission_ref = get_object_or_404(
            SpecSubmission.objects.only('course_id'),
            pk=submission_id,
        )

        with transaction.atomic():
            course = get_object_or_404(
                Course.objects.select_for_update().select_related('track').filter(
                    deleted_at__isnull=True
                ),
                pk=submission_ref.course_id,
            )
            submission = get_object_or_404(
                SpecSubmission.objects.select_for_update(),
                pk=submission_id,
                course_id=course.pk,
            )

            if course.track.reviewer_id != request.user.pk:
                raise PermissionDenied(
                    'لا يمكنك مراجعة توصيف مقرر غير مسند إلى مسارك.'
                )
            if (
                course.current_submission_id != submission.pk
                or course.spec_state != SpecState.PENDING
                or submission.status != SpecSubmissionStatus.SUBMITTED
            ):
                raise SubmissionDecisionConflict()

            submission.status = self.decision_status
            submission.decided_by = request.user
            submission.decided_at = timezone.now()
            update_fields = ['status', 'decided_by', 'decided_at']
            if self.decision_status == SpecSubmissionStatus.REJECTED:
                submission.review_note = review_note
                update_fields.append('review_note')
            submission.save(update_fields=update_fields)

            course.spec_state = (
                SpecState.ACCEPTED
                if self.decision_status == SpecSubmissionStatus.ACCEPTED
                else SpecState.REJECTED
            )
            course_fields = ['spec_state']
            if self.decision_status == SpecSubmissionStatus.ACCEPTED:
                course.accepted_submission = submission
                course_fields.append('accepted_submission')
            course.save(update_fields=course_fields)

        return Response(
            SpecSubmissionDecisionReadSerializer(submission).data,
            status=status.HTTP_200_OK,
        )

class AcceptSubmissionView(SubmissionDecisionView):
    decision_status = SpecSubmissionStatus.ACCEPTED


class RejectSubmissionView(SubmissionDecisionView):
    decision_status = SpecSubmissionStatus.REJECTED
