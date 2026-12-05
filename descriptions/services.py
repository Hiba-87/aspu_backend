from django.core.exceptions import ValidationError
from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework.exceptions import APIException, PermissionDenied

from academics.models import Course, SpecState

from .models import SpecSubmission, SpecSubmissionStatus
from .workflow_context import _allow_submission_workflow_write


class SubmissionDecisionConflict(APIException):
    status_code = 409
    default_detail = 'اتُّخذ قرار على النسخة أو لم تعد هي النسخة الحالية.'
    default_code = 'submission_decision_conflict'


def record_submission_decision(
    *, submission_id, decision, reviewer, review_note=''
):
    """Apply one valid reviewer decision and synchronize the Course state."""
    if not reviewer.roles.filter(code='reviewer').exists():
        raise PermissionDenied('يجب أن يحمل صاحب القرار دور المراجع.')
    if decision not in (
        SpecSubmissionStatus.ACCEPTED,
        SpecSubmissionStatus.REJECTED,
    ):
        raise ValidationError('قرار المراجع غير مدعوم.')
    if decision == SpecSubmissionStatus.REJECTED and not review_note.strip():
        raise ValidationError('يجب إدخال ملاحظة عند رفض نسخة التوصيف.')

    from django.utils import timezone

    submission_ref = get_object_or_404(
        SpecSubmission.objects.only('course_id'), pk=submission_id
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
        if course.track.reviewer_id != reviewer.pk:
            raise PermissionDenied(
                'لا يمكنك مراجعة توصيف مقرر غير مسند إلى مسارك.'
            )
        if (
            course.current_submission_id != submission.pk
            or course.spec_state != SpecState.PENDING
            or submission.status != SpecSubmissionStatus.SUBMITTED
        ):
            raise SubmissionDecisionConflict()

        submission.status = decision
        submission.decided_by = reviewer
        submission.decided_at = timezone.now()
        submission.review_note = (
            review_note if decision == SpecSubmissionStatus.REJECTED else ''
        )
        with _allow_submission_workflow_write():
            submission.save(update_fields=(
                'status',
                'decided_by',
                'decided_at',
                'review_note',
            ))

        course.spec_state = (
            SpecState.ACCEPTED
            if decision == SpecSubmissionStatus.ACCEPTED
            else SpecState.REJECTED
        )
        course_fields = ['spec_state']
        if decision == SpecSubmissionStatus.ACCEPTED:
            course.accepted_submission = submission
            course_fields.append('accepted_submission')
        course.save(update_fields=course_fields)
    return submission
