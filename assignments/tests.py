from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APITestCase

from accounts.models import CustomUser, Role
from academics.models import College, Course, CourseLevel, Track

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
            must_change_password=True,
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

    def payload(self, course=None, doctor=None):
        return {
            'course': str((course or self.course).pk),
            'doctor': str((doctor or self.doctor).pk),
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

    def test_admin_can_list_all_assignments_and_filter_by_doctor(self):
        first = self.create_assignment()
        other_course = self.create_course(
            code='ASSIGN102', name='مقرر ثان'
        )
        other = self.create_assignment(
            course=other_course, doctor=self.other_doctor
        )

        all_response = self.client.get(self.list_url)
        doctor_response = self.client.get(
            self.list_url, {'doctor': str(self.doctor.pk)}
        )

        self.assertEqual(all_response.status_code, 200, all_response.data)
        self.assertEqual(len(all_response.data), 2)
        self.assertEqual(doctor_response.status_code, 200, doctor_response.data)
        self.assertEqual(
            [item['id'] for item in doctor_response.data], [str(first.pk)]
        )
        self.assertNotIn(
            str(other.pk), [item['id'] for item in doctor_response.data]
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
        self.assertEqual(self.client.get(self.list_url).status_code, 403)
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
