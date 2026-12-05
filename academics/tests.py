from decimal import Decimal

from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APITestCase
from rest_framework_simplejwt.tokens import RefreshToken

from accounts.models import AcademicProfile, CustomUser, Role
from assignments.models import AssignmentType, CourseTeacher
from descriptions.models import SpecSubmission, SpecSubmissionStatus
from descriptions.services import record_submission_decision
from descriptions.workflow_context import _allow_submission_workflow_write

from .models import (
    College,
    Course,
    CourseLevel,
    Department,
    SpecState,
    StudentOutcome,
    Track,
)


class CollegeListCreateAPITests(APITestCase):
    def setUp(self):
        self.url = reverse('academics:college-list-create')
        self.admin_role = Role.objects.get(code='admin')

    def authenticate_as(self, role_codes, must_change_password=False):
        user = CustomUser.objects.create_user(
            username=f'user-{CustomUser.objects.count()}',
            password='test-password',
            full_name='مستخدم الاختبار',
            must_change_password=must_change_password,
        )
        roles = Role.objects.filter(code__in=role_codes)
        user.roles.add(*roles)
        refresh = RefreshToken.for_user(user)
        self.client.credentials(
            HTTP_AUTHORIZATION=f'Bearer {refresh.access_token}'
        )
        return user

    def test_admin_can_create_college_and_list_only_active_colleges(self):
        self.authenticate_as(['admin'])
        deleted_college = College.objects.create(name='كلية محذوفة')
        deleted_college.deleted_at = timezone.now()
        deleted_college.save(update_fields=['deleted_at'])

        create_response = self.client.post(
            self.url, {'name': 'كلية العلوم'}, format='json'
        )
        self.assertEqual(create_response.status_code, 201, create_response.data)
        self.assertEqual(create_response.data['name'], 'كلية العلوم')
        self.assertIn('id', create_response.data)

        list_response = self.client.get(self.url)
        self.assertEqual(list_response.status_code, 200, list_response.data)
        self.assertEqual(
            [college['name'] for college in list_response.data],
            ['كلية العلوم'],
        )

    def test_duplicate_name_is_rejected(self):
        self.authenticate_as(['admin'])
        College.objects.create(name='كلية الطب')

        response = self.client.post(
            self.url, {'name': 'كلية الطب'}, format='json'
        )

        self.assertEqual(response.status_code, 400, response.data)
        self.assertEqual(College.objects.filter(name='كلية الطب').count(), 1)

    def test_deleted_college_name_cannot_be_reused_due_to_database_uniqueness(self):
        self.authenticate_as(['admin'])
        deleted_college = College.objects.create(name='كلية قديمة')
        deleted_college.deleted_at = timezone.now()
        deleted_college.save(update_fields=['deleted_at'])

        response = self.client.post(
            self.url, {'name': 'كلية قديمة'}, format='json'
        )

        self.assertEqual(response.status_code, 400, response.data)
        self.assertEqual(College.objects.filter(name='كلية قديمة').count(), 1)

    def test_invalid_empty_college_name_is_rejected(self):
        self.authenticate_as(['admin'])

        response = self.client.post(self.url, {'name': '  '}, format='json')

        self.assertEqual(response.status_code, 400, response.data)
        self.assertEqual(College.objects.count(), 0)

    def test_non_admin_and_unauthenticated_users_are_forbidden(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 401)

        self.authenticate_as(['doctor'])
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 403)

        response = self.client.post(
            self.url, {'name': 'كلية غير مصرح بها'}, format='json'
        )
        self.assertEqual(response.status_code, 403)
        self.assertFalse(College.objects.filter(name='كلية غير مصرح بها').exists())

    def test_admin_with_password_change_pending_cannot_manage_colleges(self):
        admin = self.authenticate_as(['admin'], must_change_password=True)

        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 403, response.data)
        create_response = self.client.post(
            self.url, {'name': 'كلية مرفوضة'}, format='json'
        )
        self.assertEqual(create_response.status_code, 403, create_response.data)
        self.assertFalse(College.objects.filter(name='كلية مرفوضة').exists())
        admin.refresh_from_db()
        self.assertTrue(admin.must_change_password)
        self.assertTrue(admin.check_password('test-password'))


class CourseAPITests(APITestCase):
    def setUp(self):
        self.list_url = reverse('academics:course-list-create')
        self.college = College.objects.create(name='كلية المقررات')
        self.other_college = College.objects.create(name='كلية أخرى')
        self.level = CourseLevel.objects.create(name='مستوى الاختبار', sort_order=1)
        self.track = Track.objects.create(
            name='مسار الاختبار', college=self.college
        )
        self.other_track = Track.objects.create(
            name='المسار الآخر', college=self.other_college
        )

    def authenticate_as(self, role_codes, must_change_password=False):
        user = CustomUser.objects.create_user(
            username=f'course-user-{CustomUser.objects.count()}',
            password='test-password',
            full_name='مستخدم المقررات',
            must_change_password=must_change_password,
        )
        for code in role_codes:
            Role.objects.get_or_create(code=code, defaults={'name': code})
        user.roles.add(*Role.objects.filter(code__in=role_codes))
        self.client.force_authenticate(user=user)
        return user

    def course_payload(self, **overrides):
        payload = {
            'code': 'CS101',
            'name': 'مقدمة في الحوسبة',
            'prerequisite': None,
            'level': str(self.level.pk),
            'college': str(self.college.pk),
            'theory_hours': '2.5',
            'practical_hours': '1.5',
            'track': str(self.track.pk),
        }
        payload.update(overrides)
        return payload

    def create_course(self, **overrides):
        values = {
            'code': 'CS101',
            'name': 'مقدمة في الحوسبة',
            'college': self.college,
            'track': self.track,
            'level': self.level,
            'theory_hours': '2.5',
            'practical_hours': '1.5',
        }
        values.update(overrides)
        return Course.objects.create(**values)

    def test_admin_can_create_course_and_credit_hours_are_generated(self):
        self.authenticate_as(['admin'])

        response = self.client.post(
            self.list_url, self.course_payload(), format='json'
        )

        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data['credit_hours'], '3.25')
        self.assertEqual(
            list(response.data)[:8],
            [
                'code',
                'name',
                'prerequisite',
                'level',
                'college',
                'theory_hours',
                'practical_hours',
                'credit_hours',
            ],
        )
        course = Course.objects.get(code='CS101')
        self.assertEqual(str(course.credit_hours), '3.25')


    def test_list_filters_by_college_and_excludes_soft_deleted_courses(self):
        self.authenticate_as(['admin'])
        active = self.create_course()
        other = self.create_course(
            code='CS201',
            college=self.other_college,
            track=self.other_track,
        )
        deleted = self.create_course(code='CS301')
        deleted.deleted_at = timezone.now()
        deleted.save(update_fields=('deleted_at',))

        response = self.client.get(
            self.list_url, {'college': str(self.college.pk)}
        )

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual([item['id'] for item in response.data], [str(active.pk)])
        self.assertNotIn(str(other.pk), [item['id'] for item in response.data])
        self.assertNotIn(str(deleted.pk), [item['id'] for item in response.data])

    def test_invalid_college_filter_is_rejected(self):
        self.authenticate_as(['admin'])

        response = self.client.get(self.list_url, {'college': 'not-a-uuid'})

        self.assertEqual(response.status_code, 400, response.data)

    def test_admin_can_patch_course_and_generated_hours_update(self):
        self.authenticate_as(['admin'])
        course = self.create_course()
        url = reverse('academics:course-detail', args=[course.pk])

        response = self.client.patch(
            url,
            {'name': 'اسم محدث', 'theory_hours': '3.5'},
            format='json',
        )

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['name'], 'اسم محدث')
        self.assertEqual(response.data['credit_hours'], '4.25')
        course.refresh_from_db()
        self.assertEqual(course.theory_hours, Decimal('3.5'))
        self.assertEqual(course.credit_hours, Decimal('4.25'))

    def test_admin_course_profile_includes_academics_assignments_and_history(self):
        admin = self.authenticate_as(['admin'])
        department = Department.objects.create(
            name='قسم ملف المقرر', college=self.college
        )
        self.track.department = department
        self.track.save(update_fields=('department',))
        doctor_role, _ = Role.objects.get_or_create(
            code='doctor', defaults={'name': 'دكتور'}
        )
        responsible = CustomUser.objects.create_user(
            username='course-profile-responsible',
            password='test-password',
            full_name='الدكتور المسؤول',
        )
        responsible.roles.add(doctor_role)
        viewer = CustomUser.objects.create_user(
            username='course-profile-viewer',
            password='test-password',
            full_name='الدكتور المشاهد',
        )
        viewer.roles.add(doctor_role)
        prerequisite = self.create_course(
            code='CS090',
            name='المتطلب السابق',
            department=department,
        )
        course = self.create_course(
            code='CS101',
            name='مقرر البروفايل',
            department=department,
            prerequisite=prerequisite,
        )
        CourseTeacher.objects.create(
            course=course,
            doctor=responsible,
            assignment_type=AssignmentType.RESPONSIBLE,
            assigned_by=admin,
        )
        CourseTeacher.objects.create(
            course=course,
            doctor=viewer,
            assignment_type=AssignmentType.VIEWER,
            assigned_by=admin,
        )
        reviewer_role, _ = Role.objects.get_or_create(
            code='reviewer', defaults={'name': 'مراجع'}
        )
        reviewer = CustomUser.objects.create_user(
            username='course-profile-reviewer',
            password='test-password',
            full_name='المراجع',
        )
        reviewer.roles.add(reviewer_role)
        self.track.reviewer = reviewer
        self.track.save(update_fields=('reviewer',))

        with _allow_submission_workflow_write():
            accepted = SpecSubmission.objects.create(
                course=course,
                cycle_no=1,
                attempt_no=1,
                author=responsible,
                knowledge_measure='اختبار المعرفة',
                skill_measure='اختبار المهارة',
                competency_measure='تقييم الكفاية',
                teaching_method='طريقة التدريس',
                exam_template='قالب الامتحان',
            )
        course.current_submission = accepted
        course.spec_state = SpecState.PENDING
        course.cycle_no = 1
        course.save(update_fields=('current_submission', 'spec_state', 'cycle_no'))
        record_submission_decision(
            submission_id=accepted.pk,
            decision=SpecSubmissionStatus.ACCEPTED,
            reviewer=reviewer,
        )
        with _allow_submission_workflow_write():
            current = SpecSubmission.objects.create(
                course=course,
                cycle_no=2,
                attempt_no=1,
                author=responsible,
                knowledge_measure='قياس معرفة محدث',
                skill_measure='قياس مهارة محدث',
                competency_measure='قياس كفاية محدث',
                teaching_method='طريقة تدريس محدثة',
                exam_template='قالب محدث',
            )
        course.current_submission = current
        course.spec_state = SpecState.PENDING
        course.cycle_no = 2
        course.save(
            update_fields=(
                'current_submission',
                'spec_state',
                'cycle_no',
            )
        )
        record_submission_decision(
            submission_id=current.pk,
            decision=SpecSubmissionStatus.REJECTED,
            reviewer=reviewer,
            review_note='توضيح مطلوب',
        )

        response = self.client.get(
            reverse('academics:course-detail', args=[course.pk])
        )

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['course']['id'], str(course.pk))
        self.assertEqual(response.data['course']['college']['name'], self.college.name)
        self.assertEqual(response.data['course']['track']['name'], self.track.name)
        self.assertEqual(
            response.data['course']['department']['name'], department.name
        )
        self.assertEqual(
            response.data['course']['prerequisite']['id'],
            str(prerequisite.pk),
        )
        self.assertEqual(response.data['spec_state'], SpecState.REJECTED)
        self.assertEqual(response.data['cycle_no'], 2)
        self.assertEqual(response.data['current_submission']['id'], str(current.pk))
        self.assertEqual(response.data['current_submission']['review_note'], 'توضيح مطلوب')
        self.assertEqual(
            response.data['accepted_submission']['id'], str(accepted.pk)
        )
        self.assertEqual(
            {item['assignment_type'] for item in response.data['teacher_assignments']},
            {AssignmentType.RESPONSIBLE, AssignmentType.VIEWER},
        )
        self.assertEqual(len(response.data['submission_history']), 2)

    def test_admin_can_soft_delete_course(self):
        self.authenticate_as(['admin'])
        course = self.create_course()
        url = reverse('academics:course-detail', args=[course.pk])

        response = self.client.delete(url)

        self.assertEqual(response.status_code, 204)
        course.refresh_from_db()
        self.assertIsNotNone(course.deleted_at)
        self.assertFalse(
            Course.objects.filter(pk=course.pk, deleted_at__isnull=True).exists()
        )
        self.assertEqual(self.client.get(self.list_url).data, [])

    def test_invalid_course_data_is_rejected(self):
        self.authenticate_as(['admin'])
        self.create_course()

        duplicate = self.client.post(
            self.list_url, self.course_payload(), format='json'
        )
        self.assertEqual(duplicate.status_code, 400, duplicate.data)

        wrong_track = self.course_payload(
            code='CS102',
            college=str(self.college.pk),
            track=str(self.other_track.pk),
        )
        mismatch_response = self.client.post(
            self.list_url, wrong_track, format='json'
        )
        self.assertEqual(mismatch_response.status_code, 400, mismatch_response.data)

        negative_hours = self.client.post(
            self.list_url,
            self.course_payload(code='CS103', theory_hours='-1.0'),
            format='json',
        )
        self.assertEqual(negative_hours.status_code, 400, negative_hours.data)

    def test_create_course_with_same_college_prerequisite_succeeds(self):
        self.authenticate_as(['admin'])
        prerequisite = self.create_course(code='CS090', name='المتطلب')

        response = self.client.post(
            self.list_url,
            self.course_payload(
                code='CS102',
                prerequisite=str(prerequisite.pk),
            ),
            format='json',
        )

        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(
            str(response.data['prerequisite']), str(prerequisite.pk)
        )

    def test_create_course_with_cross_college_prerequisite_is_rejected(self):
        self.authenticate_as(['admin'])
        prerequisite = self.create_course(
            code='CS090',
            name='متطلب من كلية أخرى',
            college=self.other_college,
            track=self.other_track,
        )

        response = self.client.post(
            self.list_url,
            self.course_payload(
                code='CS102',
                prerequisite=str(prerequisite.pk),
            ),
            format='json',
        )

        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn('prerequisite', response.data)

    def test_course_update_rejects_cross_college_prerequisite(self):
        self.authenticate_as(['admin'])
        course = self.create_course()
        prerequisite = self.create_course(
            code='CS090',
            name='متطلب من كلية أخرى',
            college=self.other_college,
            track=self.other_track,
        )
        url = reverse('academics:course-detail', args=[course.pk])

        response = self.client.patch(
            url,
            {'prerequisite': str(prerequisite.pk)},
            format='json',
        )

        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn('prerequisite', response.data)

    def test_changing_course_college_rejects_existing_prerequisite_from_old_college(self):
        self.authenticate_as(['admin'])
        prerequisite = self.create_course(code='CS090', name='المتطلب')
        course = self.create_course(
            code='CS101',
            name='مقرر تابع',
            prerequisite=prerequisite,
        )
        url = reverse('academics:course-detail', args=[course.pk])

        response = self.client.patch(
            url,
            {
                'college': str(self.other_college.pk),
                'track': str(self.other_track.pk),
            },
            format='json',
        )

        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn('prerequisite', response.data)

    def test_course_can_be_created_without_optional_prerequisite(self):
        self.authenticate_as(['admin'])

        response = self.client.post(
            self.list_url,
            self.course_payload(prerequisite=None),
            format='json',
        )

        self.assertEqual(response.status_code, 201, response.data)
        self.assertIsNone(response.data['prerequisite'])

    def test_course_cannot_be_its_own_prerequisite(self):
        self.authenticate_as(['admin'])
        course = self.create_course()
        url = reverse('academics:course-detail', args=[course.pk])

        response = self.client.patch(
            url, {'prerequisite': str(course.pk)}, format='json'
        )

        self.assertEqual(response.status_code, 400, response.data)

    def test_non_admin_cannot_manage_courses(self):
        course = self.create_course()
        detail_url = reverse('academics:course-detail', args=[course.pk])

        self.assertEqual(self.client.get(self.list_url).status_code, 401)
        self.authenticate_as(['doctor'])

        self.assertEqual(self.client.get(self.list_url).status_code, 403)
        self.assertEqual(
            self.client.post(
                self.list_url, self.course_payload(code='CS102'), format='json'
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.patch(
                detail_url, {'name': 'تغيير غير مصرح'}, format='json'
            ).status_code,
            403,
        )
        self.assertEqual(self.client.delete(detail_url).status_code, 403)
        course.refresh_from_db()
        self.assertIsNone(course.deleted_at)

    def test_admin_with_password_change_pending_cannot_manage_courses(self):
        admin = self.authenticate_as(['admin'], must_change_password=True)

        response = self.client.post(
            self.list_url, self.course_payload(), format='json'
        )

        self.assertEqual(response.status_code, 403, response.data)
        self.assertEqual(Course.objects.count(), 0)
        admin.refresh_from_db()
        self.assertTrue(admin.must_change_password)
        self.assertTrue(admin.check_password('test-password'))

    def test_non_admin_with_forced_password_change_remains_blocked(self):
        doctor = self.authenticate_as(
            ['doctor'], must_change_password=True
        )
        AcademicProfile.objects.create(user=doctor, college=self.college)

        response = self.client.get(self.list_url)

        self.assertEqual(response.status_code, 403, response.data)

class TrackAPITests(APITestCase):
    def setUp(self):
        self.list_url = reverse('academics:track-list-create')
        self.college = College.objects.create(name='كلية المسارات')
        self.other_college = College.objects.create(name='كلية أخرى للمسارات')
        self.level = CourseLevel.objects.create(
            name='مستوى المسار للاختبار', sort_order=1
        )

    def authenticate_as(self, role_codes, must_change_password=False):
        user = CustomUser.objects.create_user(
            username=f'track-user-{CustomUser.objects.count()}',
            password='test-password',
            full_name='مستخدم المسارات',
            must_change_password=must_change_password,
        )
        for code in role_codes:
            Role.objects.get_or_create(code=code, defaults={'name': code})
        user.roles.add(*Role.objects.filter(code__in=role_codes))
        self.client.force_authenticate(user=user)
        return user

    def track_payload(self, **overrides):
        payload = {
            'name': 'مسار علوم الحاسوب',
            'college': str(self.college.pk),
        }
        payload.update(overrides)
        return payload

    def test_admin_can_create_track_without_department(self):
        self.authenticate_as(['admin'])

        response = self.client.post(
            self.list_url, self.track_payload(), format='json'
        )

        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data['name'], 'مسار علوم الحاسوب')
        self.assertEqual(str(response.data['college']), str(self.college.pk))
        self.assertIsNone(response.data['department'])
        self.assertIsNone(response.data['reviewer'])
        self.assertIn('id', response.data)

    def test_list_filters_tracks_by_college(self):
        self.authenticate_as(['admin'])
        first = Track.objects.create(name='مسار أ', college=self.college)
        other = Track.objects.create(
            name='مسار ب', college=self.other_college
        )

        response = self.client.get(
            self.list_url, {'college': str(self.college.pk)}
        )

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual([item['id'] for item in response.data], [str(first.pk)])
        self.assertNotIn(str(other.pk), [item['id'] for item in response.data])

    def test_invalid_or_nonexistent_college_filter_is_rejected(self):
        self.authenticate_as(['admin'])

        invalid = self.client.get(self.list_url, {'college': 'not-a-uuid'})
        missing = self.client.get(
            self.list_url, {'college': '00000000-0000-0000-0000-000000000001'}
        )

        self.assertEqual(invalid.status_code, 400, invalid.data)
        self.assertEqual(missing.status_code, 200, missing.data)
        self.assertEqual(missing.data, [])

    def test_track_must_reference_an_existing_college(self):
        self.authenticate_as(['admin'])

        response = self.client.post(
            self.list_url,
            self.track_payload(
                college='00000000-0000-0000-0000-000000000001'
            ),
            format='json',
        )

        self.assertEqual(response.status_code, 400, response.data)
        self.assertEqual(Track.objects.count(), 0)

    def test_track_name_is_unique_per_college_only(self):
        self.authenticate_as(['admin'])
        Track.objects.create(name='المسار المشترك', college=self.college)

        duplicate = self.client.post(
            self.list_url,
            self.track_payload(name='المسار المشترك'),
            format='json',
        )
        allowed_in_other_college = self.client.post(
            self.list_url,
            self.track_payload(
                name='المسار المشترك',
                college=str(self.other_college.pk),
            ),
            format='json',
        )

        self.assertEqual(duplicate.status_code, 400, duplicate.data)
        self.assertEqual(allowed_in_other_college.status_code, 201)

    def test_optional_department_is_preserved_and_must_match_track_college(self):
        self.authenticate_as(['admin'])
        department = Department.objects.create(
            name='قسم المسارات', college=self.college
        )
        wrong_department = Department.objects.create(
            name='قسم كلية أخرى', college=self.other_college
        )

        valid = self.client.post(
            self.list_url,
            self.track_payload(department=str(department.pk)),
            format='json',
        )
        invalid = self.client.post(
            self.list_url,
            self.track_payload(
                name='مسار بقسم غير مطابق',
                department=str(wrong_department.pk),
            ),
            format='json',
        )

        self.assertEqual(valid.status_code, 201, valid.data)
        self.assertEqual(str(valid.data['department']), str(department.pk))
        self.assertEqual(invalid.status_code, 400, invalid.data)

    def test_track_api_rejects_reviewer_from_another_college(self):
        self.authenticate_as(['admin'])
        reviewer_role, _ = Role.objects.get_or_create(
            code='reviewer', defaults={'name': 'المراجع'}
        )
        reviewer = CustomUser.objects.create_user(
            username='reviewer-other-college',
            password='test-password',
            full_name='مراجع من كلية أخرى',
        )
        reviewer.roles.add(reviewer_role)
        AcademicProfile.objects.create(user=reviewer, college=self.other_college)

        response = self.client.post(
            self.list_url,
            self.track_payload(reviewer=str(reviewer.pk)),
            format='json',
        )

        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn('reviewer', response.data)
        self.assertEqual(Track.objects.count(), 0)

    def test_track_api_rejects_reviewer_already_assigned_to_another_track(self):
        self.authenticate_as(['admin'])
        reviewer_role, _ = Role.objects.get_or_create(
            code='reviewer', defaults={'name': 'المراجع'}
        )
        reviewer = CustomUser.objects.create_user(
            username='reviewer-already-assigned',
            password='test-password',
            full_name='مراجع مكلف',
        )
        reviewer.roles.add(reviewer_role)
        AcademicProfile.objects.create(user=reviewer, college=self.college)
        existing_track = Track.objects.create(
            name='مسار المراجع الحالي',
            college=self.college,
            reviewer=reviewer,
        )
        new_track = Track.objects.create(
            name='مسار آخر بلا مراجع',
            college=self.college,
        )

        create_response = self.client.post(
            self.list_url,
            self.track_payload(
                name='مسار جديد',
                reviewer=str(reviewer.pk),
            ),
            format='json',
        )
        patch_response = self.client.patch(
            reverse('academics:track-detail', args=[new_track.pk]),
            {'reviewer': str(reviewer.pk)},
            format='json',
        )

        self.assertEqual(create_response.status_code, 400, create_response.data)
        self.assertIn('reviewer', create_response.data)
        self.assertEqual(patch_response.status_code, 400, patch_response.data)
        existing_track.refresh_from_db()
        new_track.refresh_from_db()
        self.assertEqual(existing_track.reviewer_id, reviewer.pk)
        self.assertIsNone(new_track.reviewer_id)

    def test_admin_can_patch_track(self):
        self.authenticate_as(['admin'])
        track = Track.objects.create(name='اسم قديم', college=self.college)
        url = reverse('academics:track-detail', args=[track.pk])

        response = self.client.patch(
            url, {'name': 'اسم جديد'}, format='json'
        )

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['name'], 'اسم جديد')
        track.refresh_from_db()
        self.assertEqual(track.name, 'اسم جديد')

    def test_admin_track_profile_includes_reviewer_courses_and_responsible_doctor(self):
        admin = self.authenticate_as(['admin'])
        department = Department.objects.create(
            name='قسم بروفايل المسار', college=self.college
        )
        reviewer_role, _ = Role.objects.get_or_create(
            code='reviewer', defaults={'name': 'مراجع'}
        )
        doctor_role, _ = Role.objects.get_or_create(
            code='doctor', defaults={'name': 'دكتور'}
        )
        reviewer = CustomUser.objects.create_user(
            username='track-profile-reviewer',
            password='test-password',
            full_name='مراجع المسار',
        )
        reviewer.roles.add(reviewer_role)
        AcademicProfile.objects.create(user=reviewer, college=self.college)
        doctor = CustomUser.objects.create_user(
            username='track-profile-doctor',
            password='test-password',
            full_name='دكتور المسار',
        )
        doctor.roles.add(doctor_role)
        track = Track.objects.create(
            name='مسار البروفايل',
            college=self.college,
            department=department,
            reviewer=reviewer,
        )
        course = Course.objects.create(
            code='TRACK-PROFILE-101',
            name='مقرر المسار',
            college=self.college,
            track=track,
            department=department,
            level=self.level,
            spec_state=SpecState.ACCEPTED,
            cycle_no=4,
        )
        CourseTeacher.objects.create(
            course=course,
            doctor=doctor,
            assignment_type=AssignmentType.RESPONSIBLE,
            assigned_by=admin,
        )

        response = self.client.get(
            reverse('academics:track-detail', args=[track.pk])
        )

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['college']['name'], self.college.name)
        self.assertEqual(
            response.data['department']['name'], department.name
        )
        self.assertEqual(response.data['reviewer']['id'], str(reviewer.pk))
        self.assertEqual(len(response.data['courses']), 1)
        course_data = response.data['courses'][0]
        self.assertEqual(course_data['id'], str(course.pk))
        self.assertEqual(course_data['spec_state'], SpecState.ACCEPTED)
        self.assertEqual(course_data['cycle_no'], 4)
        self.assertEqual(
            course_data['responsible_doctor']['id'], str(doctor.pk)
        )

        description_manager, _ = Role.objects.get_or_create(
            code='description_manager', defaults={'name': 'مسؤول التوصيفات'}
        )
        manager = CustomUser.objects.create_user(
            username='track-profile-description-manager',
            password='test-password',
            full_name='مسؤول التوصيفات',
            must_change_password=False,
        )
        manager.roles.add(description_manager)
        self.client.force_authenticate(user=manager)
        manager_response = self.client.get(
            reverse('academics:track-detail', args=[track.pk])
        )
        self.assertEqual(manager_response.status_code, 200)
        self.assertNotIn('courses', manager_response.data)
        self.assertEqual(
            self.client.patch(
                reverse('academics:track-detail', args=[track.pk]),
                {'name': 'تعديل ممنوع'},
                format='json',
            ).status_code,
            403,
        )

    def test_admin_can_delete_unreferenced_track(self):
        self.authenticate_as(['admin'])
        track = Track.objects.create(name='مسار للحذف', college=self.college)
        url = reverse('academics:track-detail', args=[track.pk])

        response = self.client.delete(url)

        self.assertEqual(response.status_code, 204)
        self.assertFalse(Track.objects.filter(pk=track.pk).exists())

    def test_track_with_course_cannot_be_deleted(self):
        self.authenticate_as(['admin'])
        track = Track.objects.create(name='مسار مرتبط بمقرر', college=self.college)
        course = Course.objects.create(
            code='TRACK101',
            name='مقرر مرتبط بالمسار',
            college=self.college,
            track=track,
            level=self.level,
        )
        url = reverse('academics:track-detail', args=[track.pk])

        response = self.client.delete(url)

        self.assertEqual(response.status_code, 409, response.data)
        self.assertTrue(Track.objects.filter(pk=track.pk).exists())
        course.refresh_from_db()
        self.assertEqual(course.track_id, track.pk)

    def test_track_with_department_or_reviewer_cannot_be_deleted(self):
        self.authenticate_as(['admin'])
        reviewer = CustomUser.objects.create_user(
            username='assigned-reviewer',
            password='test-password',
            full_name='مراجع مخصص',
        )
        reviewer_role, _ = Role.objects.get_or_create(
            code='reviewer', defaults={'name': 'reviewer'}
        )
        reviewer.roles.add(reviewer_role)
        department = Department.objects.create(
            name='قسم مرتبط', college=self.college
        )
        department_track = Track.objects.create(
            name='مسار بقسم',
            college=self.college,
            department=department,
        )
        reviewer_track = Track.objects.create(
            name='مسار بمراجع',
            college=self.college,
            reviewer=reviewer,
        )

        department_response = self.client.delete(
            reverse('academics:track-detail', args=[department_track.pk])
        )
        reviewer_response = self.client.delete(
            reverse('academics:track-detail', args=[reviewer_track.pk])
        )

        self.assertEqual(department_response.status_code, 409)
        self.assertEqual(reviewer_response.status_code, 409)
        self.assertEqual(department_track.department_id, department.pk)
        self.assertEqual(reviewer_track.reviewer_id, reviewer.pk)

    def test_invalid_reviewer_role_is_rejected(self):
        self.authenticate_as(['admin'])
        user = CustomUser.objects.create_user(
            username='non-reviewer',
            password='test-password',
            full_name='مستخدم ليس مراجعاً',
        )
        doctor_role, _ = Role.objects.get_or_create(
            code='doctor', defaults={'name': 'doctor'}
        )
        user.roles.add(doctor_role)

        response = self.client.post(
            self.list_url,
            self.track_payload(reviewer=str(user.pk)),
            format='json',
        )

        self.assertEqual(response.status_code, 400, response.data)
        self.assertEqual(Track.objects.count(), 0)

    def test_non_admin_cannot_manage_tracks(self):
        track = Track.objects.create(name='مسار محمي', college=self.college)
        detail_url = reverse('academics:track-detail', args=[track.pk])
        self.assertEqual(self.client.get(self.list_url).status_code, 401)

        self.authenticate_as(['doctor'])
        self.assertEqual(self.client.get(self.list_url).status_code, 403)
        self.assertEqual(
            self.client.post(
                self.list_url, self.track_payload(name='ممنوع'), format='json'
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.patch(detail_url, {'name': 'ممنوع'}, format='json').status_code,
            403,
        )
        self.assertEqual(self.client.delete(detail_url).status_code, 403)
        track.refresh_from_db()
        self.assertEqual(track.name, 'مسار محمي')

    def test_admin_with_password_change_pending_cannot_manage_tracks(self):
        admin = self.authenticate_as(['admin'], must_change_password=True)

        response = self.client.post(
            self.list_url, self.track_payload(), format='json'
        )

        self.assertEqual(response.status_code, 403, response.data)
        self.assertEqual(Track.objects.count(), 0)
        admin.refresh_from_db()
        self.assertTrue(admin.must_change_password)
        self.assertTrue(admin.check_password('test-password'))


class CourseLevelListAPITests(APITestCase):
    def setUp(self):
        self.url = reverse('academics:course-level-list')

    def authenticate_as(self, role_codes, must_change_password=False):
        user = CustomUser.objects.create_user(
            username=f'level-user-{CustomUser.objects.count()}',
            password='test-password',
            full_name='مستخدم المستويات',
            must_change_password=must_change_password,
        )
        for code in role_codes:
            Role.objects.get_or_create(code=code, defaults={'name': code})
        user.roles.add(*Role.objects.filter(code__in=role_codes))
        self.client.force_authenticate(user=user)
        return user

    def test_admin_can_list_database_course_levels(self):
        self.authenticate_as(['admin'])

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200, response.data)
        levels = CourseLevel.objects.all().order_by('sort_order', 'name')
        self.assertEqual(
            response.data,
            [{'id': str(level.pk), 'name': level.name} for level in levels],
        )
        self.assertTrue(levels.exists())

    def test_course_level_list_requires_admin_role(self):
        self.assertEqual(self.client.get(self.url).status_code, 401)

        self.authenticate_as(['doctor'])
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 403)

    def test_admin_with_password_change_pending_is_blocked(self):
        self.authenticate_as(['admin'], must_change_password=True)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 403, response.data)


class ReviewerAssignmentAPITests(APITestCase):
    def setUp(self):
        self.list_url = reverse(
            'academics:reviewer-assignment-list-create'
        )
        self.college = College.objects.create(name='كلية تكليف المراجعين')
        self.other_college = College.objects.create(
            name='كلية أخرى للمراجعين'
        )
        self.track = Track.objects.create(
            name='مسار المراجعة', college=self.college
        )
        self.other_track = Track.objects.create(
            name='مسار مراجعة آخر', college=self.other_college
        )
        self.same_college_track = Track.objects.create(
            name='مسار آخر في الكلية نفسها', college=self.college
        )
        self.admin_role = self.role('admin')
        self.reviewer_role = self.role('reviewer')
        self.admin = self.create_user(
            'reviewer-assignment-admin',
            'مدير النظام',
            (self.admin_role,),
            must_change_password=False,
        )
        self.reviewer = self.create_user(
            'track-reviewer', 'المراجع الأول',
            (self.reviewer_role,),
        )
        self.other_reviewer = self.create_user(
            'track-reviewer-2', 'المراجع الثاني',
            (self.reviewer_role,),
        )
        self.same_college_reviewer = self.create_user(
            'track-reviewer-same-college',
            'مراجع من الكلية نفسها',
            (self.reviewer_role,),
        )
        AcademicProfile.objects.create(
            user=self.reviewer, college=self.college
        )
        AcademicProfile.objects.create(
            user=self.other_reviewer, college=self.other_college
        )
        AcademicProfile.objects.create(
            user=self.same_college_reviewer, college=self.college
        )
        self.client.force_authenticate(user=self.admin)

    def role(self, code):
        role, _ = Role.objects.get_or_create(
            code=code, defaults={'name': code}
        )
        return role

    def create_user(
        self, username, full_name, roles=(), must_change_password=False,
        **kwargs
    ):
        user = CustomUser.objects.create_user(
            username=username,
            password='test-password',
            full_name=full_name,
            must_change_password=must_change_password,
            **kwargs,
        )
        user.roles.add(*roles)
        return user

    def payload(self, track=None, reviewer=None):
        return {
            'track': str((track or self.track).pk),
            'reviewer': str((reviewer or self.reviewer).pk),
        }

    def detail_url(self, track=None):
        return reverse(
            'academics:reviewer-assignment-detail',
            kwargs={'track_id': (track or self.track).pk},
        )

    def test_admin_can_assign_valid_reviewer_to_track(self):
        response = self.client.post(
            self.list_url, self.payload(), format='json'
        )

        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data['track']['id'], str(self.track.pk))
        self.assertEqual(response.data['track']['name'], self.track.name)
        self.assertEqual(
            response.data['track']['college']['id'], str(self.college.pk)
        )
        self.assertEqual(
            response.data['reviewer']['id'], str(self.reviewer.pk)
        )
        self.assertEqual(
            response.data['reviewer']['full_name'], self.reviewer.full_name
        )
        self.track.refresh_from_db()
        self.assertEqual(self.track.reviewer_id, self.reviewer.pk)

    def test_post_rejects_reviewer_from_another_college(self):
        response = self.client.post(
            self.list_url,
            self.payload(reviewer=self.other_reviewer),
            format='json',
        )

        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn('reviewer', response.data)
        self.track.refresh_from_db()
        self.assertIsNone(self.track.reviewer_id)

    def test_user_without_reviewer_role_is_rejected(self):
        user = self.create_user(
            'not-reviewer',
            'مستخدم ليس مراجعاً',
            (self.role('doctor'),),
        )

        response = self.client.post(
            self.list_url,
            self.payload(reviewer=user),
            format='json',
        )

        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn('reviewer', response.data)
        self.track.refresh_from_db()
        self.assertIsNone(self.track.reviewer_id)

    def test_inactive_or_soft_deleted_reviewer_is_rejected(self):
        inactive = self.create_user(
            'inactive-reviewer',
            'مراجع غير نشط',
            (self.reviewer_role,),
            is_active=False,
        )
        deleted = self.create_user(
            'deleted-reviewer',
            'مراجع محذوف',
            (self.reviewer_role,),
        )
        deleted.deleted_at = timezone.now()
        deleted.save(update_fields=('deleted_at',))

        for user in (inactive, deleted):
            with self.subTest(username=user.username):
                response = self.client.post(
                    self.list_url, self.payload(reviewer=user), format='json'
                )
                self.assertEqual(response.status_code, 400, response.data)
                self.assertIn('reviewer', response.data)
        self.track.refresh_from_db()
        self.assertIsNone(self.track.reviewer_id)

    def test_track_from_deleted_college_is_rejected(self):
        self.college.deleted_at = timezone.now()
        self.college.save(update_fields=('deleted_at',))

        response = self.client.post(
            self.list_url, self.payload(), format='json'
        )

        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn('track', response.data)

    def test_track_cannot_have_a_second_reviewer(self):
        self.track.reviewer = self.reviewer
        self.track.save(update_fields=('reviewer',))

        response = self.client.post(
            self.list_url,
            self.payload(reviewer=self.other_reviewer),
            format='json',
        )

        self.assertEqual(response.status_code, 400, response.data)
        self.track.refresh_from_db()
        self.assertEqual(self.track.reviewer_id, self.reviewer.pk)

    def test_reviewer_cannot_be_assigned_to_a_second_track(self):
        self.track.reviewer = self.reviewer
        self.track.save(update_fields=('reviewer',))

        response = self.client.post(
            self.list_url,
            self.payload(track=self.other_track),
            format='json',
        )

        self.assertEqual(response.status_code, 400, response.data)
        self.other_track.refresh_from_db()
        self.assertIsNone(self.other_track.reviewer_id)

    def test_list_filters_by_reviewer_and_college_and_returns_track_details(self):
        self.track.reviewer = self.reviewer
        self.track.save(update_fields=('reviewer',))
        self.other_track.reviewer = self.other_reviewer
        self.other_track.save(update_fields=('reviewer',))

        all_response = self.client.get(self.list_url)
        reviewer_response = self.client.get(
            self.list_url, {'reviewer': str(self.reviewer.pk)}
        )
        college_response = self.client.get(
            self.list_url, {'college': str(self.college.pk)}
        )

        self.assertEqual(all_response.status_code, 200, all_response.data)
        self.assertEqual(len(all_response.data), 2)
        self.assertEqual(reviewer_response.status_code, 200)
        self.assertEqual(
            [item['track']['id'] for item in reviewer_response.data],
            [str(self.track.pk)],
        )
        self.assertEqual(college_response.status_code, 200)
        self.assertEqual(
            [item['track']['id'] for item in college_response.data],
            [str(self.track.pk)],
        )

    def test_admin_can_change_and_cancel_assignment_without_deleting_records(self):
        self.track.reviewer = self.reviewer
        self.track.save(update_fields=('reviewer',))

        patch_response = self.client.patch(
            self.detail_url(),
            {'reviewer': str(self.same_college_reviewer.pk)},
            format='json',
        )

        self.assertEqual(patch_response.status_code, 200, patch_response.data)
        self.assertEqual(
            patch_response.data['reviewer']['id'],
            str(self.same_college_reviewer.pk),
        )
        self.track.refresh_from_db()
        self.assertEqual(self.track.reviewer_id, self.same_college_reviewer.pk)

        delete_response = self.client.delete(self.detail_url())

        self.assertEqual(delete_response.status_code, 204)
        self.track.refresh_from_db()
        self.assertIsNone(self.track.reviewer_id)
        self.assertTrue(Track.objects.filter(pk=self.track.pk).exists())
        self.assertTrue(
            CustomUser.objects.filter(
                pk=self.same_college_reviewer.pk
            ).exists()
        )

    def test_patch_rejects_reviewer_from_another_college(self):
        self.track.reviewer = self.reviewer
        self.track.save(update_fields=('reviewer',))

        response = self.client.patch(
            self.detail_url(),
            {'reviewer': str(self.other_reviewer.pk)},
            format='json',
        )

        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn('reviewer', response.data)
        self.track.refresh_from_db()
        self.assertEqual(self.track.reviewer_id, self.reviewer.pk)

    def test_admin_can_move_reviewer_assignment_to_another_track_atomically(self):
        self.track.reviewer = self.reviewer
        self.track.save(update_fields=('reviewer',))

        response = self.client.patch(
            self.detail_url(),
            {'track': str(self.same_college_track.pk)},
            format='json',
        )

        self.assertEqual(response.status_code, 200, response.data)
        self.track.refresh_from_db()
        self.same_college_track.refresh_from_db()
        self.assertIsNone(self.track.reviewer_id)
        self.assertEqual(
            self.same_college_track.reviewer_id, self.reviewer.pk
        )

    def test_only_admin_can_manage_reviewer_assignments(self):
        self.track.reviewer = self.reviewer
        self.track.save(update_fields=('reviewer',))
        detail_url = self.detail_url()
        self.client.force_authenticate(user=None)
        self.assertEqual(self.client.get(self.list_url).status_code, 401)

        doctor_role = self.role('doctor')
        doctor = self.create_user(
            'reviewer-assignment-doctor',
            'دكتور',
            (doctor_role,),
        )
        self.client.force_authenticate(user=doctor)
        self.assertEqual(self.client.get(self.list_url).status_code, 403)
        self.assertEqual(
            self.client.post(
                self.list_url,
                self.payload(track=self.other_track),
                format='json',
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.patch(
                detail_url,
                {'reviewer': str(self.other_reviewer.pk)},
                format='json',
            ).status_code,
            403,
        )
        self.assertEqual(self.client.delete(detail_url).status_code, 403)

        manager = self.create_user(
            'reviewer-assignment-description-manager',
            'مسؤول التوصيفات',
            (self.role('description_manager'),),
        )
        self.client.force_authenticate(user=manager)
        self.assertEqual(self.client.get(self.list_url).status_code, 403)
        self.assertEqual(
            self.client.post(
                self.list_url,
                self.payload(track=self.other_track),
                format='json',
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.patch(
                detail_url,
                {'reviewer': str(self.other_reviewer.pk)},
                format='json',
            ).status_code,
            403,
        )
        self.assertEqual(self.client.delete(detail_url).status_code, 403)

    def test_admin_with_password_change_pending_is_blocked(self):
        self.admin.must_change_password = True
        self.admin.save(update_fields=('must_change_password',))
        self.client.force_authenticate(user=self.admin)

        response = self.client.post(
            self.list_url, self.payload(), format='json'
        )

        self.assertEqual(response.status_code, 403, response.data)



class ScopedAccessAndDetailAPITests(APITestCase):
    def setUp(self):
        self.college1 = College.objects.create(name='كلية الهندسة أ')
        self.college2 = College.objects.create(name='كلية الصيدلة ب')

        self.level = CourseLevel.objects.create(name='مستوى 1', sort_order=1)

        self.track1 = Track.objects.create(name='مسار هندسة 1', college=self.college1)
        self.track2 = Track.objects.create(name='مسار صيدلة 2', college=self.college2)

        self.course1 = Course.objects.create(
            code='ENG101', name='رياضيات هندسية',
            college=self.college1, track=self.track1, level=self.level
        )
        self.course2 = Course.objects.create(
            code='PHAR101', name='كيمياء صيدلانية',
            college=self.college2, track=self.track2, level=self.level
        )

        self.admin_role, _ = Role.objects.get_or_create(code='admin', defaults={'name': 'مدير'})
        self.doctor_role, _ = Role.objects.get_or_create(code='doctor', defaults={'name': 'دكتور'})
        self.reviewer_role, _ = Role.objects.get_or_create(code='reviewer', defaults={'name': 'مراجع'})
        self.description_manager_role, _ = Role.objects.get_or_create(
            code='description_manager',
            defaults={'name': 'مسؤول التوصيفات'},
        )

        self.admin = CustomUser.objects.create_user(
            username='admin-user', password='password', full_name='الأدمن', must_change_password=False
        )
        self.admin.roles.add(self.admin_role)

        self.doctor = CustomUser.objects.create_user(
            username='doctor-user', password='password', full_name='دكتور كلية 1', must_change_password=False
        )
        self.doctor.roles.add(self.doctor_role)
        AcademicProfile.objects.create(user=self.doctor, college=self.college1)

        self.reviewer = CustomUser.objects.create_user(
            username='reviewer-user', password='password', full_name='مراجع كلية 1', must_change_password=False
        )
        self.reviewer.roles.add(self.reviewer_role)
        AcademicProfile.objects.create(user=self.reviewer, college=self.college1)

        self.description_manager = CustomUser.objects.create_user(
            username='description-manager',
            password='password',
            full_name='مسؤول التوصيفات',
            must_change_password=False,
        )
        self.description_manager.roles.add(self.description_manager_role)

    def test_admin_can_retrieve_and_list_all_courses(self):
        self.client.force_authenticate(user=self.admin)
        detail_url1 = reverse('academics:course-detail', args=[self.course1.pk])
        detail_url2 = reverse('academics:course-detail', args=[self.course2.pk])

        r1 = self.client.get(detail_url1)
        r2 = self.client.get(detail_url2)
        self.assertEqual(r1.status_code, 200)
        self.assertEqual(r2.status_code, 200)
        self.assertEqual(r1.data['course']['code'], 'ENG101')
        self.assertEqual(r2.data['course']['code'], 'PHAR101')

        list_r = self.client.get(reverse('academics:course-list-create'))
        self.assertEqual(list_r.status_code, 200)
        self.assertEqual(len(list_r.data), 2)

        track_detail1 = reverse('academics:track-detail', args=[self.track1.pk])
        track_detail2 = reverse('academics:track-detail', args=[self.track2.pk])
        self.assertEqual(self.client.get(track_detail1).status_code, 200)
        self.assertEqual(self.client.get(track_detail2).status_code, 200)
        tracks_response = self.client.get(reverse('academics:track-list-create'))
        self.assertEqual(tracks_response.status_code, 200)
        self.assertEqual(len(tracks_response.data), 2)

    def test_description_manager_reads_all_academic_scopes_without_write_access(self):
        CourseTeacher.objects.create(
            course=self.course1,
            doctor=self.doctor,
            assignment_type=AssignmentType.RESPONSIBLE,
        )
        self.course2.spec_state = SpecState.ACCEPTED
        self.course2.save(update_fields=('spec_state',))
        self.client.force_authenticate(user=self.description_manager)

        college_url = reverse('academics:college-list-create')
        courses_url = reverse('academics:course-list-create')
        tracks_url = reverse('academics:track-list-create')
        colleges = self.client.get(college_url)
        courses = self.client.get(courses_url)
        tracks = self.client.get(tracks_url)

        self.assertEqual(colleges.status_code, 200, colleges.data)
        self.assertEqual(len(colleges.data), 2)
        self.assertEqual(courses.status_code, 200, courses.data)
        self.assertEqual(
            {item['code'] for item in courses.data},
            {'ENG101', 'PHAR101'},
        )
        self.assertEqual(tracks.status_code, 200, tracks.data)
        self.assertEqual(len(tracks.data), 2)
        self.assertIn('spec_state', courses.data[0])
        for url in (
            reverse('academics:course-detail', args=[self.course1.pk]),
            reverse('academics:course-detail', args=[self.course2.pk]),
            reverse('academics:track-detail', args=[self.track1.pk]),
            reverse('academics:track-detail', args=[self.track2.pk]),
        ):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)

        self.assertEqual(
            {
                item['code']
                for item in self.client.get(
                    courses_url, {'college': str(self.college2.pk)}
                ).data
            },
            {'PHAR101'},
        )
        self.assertEqual(
            {
                item['code']
                for item in self.client.get(
                    courses_url, {'course': 'PHAR101'}
                ).data
            },
            {'PHAR101'},
        )
        self.assertEqual(
            {
                item['code']
                for item in self.client.get(
                    courses_url, {'course': str(self.course1.pk)}
                ).data
            },
            {'ENG101'},
        )
        self.assertEqual(
            {
                item['code']
                for item in self.client.get(
                    courses_url, {'doctor': str(self.doctor.pk)}
                ).data
            },
            {'ENG101'},
        )
        self.assertEqual(
            {
                item['code']
                for item in self.client.get(
                    courses_url, {'spec_state': SpecState.ACCEPTED}
                ).data
            },
            {'PHAR101'},
        )
        self.assertEqual(
            self.client.get(courses_url, {'spec_state': 'unknown'}).status_code,
            400,
        )

        self.assertEqual(
            self.client.post(
                reverse('academics:college-list-create'),
                {'name': 'كلية غير مصرح بها'},
                format='json',
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(
                reverse('academics:course-list-create'), {}, format='json'
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.patch(
                reverse('academics:course-detail', args=[self.course1.pk]),
                {'name': 'تعديل غير مصرح'},
                format='json',
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.patch(
                reverse('academics:track-detail', args=[self.track1.pk]),
                {'name': 'تعديل غير مصرح'},
                format='json',
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(
                reverse('academics:reviewer-assignment-list-create'),
                {},
                format='json',
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.patch(
                reverse(
                    'academics:reviewer-assignment-detail',
                    args=[self.track1.pk],
                ),
                {},
                format='json',
            ).status_code,
            403,
        )

    def test_doctor_sees_only_own_college_courses_and_cannot_access_other_college(self):
        CourseTeacher.objects.create(
            course=self.course1,
            doctor=self.doctor,
            assignment_type=AssignmentType.RESPONSIBLE,
        )
        unassigned_course = Course.objects.create(
            code='ENG102',
            name='مقرر غير مسند',
            college=self.college1,
            track=self.track1,
            level=self.level,
        )
        self.client.force_authenticate(user=self.doctor)
        detail_url1 = reverse('academics:course-detail', args=[self.course1.pk])
        detail_url2 = reverse('academics:course-detail', args=[self.course2.pk])
        unassigned_detail_url = reverse(
            'academics:course-detail', args=[unassigned_course.pk]
        )

        # A responsible doctor can retrieve an assigned course.
        r1 = self.client.get(detail_url1)
        self.assertEqual(r1.status_code, 200)
        self.assertEqual(r1.data['code'], 'ENG101')

        # College membership alone does not grant course access.
        unassigned = self.client.get(unassigned_detail_url)
        self.assertEqual(unassigned.status_code, 404)

        # A course from another college remains inaccessible.
        r2 = self.client.get(detail_url2)
        self.assertEqual(r2.status_code, 404)

        # The list contains only assigned courses.
        list_r = self.client.get(reverse('academics:course-list-create'))
        self.assertEqual(list_r.status_code, 200)
        codes = [item['code'] for item in list_r.data]
        self.assertEqual(codes, ['ENG101'])
        self.assertNotIn('ENG102', codes)
        self.assertNotIn('PHAR101', codes)

        # Write operations are forbidden for doctor
        self.assertEqual(
            self.client.patch(detail_url1, {'name': 'تعديل'}).status_code, 403
        )
        self.assertEqual(self.client.delete(detail_url1).status_code, 403)
        self.assertEqual(
            self.client.post(reverse('academics:course-list-create'), {'name': 'جديد'}).status_code, 403
        )

    def test_viewer_sees_only_courses_assigned_as_viewer(self):
        viewer = CustomUser.objects.create_user(
            username='viewer-user',
            password='password',
            full_name='مشاهد كلية 1',
            must_change_password=False,
        )
        viewer.roles.add(self.doctor_role)
        AcademicProfile.objects.create(user=viewer, college=self.college1)
        CourseTeacher.objects.create(
            course=self.course1,
            doctor=viewer,
            assignment_type=AssignmentType.VIEWER,
        )

        self.client.force_authenticate(user=viewer)
        assigned_detail = reverse(
            'academics:course-detail', args=[self.course1.pk]
        )
        unassigned_detail = reverse(
            'academics:course-detail', args=[self.course2.pk]
        )

        self.assertEqual(self.client.get(assigned_detail).status_code, 200)
        self.assertEqual(self.client.get(unassigned_detail).status_code, 404)
        response = self.client.get(reverse('academics:course-list-create'))
        self.assertEqual(
            [item['code'] for item in response.data],
            ['ENG101'],
        )

    def test_multi_role_user_sees_only_doctor_and_assigned_reviewer_courses(self):
        CourseTeacher.objects.create(
            course=self.course1,
            doctor=self.doctor,
            assignment_type=AssignmentType.RESPONSIBLE,
        )
        unassigned_course = Course.objects.create(
            code='ENG102',
            name='مقرر غير مسند',
            college=self.college1,
            track=self.track1,
            level=self.level,
        )
        reviewer_track = Track.objects.create(
            name='مسار المراجع المكلف',
            college=self.college1,
            reviewer=self.doctor,
        )
        reviewer_course = Course.objects.create(
            code='ENG103',
            name='مقرر ضمن مسار المراجع',
            college=self.college1,
            track=reviewer_track,
            level=self.level,
        )
        self.doctor.roles.add(self.reviewer_role)
        self.client.force_authenticate(user=self.doctor)

        response = self.client.get(reverse('academics:course-list-create'))

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(
            {item['code'] for item in response.data},
            {'ENG101', 'ENG103'},
        )
        self.assertNotIn(
            'ENG102', {item['code'] for item in response.data}
        )
        self.assertEqual(
            self.client.get(
                reverse('academics:course-detail', args=[unassigned_course.pk])
            ).status_code, 404,
        )
        self.assertEqual(
            self.client.get(
                reverse('academics:course-detail', args=[reviewer_course.pk])
            ).status_code,
            200,
        )

    def test_reviewer_sees_only_assigned_tracks_and_their_courses(self):
        self.track1.reviewer = self.reviewer
        self.track1.save(update_fields=('reviewer',))
        unassigned_track = Track.objects.create(
            name='مسار غير مسند في الكلية نفسها',
            college=self.college1,
        )
        unassigned_course = Course.objects.create(
            code='ENG102',
            name='مقرر في مسار غير مسند',
            college=self.college1,
            track=unassigned_track,
            level=self.level,
        )
        self.client.force_authenticate(user=self.reviewer)

        detail_c1 = reverse('academics:course-detail', args=[self.course1.pk])
        detail_c2 = reverse('academics:course-detail', args=[self.course2.pk])
        self.assertEqual(self.client.get(detail_c1).status_code, 200)
        self.assertEqual(self.client.get(detail_c2).status_code, 404)
        self.assertEqual(
            self.client.get(
                reverse('academics:course-detail', args=[unassigned_course.pk])
            ).status_code,
            404,
        )
        courses_response = self.client.get(
            reverse('academics:course-list-create')
        )
        self.assertEqual(courses_response.status_code, 200)
        self.assertEqual(
            [item['code'] for item in courses_response.data],
            ['ENG101'],
        )

        detail_t1 = reverse('academics:track-detail', args=[self.track1.pk])
        detail_t2 = reverse('academics:track-detail', args=[self.track2.pk])
        self.assertEqual(self.client.get(detail_t1).status_code, 200)
        self.assertEqual(self.client.get(detail_t2).status_code, 404)
        self.assertEqual(
            self.client.get(
                reverse('academics:track-detail', args=[unassigned_track.pk])
            ).status_code,
            404,
        )

        list_t = self.client.get(reverse('academics:track-list-create'))
        self.assertEqual(list_t.status_code, 200)
        self.assertEqual(
            [item['name'] for item in list_t.data],
            ['مسار هندسة 1'],
        )

        # Write operations are forbidden
        self.assertEqual(self.client.patch(detail_t1, {'name': 'تعديل'}).status_code, 403)
        self.assertEqual(self.client.delete(detail_t1).status_code, 403)

    def test_doctor_cannot_access_tracks(self):
        self.client.force_authenticate(user=self.doctor)
        list_t = self.client.get(reverse('academics:track-list-create'))
        self.assertEqual(list_t.status_code, 403)

        detail_t1 = reverse('academics:track-detail', args=[self.track1.pk])
        self.assertEqual(self.client.get(detail_t1).status_code, 403)

    def test_college_list_scoped_for_doctor_and_reviewer(self):
        self.client.force_authenticate(user=self.doctor)
        colleges_r = self.client.get(reverse('academics:college-list-create'))
        self.assertEqual(colleges_r.status_code, 200)
        self.assertEqual(len(colleges_r.data), 1)
        self.assertEqual(colleges_r.data[0]['name'], 'كلية الهندسة أ')

        self.client.force_authenticate(user=self.reviewer)
        colleges_r2 = self.client.get(reverse('academics:college-list-create'))
        self.assertEqual(colleges_r2.status_code, 200)
        self.assertEqual(len(colleges_r2.data), 1)
        self.assertEqual(colleges_r2.data[0]['name'], 'كلية الهندسة أ')


class StudentOutcomeAPITests(APITestCase):
    def setUp(self):
        self.college1 = College.objects.create(name='كلية الحاسوب SO')
        self.college2 = College.objects.create(name='كلية الأعمال SO')

        self.admin_role, _ = Role.objects.get_or_create(code='admin', defaults={'name': 'مدير'})
        self.doctor_role, _ = Role.objects.get_or_create(code='doctor', defaults={'name': 'دكتور'})
        self.reviewer_role, _ = Role.objects.get_or_create(code='reviewer', defaults={'name': 'مراجع'})
        self.manager_role, _ = Role.objects.get_or_create(
            code='description_manager',
            defaults={'name': 'مسؤول التوصيفات'},
        )

        self.admin = CustomUser.objects.create_user(
            username='so-admin', password='password', full_name='مدير SO', must_change_password=False
        )
        self.admin.roles.add(self.admin_role)

        self.doctor1 = CustomUser.objects.create_user(
            username='so-doctor1', password='password', full_name='دكتور SO 1', must_change_password=False
        )
        self.doctor1.roles.add(self.doctor_role)
        AcademicProfile.objects.create(user=self.doctor1, college=self.college1)

        self.reviewer1 = CustomUser.objects.create_user(
            username='so-reviewer1', password='password', full_name='مراجع SO 1', must_change_password=False
        )
        self.reviewer1.roles.add(self.reviewer_role)
        AcademicProfile.objects.create(user=self.reviewer1, college=self.college1)

        self.doctor2 = CustomUser.objects.create_user(
            username='so-doctor2', password='password', full_name='دكتور SO 2', must_change_password=False
        )
        self.doctor2.roles.add(self.doctor_role)
        AcademicProfile.objects.create(user=self.doctor2, college=self.college2)

        self.so1 = StudentOutcome.objects.create(
            college=self.college1, code='SO-1', title='القدرة على حل المشكلات البرمجية', sort_order=1
        )
        self.level = CourseLevel.objects.create(name='مستوى اختبار مخرجات البرنامج')

    def assign_course(self, doctor, college, assignment_type, code):
        track = Track.objects.create(
            name=f'مسار {code}',
            college=college,
        )
        course = Course.objects.create(
            code=code,
            name=f'مقرر {code}',
            college=college,
            track=track,
            level=self.level,
        )
        CourseTeacher.objects.create(
            course=course,
            doctor=doctor,
            assignment_type=assignment_type,
        )
        return course

    def test_admin_can_create_and_list_student_outcomes(self):
        self.client.force_authenticate(user=self.admin)
        url = reverse('academics:college-student-outcome-list-create', args=[self.college1.pk])

        response = self.client.post(url, {
            'code': 'SO-2',
            'title': 'القدرة على تصميم الأنظمة',
            'sort_order': 2,
        }, format='json')

        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data['code'], 'SO-2')
        self.assertEqual(
            str(response.data['college']), str(self.college1.pk)
        )

        list_response = self.client.get(url)
        self.assertEqual(list_response.status_code, 200)
        self.assertEqual(len(list_response.data), 2)

        StudentOutcome.objects.create(
            college=self.college2,
            code='SO-B-1',
            title='مخرج كلية الأعمال',
        )
        other_college_response = self.client.get(
            reverse(
                'academics:college-student-outcome-list-create',
                args=[self.college2.pk],
            )
        )
        self.assertEqual(other_college_response.status_code, 200)
        self.assertEqual(len(other_college_response.data), 1)

    def test_duplicate_code_in_same_college_is_rejected(self):
        self.client.force_authenticate(user=self.admin)
        url = reverse('academics:college-student-outcome-list-create', args=[self.college1.pk])

        response = self.client.post(url, {
            'code': 'SO-1',
            'title': 'تكرار نفس الرمز',
        }, format='json')

        self.assertEqual(response.status_code, 400)
        self.assertIn('code', response.data)

    def test_doctor_and_reviewer_read_only_assigned_college_outcomes(self):
        college3 = College.objects.create(name='كلية ثالثة SO')
        self.assign_course(
            self.doctor1,
            self.college2,
            AssignmentType.RESPONSIBLE,
            'SO-RESP-B',
        )
        self.assign_course(
            self.doctor1,
            self.college2,
            AssignmentType.VIEWER,
            'SO-VIEW-B',
        )
        outcome_b = StudentOutcome.objects.create(
            college=self.college2,
            code='SO-B-1',
            title='مخرج كلية الأعمال',
        )
        StudentOutcome.objects.create(
            college=college3,
            code='SO-C-1',
            title='مخرج كلية ثالثة',
        )
        url1 = reverse('academics:college-student-outcome-list-create', args=[self.college1.pk])
        url2 = reverse('academics:college-student-outcome-list-create', args=[self.college2.pk])
        url3 = reverse('academics:college-student-outcome-list-create', args=[college3.pk])
        outcome_b_detail = reverse(
            'academics:student-outcome-detail',
            args=[outcome_b.pk],
        )

        self.client.force_authenticate(user=self.doctor1)
        doctor_response = self.client.get(url2)
        self.assertEqual(doctor_response.status_code, 200, doctor_response.data)
        self.assertEqual(len(doctor_response.data), 1)
        self.assertEqual(
            self.client.get(outcome_b_detail).status_code,
            200,
        )
        self.assertEqual(self.client.get(url1).status_code, 403)
        self.assertEqual(self.client.get(url3).status_code, 403)

        self.client.force_authenticate(user=self.doctor2)
        self.assertEqual(self.client.get(url2).status_code, 403)
        self.assertEqual(self.client.get(outcome_b_detail).status_code, 404)

        reviewer_track = Track.objects.create(
            name='مسار المراجع المعيّن',
            college=self.college1,
            reviewer=self.reviewer1,
        )
        Course.objects.create(
            code='SO-REVIEW-A',
            name='مقرر المسار المراجع',
            college=self.college1,
            track=reviewer_track,
            level=self.level,
        )
        reviewer_profile = self.reviewer1.academic_profile
        reviewer_profile.college = self.college2
        reviewer_profile.save(update_fields=('college',))

        self.client.force_authenticate(user=self.reviewer1)
        reviewer_response = self.client.get(url1)
        self.assertEqual(reviewer_response.status_code, 200, reviewer_response.data)
        self.assertEqual(self.client.get(url2).status_code, 403)
        self.assertEqual(self.client.get(url3).status_code, 403)
        self.assertEqual(
            self.client.get(
                reverse(
                    'academics:student-outcome-detail',
                    args=[self.so1.pk],
                )
            ).status_code,
            200,
        )

    def test_description_manager_reads_outcomes_from_all_colleges(self):
        manager = CustomUser.objects.create_user(
            username='so-description-manager',
            password='password',
            full_name='مسؤول توصيف',
            must_change_password=False,
        )
        manager.roles.add(self.manager_role)
        StudentOutcome.objects.create(
            college=self.college2,
            code='SO-B-1',
            title='مخرج كلية الأعمال',
        )

        self.client.force_authenticate(user=manager)
        for college in (self.college1, self.college2):
            response = self.client.get(
                reverse(
                    'academics:college-student-outcome-list-create',
                    args=[college.pk],
                )
            )
            self.assertEqual(response.status_code, 200, response.data)
            self.assertEqual(len(response.data), 1)

    def test_roles_without_student_outcome_read_access_are_denied(self):
        unrelated_role, _ = Role.objects.get_or_create(
            code='student',
            defaults={'name': 'طالب'},
        )
        user = CustomUser.objects.create_user(
            username='so-unrelated-role',
            password='password',
            full_name='مستخدم بدور آخر',
            must_change_password=False,
        )
        user.roles.add(unrelated_role)
        self.client.force_authenticate(user=user)

        response = self.client.get(
            reverse(
                'academics:college-student-outcome-list-create',
                args=[self.college1.pk],
            )
        )
        self.assertEqual(response.status_code, 403)

    def test_only_admin_can_write_student_outcomes(self):
        list_url = reverse('academics:college-student-outcome-list-create', args=[self.college1.pk])
        detail_url = reverse('academics:student-outcome-detail', args=[self.so1.pk])
        manager = CustomUser.objects.create_user(
            username='so-write-manager',
            password='password',
            full_name='مسؤول توصيف للكتابة',
            must_change_password=False,
        )
        manager.roles.add(self.manager_role)
        Track.objects.create(
            name='مسار مراجع الكتابة',
            college=self.college1,
            reviewer=self.reviewer1,
        )
        for user in (self.doctor1, self.reviewer1, manager):
            with self.subTest(role_codes=list(user.roles.values_list('code', flat=True))):
                self.client.force_authenticate(user=user)
                self.assertEqual(
                    self.client.post(
                        list_url,
                        {'code': 'SO-NEW', 'title': 'عنوان'},
                        format='json',
                    ).status_code,
                    403,
                )
                self.assertEqual(
                    self.client.patch(
                        detail_url,
                        {'title': 'تعديل'},
                        format='json',
                    ).status_code,
                    403,
                )
                self.assertEqual(
                    self.client.delete(detail_url).status_code,
                    403,
                )

    def test_multirole_read_scope_is_the_union_of_assignments(self):
        college3 = College.objects.create(name='كلية متعددة الأدوار SO')
        user = CustomUser.objects.create_user(
            username='so-doctor-reviewer',
            password='password',
            full_name='دكتور ومراجع',
            must_change_password=False,
        )
        user.roles.add(self.doctor_role, self.reviewer_role)
        AcademicProfile.objects.create(user=user, college=self.college1)
        self.assign_course(
            user,
            self.college2,
            AssignmentType.VIEWER,
            'SO-MULTI-B',
        )
        Track.objects.create(
            name='مسار مراجعة متعددة الأدوار',
            college=college3,
            reviewer=user,
        )

        self.client.force_authenticate(user=user)
        for college in (self.college2, college3):
            response = self.client.get(
                reverse(
                    'academics:college-student-outcome-list-create',
                    args=[college.pk],
                )
            )
            self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(
            self.client.get(
                reverse(
                    'academics:college-student-outcome-list-create',
                    args=[self.college1.pk],
                )
            ).status_code,
            403,
        )

    def test_retrieve_and_patch_and_delete_student_outcome_by_admin(self):
        self.client.force_authenticate(user=self.admin)
        detail_url = reverse('academics:student-outcome-detail', args=[self.so1.pk])

        # Retrieve
        get_r = self.client.get(detail_url)
        self.assertEqual(get_r.status_code, 200)
        self.assertEqual(get_r.data['code'], 'SO-1')

        # Patch
        patch_r = self.client.patch(detail_url, {'title': 'نص معدل'}, format='json')
        self.assertEqual(patch_r.status_code, 200)
        self.assertEqual(patch_r.data['title'], 'نص معدل')
        self.so1.refresh_from_db()
        self.assertEqual(self.so1.title, 'نص معدل')

        # Delete
        del_r = self.client.delete(detail_url)
        self.assertEqual(del_r.status_code, 204)
        self.so1.refresh_from_db()
        self.assertIsNotNone(self.so1.deleted_at)

    def test_cannot_delete_student_outcome_linked_to_specification(self):
        from descriptions.models import SpecSubmission, SpecSoLink
        level = CourseLevel.objects.create(name='مستوى SO', sort_order=1)
        track = Track.objects.create(name='مسار SO', college=self.college1)
        course = Course.objects.create(
            code='CS-SO', name='مقرر SO', college=self.college1, track=track, level=level
        )
        with _allow_submission_workflow_write():
            submission = SpecSubmission.objects.create(
                course=course,
                cycle_no=1,
                attempt_no=1,
                author=self.doctor1,
                knowledge_measure='اختبار',
                skill_measure='مشروع',
                competency_measure='تقييم',
                teaching_method='محاضرة',
                exam_template='قالب',
            )
        SpecSoLink.objects.create(
            submission=submission,
            outcome=self.so1,
            linked=True,
        )

        self.client.force_authenticate(user=self.admin)
        detail_url = reverse('academics:student-outcome-detail', args=[self.so1.pk])

        response = self.client.delete(detail_url)
        self.assertEqual(response.status_code, 400)
        self.assertIn('detail', response.data)
        self.assertEqual(response.data['detail'], 'لا يمكن حذف مخرج البرنامج لارتباطه بتوصيف مقرر.')
        self.so1.refresh_from_db()
        self.assertIsNone(self.so1.deleted_at)
