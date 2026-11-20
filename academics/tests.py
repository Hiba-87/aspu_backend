from decimal import Decimal

from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APITestCase
from rest_framework_simplejwt.tokens import RefreshToken

from accounts.models import CustomUser, Role

from .models import College, Course, CourseLevel, Department, Track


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

    def test_admin_required_to_change_password_cannot_manage_colleges(self):
        self.authenticate_as(['admin'], must_change_password=True)

        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 403)
        response = self.client.post(
            self.url, {'name': 'كلية مرفوضة'}, format='json'
        )
        self.assertEqual(response.status_code, 403)
        self.assertFalse(College.objects.filter(name='كلية مرفوضة').exists())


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

    def test_admin_can_manage_courses_without_changing_password_first(self):
        self.authenticate_as(['admin'], must_change_password=True)

        response = self.client.post(
            self.list_url, self.course_payload(), format='json'
        )

        self.assertEqual(response.status_code, 201, response.data)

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

    def test_admin_can_manage_tracks_without_changing_password_first(self):
        self.authenticate_as(['admin'], must_change_password=True)

        response = self.client.post(
            self.list_url, self.track_payload(), format='json'
        )

        self.assertEqual(response.status_code, 201, response.data)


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

    def test_admin_is_not_blocked_by_password_change_requirement(self):
        self.authenticate_as(['admin'], must_change_password=True)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200, response.data)
