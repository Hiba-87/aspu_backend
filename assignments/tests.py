from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APITestCase

from accounts.models import CustomUser, Role
from academics.models import College, Course, CourseLevel, SpecState, Track
from descriptions.models import SpecSubmission, SpecSubmissionStatus
from descriptions.services import record_submission_decision
from descriptions.workflow_context import _allow_submission_workflow_write

from .models import AssignmentType, CourseTeacher


class CourseAssignmentAPITests(APITestCase):
    def setUp(self):
        self.list_url = reverse('assignments:course-assignment-list-create')
        self.college = College.objects.create(name='كلية تكليف المقررات')
        self.level = CourseLevel.objects.create(
            name='مستوى تكليف الاختبار', sort_order=1
        )
        self.track = Track.objects.create(
            name='مسار تكليف الاختبار', college=self.college
        )
        self.course = self.create_course()
        self.admin = self.create_user(
            'assignment-admin',
            'مدير التكليفات',
            ['admin'],
            must_change_password=False,
        )
        self.doctor = self.create_user(
            'assignment-doctor',
            'دكتور مسؤول',
            ['doctor', 'reviewer'],
        )
        self.other_doctor = self.create_user(
            'assignment-doctor-2',
            'دكتور آخر',
            ['doctor'],
        )
        self.description_manager = self.create_user(
            'assignment-description-manager',
            'مسؤول التوصيفات',
            ['description_manager'],
        )
        self.client.force_authenticate(user=self.admin)

    def create_user(
        self, username, full_name, role_codes, must_change_password=False
    ):
        user = CustomUser.objects.create_user(
            username=username,
            password='test-password',
            full_name=full_name,
            must_change_password=must_change_password,
        )
        for code in role_codes:
            role, _ = Role.objects.get_or_create(
                code=code, defaults={'name': code}
            )
            user.roles.add(role)
        return user

    def create_course(self, code='ASSIGN101', name='مقرر التكليف'):
        return Course.objects.create(
            code=code,
            name=name,
            college=self.college,
            track=self.track,
            level=self.level,
        )

    def payload(
        self,
        course=None,
        doctor=None,
        assignment_type=AssignmentType.RESPONSIBLE,
    ):
        return {
            'course': str((course or self.course).pk),
            'doctor': str((doctor or self.doctor).pk),
            'assignment_type': assignment_type,
        }

    def create_assignment(self, course=None, doctor=None, assignment_type=None):
        values = {
            'course': course or self.course,
            'doctor': doctor or self.doctor,
            'assignment_type': assignment_type or AssignmentType.RESPONSIBLE,
            'assigned_by': self.admin,
        }
        return CourseTeacher.objects.create(**values)

    def detail_url(self, assignment):
        return reverse(
            'assignments:course-assignment-detail',
            kwargs={'assignment_id': assignment.pk},
        )

    def transfer_url(self, assignment):
        return reverse(
            'assignments:course-assignment-transfer-responsibility',
            kwargs={'assignment_id': assignment.pk},
        )

    def test_admin_can_assign_active_course_to_doctor_with_multiple_roles(self):
        response = self.client.post(
            self.list_url, self.payload(), format='json'
        )

        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data['assignment_type'], 'responsible')
        self.assertEqual(response.data['doctor']['id'], str(self.doctor.pk))
        self.assertEqual(response.data['doctor']['full_name'], 'دكتور مسؤول')
        self.assertEqual(response.data['course']['id'], str(self.course.pk))
        self.assertEqual(response.data['course']['code'], self.course.code)
        self.assertEqual(response.data['course']['name'], self.course.name)
        self.assertEqual(
            response.data['course']['college']['id'], str(self.college.pk)
        )
        self.assertEqual(
            response.data['course']['track']['name'], self.track.name
        )
        self.assertEqual(
            response.data['course']['level']['name'], self.level.name
        )
        self.assertIn('spec_state', response.data['course'])
        self.assertEqual(
            CourseTeacher.objects.get(course=self.course).assigned_by, self.admin
        )

    def test_user_without_doctor_role_cannot_be_assigned(self):
        non_doctor = self.create_user(
            'assignment-non-doctor', 'مستخدم', ['description_manager']
        )

        response = self.client.post(
            self.list_url, self.payload(doctor=non_doctor), format='json'
        )

        self.assertEqual(response.status_code, 400, response.data)
        self.assertFalse(CourseTeacher.objects.exists())

    def test_missing_or_soft_deleted_course_cannot_be_assigned(self):
        missing = self.client.post(
            self.list_url,
            {'course': '00000000-0000-0000-0000-000000000001',
             'doctor': str(self.doctor.pk)},
            format='json',
        )
        self.course.deleted_at = timezone.now()
        self.course.save(update_fields=('deleted_at',))
        deleted = self.client.post(
            self.list_url, self.payload(), format='json'
        )

        self.assertEqual(missing.status_code, 400, missing.data)
        self.assertEqual(deleted.status_code, 400, deleted.data)
        self.assertFalse(CourseTeacher.objects.exists())

    def test_only_one_responsible_assignment_is_allowed_per_course(self):
        self.client.post(self.list_url, self.payload(), format='json')

        response = self.client.post(
            self.list_url,
            self.payload(doctor=self.other_doctor),
            format='json',
        )

        self.assertEqual(response.status_code, 400, response.data)
        self.assertEqual(
            CourseTeacher.objects.filter(
                course=self.course,
                assignment_type=AssignmentType.RESPONSIBLE,
            ).count(),
            1,
        )

    def test_duplicate_doctor_course_pair_is_rejected_if_viewer_assignment_exists(self):
        self.create_assignment(assignment_type=AssignmentType.VIEWER)

        response = self.client.post(
            self.list_url, self.payload(), format='json'
        )

        self.assertEqual(response.status_code, 400, response.data)
        self.assertEqual(
            CourseTeacher.objects.filter(course=self.course).count(), 1
        )

    def test_multiple_viewers_can_be_assigned_to_the_same_course(self):
        self.create_assignment(assignment_type=AssignmentType.RESPONSIBLE)
        third_doctor = self.create_user(
            'assignment-doctor-3', 'دكتور ثالث', ['doctor']
        )
        first = self.client.post(
            self.list_url,
            self.payload(
                doctor=self.other_doctor,
                assignment_type=AssignmentType.VIEWER,
            ),
            format='json',
        )
        second = self.client.post(
            self.list_url,
            self.payload(
                doctor=third_doctor,
                assignment_type=AssignmentType.VIEWER,
            ),
            format='json',
        )

        self.assertEqual(first.status_code, 201, first.data)
        self.assertEqual(second.status_code, 201, second.data)
        self.assertEqual(first.data['assignment_type'], AssignmentType.VIEWER)
        self.assertEqual(second.data['assignment_type'], AssignmentType.VIEWER)
        self.assertEqual(
            CourseTeacher.objects.filter(
                course=self.course,
                assignment_type=AssignmentType.VIEWER,
            ).count(),
            2,
        )

    def test_duplicate_viewer_assignment_for_same_doctor_is_rejected(self):
        payload = self.payload(assignment_type=AssignmentType.VIEWER)
        first = self.client.post(self.list_url, payload, format='json')
        duplicate = self.client.post(self.list_url, payload, format='json')

        self.assertEqual(first.status_code, 201, first.data)
        self.assertEqual(duplicate.status_code, 400, duplicate.data)
        self.assertEqual(
            CourseTeacher.objects.filter(
                course=self.course,
                doctor=self.doctor,
                assignment_type=AssignmentType.VIEWER,
            ).count(),
            1,
        )

    def test_invalid_assignment_type_is_rejected(self):
        response = self.client.post(
            self.list_url,
            self.payload(assignment_type='editor'),
            format='json',
        )

        self.assertEqual(response.status_code, 400, response.data)
        self.assertFalse(CourseTeacher.objects.exists())

    def test_assignment_type_is_required(self):
        payload = self.payload()
        payload.pop('assignment_type')

        response = self.client.post(self.list_url, payload, format='json')

        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn('assignment_type', response.data)
        self.assertFalse(CourseTeacher.objects.exists())

    def test_admin_can_list_all_assignments_and_filter_by_doctor(self):
        first = self.create_assignment()
        viewer = self.create_assignment(
            doctor=self.other_doctor,
            assignment_type=AssignmentType.VIEWER,
        )
        other_course = self.create_course(
            code='ASSIGN102', name='مقرر ثان'
        )
        other = self.create_assignment(
            course=other_course,
            doctor=self.doctor,
            assignment_type=AssignmentType.VIEWER,
        )

        all_response = self.client.get(self.list_url)
        doctor_response = self.client.get(
            self.list_url, {'doctor': str(self.doctor.pk)}
        )

        self.assertEqual(all_response.status_code, 200, all_response.data)
        self.assertEqual(len(all_response.data), 3)
        self.assertEqual(
            {
                item['id']: item['assignment_type']
                for item in all_response.data
            }[str(viewer.pk)],
            AssignmentType.VIEWER,
        )
        self.assertEqual(doctor_response.status_code, 200, doctor_response.data)
        self.assertEqual(
            {item['id'] for item in doctor_response.data},
            {str(first.pk), str(other.pk)},
        )
        self.assertEqual(
            {item['assignment_type'] for item in doctor_response.data},
            {AssignmentType.RESPONSIBLE, AssignmentType.VIEWER},
        )

    def test_description_manager_can_read_all_assignments_but_cannot_manage_them(self):
        first = self.create_assignment()
        second_course = self.create_course(
            code='ASSIGN103', name='مقرر لمسؤول توصيف آخر'
        )
        second = self.create_assignment(
            course=second_course,
            doctor=self.other_doctor,
            assignment_type=AssignmentType.VIEWER,
        )
        self.client.force_authenticate(user=self.description_manager)

        list_response = self.client.get(self.list_url)
        filtered_response = self.client.get(
            self.list_url, {'doctor': str(self.other_doctor.pk)}
        )
        detail_response = self.client.get(self.detail_url(second))

        self.assertEqual(list_response.status_code, 200, list_response.data)
        self.assertEqual(
            {item['id'] for item in list_response.data},
            {str(first.pk), str(second.pk)},
        )
        self.assertEqual(filtered_response.status_code, 200, filtered_response.data)
        self.assertEqual(
            {item['id'] for item in filtered_response.data},
            {str(second.pk)},
        )
        self.assertEqual(detail_response.status_code, 200, detail_response.data)
        self.assertEqual(detail_response.data['doctor']['id'], str(self.other_doctor.pk))

        self.assertEqual(
            self.client.post(
                self.list_url,
                self.payload(course=second_course, doctor=self.doctor),
                format='json',
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.patch(
                self.detail_url(first),
                {'assignment_type': AssignmentType.VIEWER},
                format='json',
            ).status_code,
            403,
        )

    def test_doctor_can_list_only_own_assignments_and_cannot_filter_another_doctor(self):
        own_assignment = self.create_assignment()
        other_assignment = self.create_assignment(
            course=self.create_course(code='ASSIGN104'),
            doctor=self.other_doctor,
        )
        self.client.force_authenticate(user=self.doctor)

        response = self.client.get(
            self.list_url, {'doctor': str(self.doctor.pk)}
        )
        other_response = self.client.get(
            self.list_url, {'doctor': str(self.other_doctor.pk)}
        )
        unfiltered_response = self.client.get(self.list_url)

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(
            {item['id'] for item in response.data},
            {str(own_assignment.pk)},
        )
        self.assertEqual(
            response.data[0]['assignment_type'],
            AssignmentType.RESPONSIBLE,
        )
        self.assertEqual(
            response.data[0]['course']['college']['name'],
            self.college.name,
        )
        self.assertEqual(
            response.data[0]['course']['track']['name'],
            self.track.name,
        )
        self.assertEqual(
            response.data[0]['course']['level']['name'],
            self.level.name,
        )
        self.assertEqual(unfiltered_response.status_code, 200)
        self.assertEqual(
            {item['id'] for item in unfiltered_response.data},
            {str(own_assignment.pk)},
        )
        self.assertEqual(other_response.status_code, 403)
        self.assertNotIn(
            str(other_assignment.pk),
            {item['id'] for item in response.data},
        )

    def test_invalid_doctor_filter_is_rejected(self):
        response = self.client.get(self.list_url, {'doctor': 'invalid'})

        self.assertEqual(response.status_code, 400, response.data)

    def test_admin_can_change_responsible_doctor(self):
        assignment = self.create_assignment()

        response = self.client.patch(
            self.detail_url(assignment),
            {'doctor': str(self.other_doctor.pk)},
            format='json',
        )

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(
            response.data['doctor']['id'], str(self.other_doctor.pk)
        )
        assignment.refresh_from_db()
        self.assertEqual(assignment.doctor, self.other_doctor)
        self.assertEqual(assignment.assigned_by, self.admin)

    def test_admin_can_transfer_responsibility_to_viewer_without_changing_history(self):
        responsible = self.create_assignment()
        viewer = self.create_assignment(
            doctor=self.other_doctor,
            assignment_type=AssignmentType.VIEWER,
        )
        self.track.reviewer = self.doctor
        self.track.save(update_fields=('reviewer',))
        with _allow_submission_workflow_write():
            submission = SpecSubmission.objects.create(
                course=self.course,
                cycle_no=1,
                attempt_no=1,
                author=self.doctor,
                knowledge_measure='قياس المعرفة',
                skill_measure='قياس المهارة',
                competency_measure='قياس الكفاية',
                teaching_method='طريقة التدريس',
                exam_template='قالب الامتحان',
            )
        self.course.current_submission = submission
        self.course.spec_state = SpecState.PENDING
        self.course.cycle_no = 1
        self.course.save(
            update_fields=(
                'current_submission',
                'spec_state',
                'cycle_no',
            )
        )
        record_submission_decision(
            submission_id=submission.pk,
            decision=SpecSubmissionStatus.ACCEPTED,
            reviewer=self.doctor,
        )

        response = self.client.post(
            self.transfer_url(responsible),
            {'doctor': str(self.other_doctor.pk)},
            format='json',
        )

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['id'], str(viewer.pk))
        self.assertEqual(response.data['doctor']['id'], str(self.other_doctor.pk))
        self.assertEqual(
            response.data['assignment_type'], AssignmentType.RESPONSIBLE
        )
        self.assertFalse(CourseTeacher.objects.filter(pk=responsible.pk).exists())
        self.assertEqual(
            CourseTeacher.objects.filter(
                course=self.course,
                assignment_type=AssignmentType.RESPONSIBLE,
            ).count(),
            1,
        )
        self.course.refresh_from_db()
        self.assertEqual(self.course.current_submission_id, submission.pk)
        self.assertEqual(self.course.accepted_submission_id, submission.pk)
        self.assertEqual(self.course.spec_state, SpecState.ACCEPTED)
        self.assertEqual(self.course.cycle_no, 1)
        self.assertTrue(SpecSubmission.objects.filter(pk=submission.pk).exists())

    def test_only_admin_can_transfer_responsibility_and_source_must_be_responsible(self):
        responsible = self.create_assignment()
        viewer = self.create_assignment(
            course=self.create_course(code='ASSIGN105'),
            doctor=self.other_doctor,
            assignment_type=AssignmentType.VIEWER,
        )
        self.client.force_authenticate(user=self.description_manager)
        forbidden = self.client.post(
            self.transfer_url(responsible),
            {'doctor': str(self.other_doctor.pk)},
            format='json',
        )
        self.client.force_authenticate(user=self.admin)
        invalid_source = self.client.post(
            self.transfer_url(viewer),
            {'doctor': str(self.doctor.pk)},
            format='json',
        )

        self.assertEqual(forbidden.status_code, 403)
        self.assertEqual(invalid_source.status_code, 400, invalid_source.data)
        self.assertTrue(CourseTeacher.objects.filter(pk=responsible.pk).exists())
        self.assertTrue(CourseTeacher.objects.filter(pk=viewer.pk).exists())

    def test_reassignment_to_doctor_with_existing_course_assignment_is_rejected(self):
        assignment = self.create_assignment()
        self.create_assignment(
            doctor=self.other_doctor,
            assignment_type=AssignmentType.VIEWER,
        )

        response = self.client.patch(
            self.detail_url(assignment),
            {'doctor': str(self.other_doctor.pk)},
            format='json',
        )

        self.assertEqual(response.status_code, 400, response.data)
        assignment.refresh_from_db()
        self.assertEqual(assignment.doctor, self.doctor)

    def test_admin_can_cancel_assignment_without_deleting_course(self):
        assignment = self.create_assignment()

        response = self.client.delete(self.detail_url(assignment))

        self.assertEqual(response.status_code, 204)
        self.assertFalse(CourseTeacher.objects.filter(pk=assignment.pk).exists())
        self.assertTrue(Course.objects.filter(pk=self.course.pk).exists())

    def test_non_admin_cannot_manage_assignments_and_admin_password_change_is_ignored(self):
        assignment = self.create_assignment()
        self.client.force_authenticate(user=None)
        self.assertEqual(self.client.get(self.list_url).status_code, 401)

        doctor_client_user = self.create_user(
            'assignment-forbidden', 'دكتور ممنوع', ['doctor']
        )
        self.client.force_authenticate(user=doctor_client_user)
        self.assertEqual(self.client.get(self.list_url).status_code, 200)
        self.assertEqual(
            self.client.post(
                self.list_url,
                self.payload(course=self.create_course(code='ASSIGN103')),
                format='json',
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.patch(
                self.detail_url(assignment),
                {'doctor': str(self.other_doctor.pk)},
                format='json',
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.delete(self.detail_url(assignment)).status_code, 403
        )
        assignment.refresh_from_db()
        self.assertEqual(assignment.doctor, self.doctor)

    def test_admin_can_retrieve_single_course_assignment(self):
        self.client.force_authenticate(user=self.admin)
        assignment = self.create_assignment()
        response = self.client.get(self.detail_url(assignment))
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['id'], str(assignment.pk))
        self.assertEqual(response.data['doctor']['id'], str(self.doctor.pk))
        self.assertEqual(response.data['course']['id'], str(self.course.pk))

        # Non-admin cannot retrieve
        doctor_user = self.create_user(
            'assignment-retriever-doctor', 'دكتور ممنوع', ['doctor']
        )
        self.client.force_authenticate(user=doctor_user)
        self.assertEqual(self.client.get(self.detail_url(assignment)).status_code, 403)
