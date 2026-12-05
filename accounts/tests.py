from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APITestCase

from academics.models import (
    College,
    Course,
    CourseLevel,
    Department,
    SpecState,
    Track,
)
from assignments.models import AssignmentType, CourseTeacher

from .models import AcademicProfile, CustomUser, Role


class AuthenticationAPITests(APITestCase):
    def setUp(self):
        self.login_url = reverse('accounts:login')
        self.refresh_url = reverse('accounts:token-refresh')
        self.me_url = reverse('accounts:current-user')
        self.change_password_url = reverse('accounts:change-password')
        self.courses_url = reverse('academics:course-list-create')
        self.admin_role, _ = Role.objects.get_or_create(
            code='admin', defaults={'name': 'مدير النظام'}
        )
        self.doctor_role, _ = Role.objects.get_or_create(
            code='doctor', defaults={'name': 'الدكتور'}
        )
        self.reviewer_role, _ = Role.objects.get_or_create(
            code='reviewer', defaults={'name': 'المراجع الأكاديمي'}
        )
        self.manager_role, _ = Role.objects.get_or_create(
            code='description_manager',
            defaults={'name': 'مسؤول التوصيفات'},
        )

    def create_user(self, username, password='initial', **kwargs):
        user = CustomUser.objects.create_user(
            username=username,
            password=password,
            full_name=username.title(),
            **kwargs,
        )
        return user

    def login(self, username, password):
        response = self.client.post(
            self.login_url,
            {'username': username, 'password': password},
            format='json',
        )
        self.assertEqual(response.status_code, 200, response.data)
        return response.data

    def authorize(self, access_token):
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {access_token}')

    def test_login_returns_multiple_roles_and_rejects_soft_deleted_users(self):
        user = self.create_user('doctor')
        doctor_role, _ = Role.objects.get_or_create(
            code='doctor', defaults={'name': 'الدكتور'}
        )
        reviewer_role, _ = Role.objects.get_or_create(
            code='reviewer', defaults={'name': 'المراجع الأكاديمي'}
        )
        user.roles.add(doctor_role, reviewer_role)

        data = self.login('doctor', 'initial')
        self.assertTrue(data['user']['must_change_password'])
        self.assertEqual(
            [role['code'] for role in data['user']['roles']],
            ['doctor', 'reviewer'],
        )
        self.assertEqual(data['user']['id'], str(user.id))
        self.assertIn('access', data)
        self.assertIn('refresh', data)

        user.deleted_at = user.date_joined
        user.save(update_fields=['deleted_at'])
        response = self.client.post(
            self.login_url,
            {'username': 'doctor', 'password': 'initial'},
            format='json',
        )
        self.assertEqual(response.status_code, 401)
        self.authorize(data['access'])
        response = self.client.post(
            self.change_password_url,
            {'current_password': 'initial', 'new_password': 'simple'},
            format='json',
        )
        self.assertEqual(response.status_code, 401)

    def test_forced_password_change_needs_no_current_password_and_revokes_tokens(self):
        user = self.create_user('forced', must_change_password=True)
        tokens = self.login('forced', 'initial')

        self.authorize(tokens['access'])
        response = self.client.post(
            self.change_password_url,
            {'new_password': 'simple'},
            format='json',
        )
        self.assertEqual(response.status_code, 200, response.data)
        user.refresh_from_db()
        self.assertFalse(user.must_change_password)
        self.assertTrue(user.check_password('simple'))

        response = self.client.post(
            self.change_password_url,
            {'current_password': 'simple', 'new_password': 'another'},
            format='json',
        )
        self.assertEqual(response.status_code, 401)

        response = self.client.post(
            self.refresh_url, {'refresh': tokens['refresh']}, format='json'
        )
        self.assertEqual(response.status_code, 401)

    def test_optional_password_change_is_rejected_for_every_role(self):
        roles = (
            self.doctor_role,
            self.reviewer_role,
            self.manager_role,
            self.admin_role,
        )
        for index, role in enumerate(roles):
            with self.subTest(role=role.code):
                user = self.create_user(
                    f'optional-{index}',
                    must_change_password=False,
                )
                user.roles.add(role)
                self.client.force_authenticate(user=user)

                response = self.client.post(
                    self.change_password_url,
                    {
                        'current_password': 'initial',
                        'new_password': 'changed',
                    },
                    format='json',
                )

                self.assertEqual(response.status_code, 403, response.data)
                user.refresh_from_db()
                self.assertTrue(user.check_password('initial'))
                self.assertFalse(user.must_change_password)

    def test_forced_change_allows_me_and_protects_apis_until_completed(self):
        college = College.objects.create(name='كلية التغيير الإجباري')
        user = self.create_user(
            'forced-multirole',
            must_change_password=True,
        )
        user.roles.add(self.doctor_role, self.reviewer_role)
        user.roles.add(self.admin_role)
        AcademicProfile.objects.create(
            user=user,
            college=college,
            thesis_title='الأطروحة',
            general_specialization='عام',
            specific_specialization='دقيق',
        )

        tokens = self.login('forced-multirole', 'initial')
        self.authorize(tokens['access'])
        me_response = self.client.get(self.me_url)
        self.assertEqual(me_response.status_code, 200, me_response.data)
        self.assertTrue(me_response.data['must_change_password'])
        self.assertEqual(self.client.get(self.courses_url).status_code, 403)
        self.assertEqual(
            self.client.get(reverse('user-create')).status_code, 403
        )

        change_response = self.client.post(
            self.change_password_url,
            {'new_password': 'updated'},
            format='json',
        )
        self.assertEqual(change_response.status_code, 200, change_response.data)
        user.refresh_from_db()
        self.assertFalse(user.must_change_password)

        self.client.credentials()
        updated_tokens = self.login('forced-multirole', 'updated')
        self.authorize(updated_tokens['access'])
        self.assertEqual(self.client.get(self.courses_url).status_code, 200)
        self.assertEqual(
            self.client.get(reverse('user-create')).status_code, 200
        )
        self.assertEqual(
            set(user.roles.values_list('code', flat=True)),
            {'admin', 'doctor', 'reviewer'},
        )

    def test_only_admin_role_can_reset_password_and_reset_revokes_refresh(self):
        admin = self.create_user(
            'admin',
            must_change_password=False,
        )
        admin.roles.add(self.admin_role)
        target = self.create_user('target', must_change_password=False)
        target.roles.add(self.doctor_role, self.reviewer_role)
        college = College.objects.create(name='كلية الحساب المستهدف')
        AcademicProfile.objects.create(
            user=target,
            college=college,
            thesis_title='الأطروحة',
            general_specialization='عام',
            specific_specialization='دقيق',
        )
        target_tokens = self.login('target', 'initial')
        admin_tokens = self.login('admin', 'initial')
        reset_url = reverse(
            'accounts:reset-password', kwargs={'user_id': target.id}
        )

        self.authorize(admin_tokens['access'])
        self.assertEqual(
            self.client.get(reverse('user-create')).status_code, 200
        )
        response = self.client.post(
            reset_url, {'new_password': 'temporary'}, format='json'
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertNotIn('password', response.data)
        target.refresh_from_db()
        self.assertTrue(target.must_change_password)
        self.assertTrue(target.check_password('temporary'))

        response = self.client.post(
            self.refresh_url, {'refresh': target_tokens['refresh']}, format='json'
        )
        self.assertEqual(response.status_code, 401)

        self.authorize(target_tokens['access'])
        response = self.client.post(
            self.change_password_url,
            {'new_password': 'another'},
            format='json',
        )
        self.assertEqual(response.status_code, 401)

        self.client.credentials()
        reset_login = self.login('target', 'temporary')
        self.assertTrue(reset_login['user']['must_change_password'])
        self.authorize(reset_login['access'])
        self.assertEqual(self.client.get(self.me_url).status_code, 200)
        self.assertEqual(self.client.get(self.courses_url).status_code, 403)
        forced_change = self.client.post(
            self.change_password_url,
            {'new_password': 'after-reset'},
            format='json',
        )
        self.assertEqual(forced_change.status_code, 200, forced_change.data)
        self.assertNotIn('password', forced_change.data)
        target.refresh_from_db()
        self.assertFalse(target.must_change_password)
        self.client.credentials()
        changed_login = self.login('target', 'after-reset')
        self.authorize(changed_login['access'])
        self.assertEqual(self.client.get(self.courses_url).status_code, 200)
        self.assertEqual(
            set(target.roles.values_list('code', flat=True)),
            {'doctor', 'reviewer'},
        )

        reviewer, _ = Role.objects.get_or_create(
            code='reviewer', defaults={'name': 'المراجع الأكاديمي'}
        )
        non_admin = self.create_user(
            'non-admin',
            must_change_password=False,
        )
        non_admin.roles.add(reviewer)
        non_admin_tokens = self.login('non-admin', 'initial')
        self.authorize(non_admin_tokens['access'])
        response = self.client.post(
            reset_url, {'new_password': 'another'}, format='json'
        )
        self.assertEqual(response.status_code, 403)

    def test_admin_cannot_reset_own_password(self):
        admin = self.create_user(
            'admin-self-reset',
            must_change_password=False,
        )
        admin.roles.add(self.admin_role)
        tokens = self.login('admin-self-reset', 'initial')
        self.authorize(tokens['access'])

        response = self.client.post(
            reverse(
                'accounts:reset-password',
                kwargs={'user_id': admin.pk},
            ),
            {'new_password': 'not-allowed'},
            format='json',
        )

        self.assertEqual(response.status_code, 403, response.data)
        admin.refresh_from_db()
        self.assertTrue(admin.check_password('initial'))
        self.assertFalse(admin.must_change_password)

    def test_admin_forced_to_change_password_must_change_before_reset(self):
        admin = self.create_user('forced-admin', must_change_password=True)
        admin.roles.add(self.admin_role)
        target = self.create_user('forced-target')
        admin_tokens = self.login('forced-admin', 'initial')
        self.authorize(admin_tokens['access'])

        response = self.client.post(
            reverse('accounts:reset-password', kwargs={'user_id': target.id}),
            {'new_password': 'temporary'},
            format='json',
        )
        self.assertEqual(response.status_code, 403, response.data)
        target.refresh_from_db()
        self.assertFalse(target.check_password('temporary'))

        change_response = self.client.post(
            self.change_password_url,
            {'new_password': 'updated-admin'},
            format='json',
        )
        self.assertEqual(change_response.status_code, 200, change_response.data)
        admin.refresh_from_db()
        self.assertFalse(admin.must_change_password)

        self.client.credentials()
        updated_tokens = self.login('forced-admin', 'updated-admin')
        self.authorize(updated_tokens['access'])
        response = self.client.post(
            reverse('accounts:reset-password', kwargs={'user_id': target.id}),
            {'new_password': 'temporary'},
            format='json',
        )
        self.assertEqual(response.status_code, 200, response.data)
        target.refresh_from_db()
        self.assertTrue(target.must_change_password)

    def test_admin_can_complete_password_change_when_change_is_forced(self):
        admin = self.create_user(
            'admin-forced-change',
            must_change_password=True,
        )
        admin.roles.add(self.admin_role)
        tokens = self.login('admin-forced-change', 'initial')
        self.authorize(tokens['access'])
        self.assertEqual(self.client.get(self.me_url).status_code, 200)
        self.assertEqual(
            self.client.get(reverse('user-create')).status_code, 403
        )

        response = self.client.post(
            self.change_password_url,
            {'new_password': 'updated-admin'},
            format='json',
        )

        self.assertEqual(response.status_code, 200, response.data)
        admin.refresh_from_db()
        self.assertFalse(admin.must_change_password)
        self.assertTrue(admin.check_password('updated-admin'))

        self.client.credentials()
        updated_tokens = self.login('admin-forced-change', 'updated-admin')
        self.authorize(updated_tokens['access'])
        self.assertEqual(self.client.get(reverse('user-create')).status_code, 200)


class UserCreateAPITests(APITestCase):
    def setUp(self):
        self.url = reverse('user-create')
        self.college = College.objects.create(name='كلية الاختبار')
        self.roles = {
            role.code: role
            for role in Role.objects.filter(
                code__in=('admin', 'doctor', 'reviewer', 'description_manager')
            )
        }

    def login_as_admin(self):
        admin = CustomUser.objects.create_user(
            username='system-admin',
            password='admin-password',
            full_name='مدير النظام',
            must_change_password=False,
        )
        admin.roles.add(self.roles['admin'])
        response = self.client.post(
            reverse('accounts:login'),
            {'username': 'system-admin', 'password': 'admin-password'},
            format='json',
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.client.credentials(
            HTTP_AUTHORIZATION=f"Bearer {response.data['access']}"
        )

    def payload(self, username, roles, **extra):
        return {
            'username': username,
            'password': 'initial',
            'full_name': username.title(),
            'roles': roles,
            **extra,
        }

    def create_account(self, payload):
        response = self.client.post(self.url, payload, format='json')
        self.assertEqual(response.status_code, 201, response.data)
        return response.data

    def test_creates_doctor_reviewer_and_description_manager(self):
        self.login_as_admin()

        doctor_data = self.create_account(self.payload(
            'new-doctor',
            ['doctor'],
            college=str(self.college.pk),
            thesis_title='عنوان الأطروحة',
            general_specialization='اختصاص عام',
            specific_specialization='اختصاص دقيق',
        ))
        doctor = CustomUser.objects.get(username='new-doctor')
        self.assertTrue(doctor.must_change_password)
        self.assertNotIn('password', doctor_data)
        self.assertEqual(str(doctor_data['college']), str(self.college.pk))
        self.assertEqual(doctor.roles.count(), 1)
        self.assertTrue(doctor.check_password('initial'))
        self.assertEqual(doctor.academic_profile.thesis_title, 'عنوان الأطروحة')
        initial_login = self.client.post(
            reverse('accounts:login'),
            {'username': 'new-doctor', 'password': 'initial'},
            format='json',
        )
        self.assertEqual(initial_login.status_code, 200, initial_login.data)
        self.assertTrue(initial_login.data['user']['must_change_password'])

        reviewer_data = self.create_account(self.payload(
            'new-reviewer',
            ['reviewer'],
            college=str(self.college.pk),
        ))
        reviewer = CustomUser.objects.get(username='new-reviewer')
        self.assertEqual(
            [role['code'] for role in reviewer_data['roles']],
            ['reviewer'],
        )
        self.assertEqual(reviewer.academic_profile.college, self.college)
        self.assertEqual(reviewer.academic_profile.thesis_title, '')

        manager_data = self.create_account(self.payload(
            'new-manager',
            ['description_manager'],
        ))
        manager = CustomUser.objects.get(username='new-manager')
        self.assertIsNone(manager.academic_profile.college)
        self.assertEqual(
            [role['code'] for role in manager_data['roles']],
            ['description_manager'],
        )
        self.assertTrue(manager.must_change_password)

    def test_creates_user_with_doctor_and_reviewer_roles(self):
        self.login_as_admin()
        data = self.create_account(self.payload(
            'doctor-reviewer',
            ['doctor', 'reviewer'],
            college=str(self.college.pk),
            thesis_title='عنوان الأطروحة',
            general_specialization='اختصاص عام',
            specific_specialization='اختصاص دقيق',
        ))
        user = CustomUser.objects.get(username='doctor-reviewer')
        self.assertEqual(
            {role['code'] for role in data['roles']},
            {'doctor', 'reviewer'},
        )
        self.assertEqual(
            set(user.roles.values_list('code', flat=True)),
            {'doctor', 'reviewer'},
        )
        self.assertEqual(
            user.academic_profile.thesis_title, 'عنوان الأطروحة'
        )
        self.assertEqual(
            user.academic_profile.general_specialization, 'اختصاص عام'
        )
        self.assertEqual(
            user.academic_profile.specific_specialization, 'اختصاص دقيق'
        )

    def test_rejects_reviewer_without_college(self):
        self.login_as_admin()

        response = self.client.post(
            self.url,
            self.payload('reviewer-no-college-explicit', ['reviewer']),
            format='json',
        )

        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn('college', response.data)

    def test_rejects_missing_role_data_unknown_roles_and_admin_role(self):
        self.login_as_admin()

        cases = (
            self.payload('doctor-no-college', ['doctor']),
            self.payload(
                'doctor-no-thesis',
                ['doctor'],
                college=str(self.college.pk),
                general_specialization='اختصاص عام',
                specific_specialization='اختصاص دقيق',
            ),
            self.payload('reviewer-no-college', ['reviewer']),
            self.payload('unknown-role', ['not-a-role']),
            self.payload('new-admin', ['admin']),
        )
        for data in cases:
            with self.subTest(username=data['username']):
                response = self.client.post(self.url, data, format='json')
                self.assertEqual(response.status_code, 400, response.data)
                self.assertFalse(
                    CustomUser.objects.filter(username=data['username']).exists()
                )

    def test_rejects_duplicate_username(self):
        self.login_as_admin()
        CustomUser.objects.create_user(
            username='existing-user', password='initial', full_name='موجود'
        )
        response = self.client.post(
            self.url,
            self.payload('existing-user', ['description_manager']),
            format='json',
        )
        self.assertEqual(response.status_code, 400, response.data)

    def test_non_admin_cannot_create_users(self):
        user = CustomUser.objects.create_user(
            username='reviewer-user',
            password='reviewer-password',
            full_name='مراجع',
            must_change_password=False,
        )
        user.roles.add(self.roles['reviewer'])
        response = self.client.post(
            reverse('accounts:login'),
            {'username': 'reviewer-user', 'password': 'reviewer-password'},
            format='json',
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.client.credentials(
            HTTP_AUTHORIZATION=f"Bearer {response.data['access']}"
        )

        response = self.client.post(
            self.url,
            self.payload('unauthorized-user', ['description_manager']),
            format='json',
        )
        self.assertEqual(response.status_code, 403)
        self.assertFalse(
            CustomUser.objects.filter(username='unauthorized-user').exists()
        )


class DoctorListAPITests(APITestCase):
    def setUp(self):
        self.url = reverse('doctor-list')
        self.admin_role = self.get_role('admin')
        self.doctor_role = self.get_role('doctor')
        self.reviewer_role = self.get_role('reviewer')
        self.description_manager_role = self.get_role('description_manager')

    def get_role(self, code):
        role, _ = Role.objects.get_or_create(
            code=code, defaults={'name': code}
        )
        return role

    def create_user(self, username, full_name, roles=(), **kwargs):
        user = CustomUser.objects.create_user(
            username=username,
            password='test-password',
            full_name=full_name,
            **kwargs,
        )
        user.roles.add(*roles)
        return user

    def authenticate_as_admin(self, must_change_password=False):
        admin = self.create_user(
            'doctor-list-admin',
            'مدير النظام',
            roles=(self.admin_role,),
            must_change_password=must_change_password,
        )
        self.client.force_authenticate(user=admin)
        return admin

    def test_lists_doctor_and_multiple_role_accounts(self):
        self.authenticate_as_admin()
        doctor = self.create_user(
            'doctor-only', 'دكتور فقط', roles=(self.doctor_role,)
        )
        dual_role_doctor = self.create_user(
            'doctor-reviewer',
            'دكتور ومراجع',
            roles=(self.doctor_role, self.reviewer_role),
        )

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(
            [item['id'] for item in response.data],
            [
                str(user.pk)
                for user in sorted(
                    (doctor, dual_role_doctor),
                    key=lambda account: (account.full_name, account.username),
                )
            ],
        )
        for item in response.data:
            self.assertEqual(item['college'], None)
            self.assertTrue(item['is_active'])
            self.assertTrue(any(role['code'] == 'doctor' for role in item['roles']))
            self.assertEqual(item['thesis_title'], '')
            self.assertEqual(item['general_specialization'], '')
            self.assertEqual(item['specific_specialization'], '')
            self.assertEqual(item['course_assignments'], [])

    def test_excludes_users_without_doctor_role(self):
        self.authenticate_as_admin()
        self.create_user(
            'description-manager',
            'مسؤول توصيف',
            roles=(self.get_role('description_manager'),),
        )

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data, [])

    def test_includes_inactive_but_excludes_soft_deleted_doctors(self):
        self.authenticate_as_admin()
        deleted_doctor = self.create_user(
            'deleted-doctor', 'دكتور محذوف', roles=(self.doctor_role,)
        )
        deleted_doctor.deleted_at = timezone.now()
        deleted_doctor.save(update_fields=('deleted_at',))
        inactive_doctor = self.create_user(
            'inactive-doctor',
            'دكتور غير نشط',
            roles=(self.doctor_role,),
            is_active=False,
        )
        active_doctor = self.create_user(
            'active-doctor', 'دكتور نشط', roles=(self.doctor_role,)
        )

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200, response.data)
        doctors = {doctor['id']: doctor for doctor in response.data}
        self.assertEqual(
            set(doctors),
            {str(inactive_doctor.pk), str(active_doctor.pk)},
        )
        self.assertFalse(doctors[str(inactive_doctor.pk)]['is_active'])
        self.assertTrue(doctors[str(active_doctor.pk)]['is_active'])
        self.assertNotIn(str(deleted_doctor.pk), doctors)

    def test_unauthenticated_and_non_admin_users_are_forbidden(self):
        self.assertEqual(self.client.get(self.url).status_code, 401)

        non_admin = self.create_user(
            'non-admin-doctor',
            'دكتور غير مدير',
            roles=(self.doctor_role,),
            is_active=True,
        )
        self.client.force_authenticate(user=non_admin)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 403)

    def test_admin_cannot_list_doctors_before_changing_password(self):
        self.authenticate_as_admin(must_change_password=True)
        doctor = self.create_user(
            'listed-doctor', 'دكتور بالقائمة', roles=(self.doctor_role,)
        )

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 403, response.data)

    def test_admin_can_read_doctor_profile_with_academic_data_and_assignments(self):
        self.authenticate_as_admin()
        college = College.objects.create(name='كلية ملف الدكتور')
        level = CourseLevel.objects.create(name='مستوى ملف الدكتور')
        track = Track.objects.create(name='مسار ملف الدكتور', college=college)
        doctor = self.create_user(
            'doctor-profile',
            'دكتور الملف',
            roles=(self.doctor_role, self.reviewer_role),
            is_active=False,
        )
        AcademicProfile.objects.create(
            user=doctor,
            college=college,
            thesis_title='أطروحة الدكتور',
            general_specialization='اختصاص عام',
            specific_specialization='اختصاص دقيق',
        )
        prerequisite = Course.objects.create(
            code='PROFILE090',
            name='متطلب سابق',
            college=college,
            track=track,
            level=level,
        )
        course = Course.objects.create(
            code='PROFILE101',
            name='مقرر الدكتور',
            college=college,
            track=track,
            level=level,
            prerequisite=prerequisite,
            spec_state=SpecState.ACCEPTED,
            cycle_no=3,
        )
        viewer_course = Course.objects.create(
            code='PROFILE102',
            name='مقرر مشاهدة',
            college=college,
            track=track,
            level=level,
        )
        CourseTeacher.objects.create(
            course=course,
            doctor=doctor,
            assignment_type=AssignmentType.RESPONSIBLE,
        )
        CourseTeacher.objects.create(
            course=viewer_course,
            doctor=doctor,
            assignment_type=AssignmentType.VIEWER,
        )
        url = reverse('doctor-detail', args=[doctor.pk])

        response = self.client.get(url)

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['username'], doctor.username)
        self.assertEqual(response.data['full_name'], doctor.full_name)
        self.assertFalse(response.data['is_active'])
        self.assertEqual(
            {role['code'] for role in response.data['roles']},
            {'doctor', 'reviewer'},
        )
        self.assertEqual(response.data['college']['name'], college.name)
        self.assertEqual(response.data['thesis_title'], 'أطروحة الدكتور')
        self.assertEqual(
            response.data['general_specialization'], 'اختصاص عام'
        )
        assignments = {
            item['course']['id']: item
            for item in response.data['course_assignments']
        }
        assignment = assignments[str(course.pk)]
        viewer_assignment = assignments[str(viewer_course.pk)]
        self.assertEqual(assignment['assignment_type'], 'responsible')
        self.assertEqual(viewer_assignment['assignment_type'], 'viewer')
        self.assertEqual(assignment['course']['id'], str(course.pk))
        self.assertEqual(assignment['course']['college']['name'], college.name)
        self.assertEqual(assignment['course']['track']['name'], track.name)
        self.assertEqual(assignment['course']['spec_state'], SpecState.ACCEPTED)
        self.assertEqual(assignment['course']['cycle_no'], 3)
        self.assertEqual(
            assignment['course']['prerequisite']['id'], str(prerequisite.pk)
        )

    def test_description_manager_reads_all_doctors_academic_data_and_assignments(self):
        manager = self.create_user(
            'doctor-list-description-manager',
            'مسؤول التوصيفات',
            roles=(self.description_manager_role, self.reviewer_role),
            must_change_password=False,
        )
        first_college = College.objects.create(name='كلية دكتور أول')
        second_college = College.objects.create(name='كلية دكتور ثان')
        first_doctor = self.create_user(
            'managed-doctor-first',
            'دكتور أول',
            roles=(self.doctor_role, self.description_manager_role),
        )
        second_doctor = self.create_user(
            'managed-doctor-second',
            'دكتور ثان',
            roles=(self.doctor_role,),
        )
        inactive_doctor = self.create_user(
            'managed-doctor-inactive',
            'دكتور معطّل',
            roles=(self.doctor_role,),
            is_active=False,
        )
        deleted_doctor = self.create_user(
            'managed-doctor-deleted',
            'دكتور محذوف',
            roles=(self.doctor_role,),
        )
        deleted_doctor.deleted_at = timezone.now()
        deleted_doctor.save(update_fields=('deleted_at',))
        AcademicProfile.objects.create(
            user=first_doctor,
            college=first_college,
            thesis_title='عنوان الأطروحة',
            general_specialization='اختصاص عام',
            specific_specialization='اختصاص دقيق',
        )
        AcademicProfile.objects.create(user=second_doctor, college=second_college)
        level = CourseLevel.objects.create(name='مستوى دكتور', sort_order=1)
        track = Track.objects.create(name='مسار الدكتور', college=first_college)
        course = Course.objects.create(
            code='DOC101',
            name='مقرر الدكتور',
            college=first_college,
            track=track,
            level=level,
        )
        assignment = CourseTeacher.objects.create(
            course=course,
            doctor=first_doctor,
            assignment_type=AssignmentType.RESPONSIBLE,
        )
        inactive_assignment = CourseTeacher.objects.create(
            course=course,
            doctor=inactive_doctor,
            assignment_type=AssignmentType.VIEWER,
        )
        self.client.force_authenticate(user=manager)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(
            {item['id'] for item in response.data},
            {
                str(first_doctor.pk),
                str(second_doctor.pk),
                str(inactive_doctor.pk),
            },
        )
        first_data = next(
            item for item in response.data
            if item['id'] == str(first_doctor.pk)
        )
        self.assertEqual(
            first_data['college'],
            {'id': str(first_college.pk), 'name': first_college.name},
        )
        self.assertEqual(first_data['thesis_title'], 'عنوان الأطروحة')
        self.assertEqual(
            first_data['general_specialization'], 'اختصاص عام'
        )
        self.assertEqual(
            first_data['specific_specialization'], 'اختصاص دقيق'
        )
        self.assertEqual(
            first_data['course_assignments'][0]['id'], str(assignment.pk)
        )
        self.assertEqual(
            first_data['course_assignments'][0]['assignment_type'],
            AssignmentType.RESPONSIBLE,
        )
        self.assertEqual(
            first_data['course_assignments'][0]['course']['college']['name'],
            first_college.name,
        )
        self.assertTrue(first_data['is_active'])
        inactive_data = next(
            item for item in response.data
            if item['id'] == str(inactive_doctor.pk)
        )
        self.assertFalse(inactive_data['is_active'])
        self.assertEqual(
            inactive_data['course_assignments'][0]['id'],
            str(inactive_assignment.pk),
        )

        self.assertEqual(self.client.get(reverse('user-create')).status_code, 403)
        self.assertEqual(
            self.client.post(self.url, {}, format='json').status_code,
            405,
        )
        self.assertEqual(
            self.client.patch(
                reverse('user-college-update', args=[first_doctor.pk]),
                {'full_name': 'تعديل غير مصرح'},
                format='json',
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.patch(
                reverse('user-college-update', args=[inactive_doctor.pk]),
                {'is_active': True},
                format='json',
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.get(
                reverse('doctor-detail', args=[first_doctor.pk])
            ).status_code,
            403,
        )


class ReviewerListAPITests(APITestCase):
    def setUp(self):
        self.url = reverse('reviewer-list')
        self.admin_role = self.get_role('admin')
        self.reviewer_role = self.get_role('reviewer')

    def get_role(self, code):
        role, _ = Role.objects.get_or_create(
            code=code, defaults={'name': code}
        )
        return role

    def create_user(self, username, full_name, roles=(), **kwargs):
        user = CustomUser.objects.create_user(
            username=username,
            password='test-password',
            full_name=full_name,
            **kwargs,
        )
        user.roles.add(*roles)
        return user

    def authenticate_as_admin(self):
        admin = self.create_user(
            'reviewer-list-admin',
            'مدير النظام',
            roles=(self.admin_role,),
            must_change_password=False,
        )
        self.client.force_authenticate(user=admin)

    def test_lists_assigned_unassigned_and_multi_role_reviewers_once(self):
        self.authenticate_as_admin()
        college = College.objects.create(name='كلية المراجعين')
        track = Track.objects.create(name='مسار مراجع', college=college)
        assigned_reviewer = self.create_user(
            'assigned-reviewer',
            'مراجع مكلف',
            roles=(self.reviewer_role,),
        )
        unassigned_multi_role_reviewer = self.create_user(
            'unassigned-reviewer',
            'مراجع غير مكلف',
            roles=(self.reviewer_role, self.get_role('doctor')),
        )
        AcademicProfile.objects.create(
            user=assigned_reviewer, college=college
        )
        AcademicProfile.objects.create(
            user=unassigned_multi_role_reviewer, college=college
        )
        track.reviewer = assigned_reviewer
        track.save(update_fields=('reviewer',))

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200, response.data)
        expected_users = sorted(
            (assigned_reviewer, unassigned_multi_role_reviewer),
            key=lambda user: (user.full_name, user.username),
        )
        self.assertEqual(
            response.data,
            [
                {
                    'id': str(user.pk),
                    'full_name': user.full_name,
                    'username': user.username,
                    'roles': [
                        {'code': role.code, 'name': role.name}
                        for role in user.roles.order_by('code')
                    ],
                    'college': {
                        'id': str(college.pk),
                        'name': college.name,
                    },
                    'is_active': user.is_active,
                }
                for user in expected_users
            ],
        )

    def test_excludes_users_without_reviewer_role(self):
        self.authenticate_as_admin()
        self.create_user(
            'doctor-only', 'دكتور فقط', roles=(self.get_role('doctor'),)
        )

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data, [])

    def test_includes_reviewer_without_profile_with_null_college(self):
        self.authenticate_as_admin()
        reviewer = self.create_user(
            'reviewer-without-profile',
            'مراجع بلا ملف',
            roles=(self.reviewer_role,),
        )

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(
            response.data,
            [{
                'id': str(reviewer.pk),
                'full_name': reviewer.full_name,
                'username': reviewer.username,
                'roles': [
                    {'code': 'reviewer', 'name': self.reviewer_role.name}
                ],
                'college': None,
                'is_active': True,
            }],
        )

    def test_includes_inactive_but_excludes_soft_deleted_reviewers(self):
        self.authenticate_as_admin()
        deleted_reviewer = self.create_user(
            'deleted-reviewer',
            'مراجع محذوف',
            roles=(self.reviewer_role,),
        )
        deleted_reviewer.deleted_at = timezone.now()
        deleted_reviewer.save(update_fields=('deleted_at',))
        inactive_reviewer = self.create_user(
            'inactive-reviewer',
            'مراجع غير نشط',
            roles=(self.reviewer_role,),
            is_active=False,
        )
        college = College.objects.create(name='كلية المراجع النشط')
        active_reviewer = self.create_user(
            'active-reviewer', 'مراجع نشط', roles=(self.reviewer_role,)
        )
        AcademicProfile.objects.create(
            user=active_reviewer, college=college
        )

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200, response.data)
        reviewers = {reviewer['id']: reviewer for reviewer in response.data}
        self.assertEqual(
            set(reviewers),
            {str(active_reviewer.pk), str(inactive_reviewer.pk)},
        )
        self.assertFalse(reviewers[str(inactive_reviewer.pk)]['is_active'])
        self.assertTrue(reviewers[str(active_reviewer.pk)]['is_active'])
        self.assertNotIn(str(deleted_reviewer.pk), reviewers)
        self.assertEqual(
            reviewers[str(active_reviewer.pk)]['college'],
            {'id': str(college.pk), 'name': college.name},
        )

    def test_admin_can_read_reviewer_profile_and_multi_role_assignments(self):
        self.authenticate_as_admin()
        college = College.objects.create(name='كلية ملف المراجع')
        department = Department.objects.create(
            name='قسم ملف المراجع', college=college
        )
        level = CourseLevel.objects.create(name='مستوى ملف المراجع')
        track = Track.objects.create(
            name='مسار ملف المراجع',
            college=college,
            department=department,
        )
        reviewer = self.create_user(
            'reviewer-profile',
            'مراجع ودكتور',
            roles=(self.reviewer_role, self.get_role('doctor')),
        )
        AcademicProfile.objects.create(
            user=reviewer,
            college=college,
            general_specialization='اختصاص المراجع',
        )
        track.reviewer = reviewer
        track.save(update_fields=('reviewer',))
        course = Course.objects.create(
            code='REVIEW101',
            name='مقرر ضمن مسار المراجع',
            college=college,
            track=track,
            department=department,
            level=level,
            spec_state=SpecState.REJECTED,
            cycle_no=2,
        )
        other_track = Track.objects.create(
            name='مسار الدكتور خارج تكليف المراجعة',
            college=college,
        )
        doctor_course = Course.objects.create(
            code='DOCTOR102',
            name='مقرر الدكتور خارج المسار',
            college=college,
            track=other_track,
            level=level,
        )
        CourseTeacher.objects.create(
            course=doctor_course,
            doctor=reviewer,
            assignment_type=AssignmentType.RESPONSIBLE,
        )

        response = self.client.get(
            reverse('reviewer-detail', args=[reviewer.pk])
        )

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['username'], reviewer.username)
        self.assertTrue(response.data['is_active'])
        self.assertEqual(
            {role['code'] for role in response.data['roles']},
            {'doctor', 'reviewer'},
        )
        self.assertEqual(response.data['college']['name'], college.name)
        self.assertEqual(
            response.data['general_specialization'], 'اختصاص المراجع'
        )
        self.assertEqual(response.data['track']['id'], str(track.pk))
        self.assertEqual(
            response.data['track']['department']['name'], department.name
        )
        self.assertEqual(len(response.data['track']['courses']), 1)
        course_data = response.data['track']['courses'][0]
        self.assertEqual(course_data['id'], str(course.pk))
        self.assertEqual(course_data['spec_state'], SpecState.REJECTED)
        self.assertEqual(course_data['cycle_no'], 2)
        self.assertEqual(
            course_data['responsible_doctor'], None
        )
        doctor_response = self.client.get(
            reverse('doctor-detail', args=[reviewer.pk])
        )
        self.assertEqual(doctor_response.status_code, 200, doctor_response.data)
        self.assertEqual(
            {
                assignment['course']['id']
                for assignment in doctor_response.data['course_assignments']
            },
            {str(doctor_course.pk)},
        )
        manager = self.create_user(
            'reviewer-profile-description-manager',
            'مسؤول التوصيفات',
            roles=(self.get_role('description_manager'),),
        )
        self.client.force_authenticate(user=manager)
        self.assertEqual(
            self.client.get(
                reverse('reviewer-detail', args=[reviewer.pk])
            ).status_code,
            403,
        )

    def test_unauthenticated_and_non_admin_users_are_forbidden(self):
        self.assertEqual(self.client.get(self.url).status_code, 401)

        user = self.create_user(
            'non-admin-reviewer',
            'مراجع غير مدير',
            roles=(self.reviewer_role,),
        )
        self.client.force_authenticate(user=user)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 403)


class ReviewerCollegeUpdateAPITests(APITestCase):
    def setUp(self):
        self.admin_role = self.get_role('admin')
        self.reviewer_role = self.get_role('reviewer')
        self.doctor_role = self.get_role('doctor')
        self.college = College.objects.create(name='كلية تحديث المراجع')
        self.other_college = College.objects.create(
            name='كلية أخرى لتحديث المراجع'
        )
        self.admin = self.create_user(
            'reviewer-college-admin',
            'مدير النظام',
            (self.admin_role,),
            must_change_password=False,
        )
        self.client.force_authenticate(user=self.admin)

    def get_role(self, code):
        role, _ = Role.objects.get_or_create(
            code=code, defaults={'name': code}
        )
        return role

    def create_user(self, username, full_name, roles=(), **kwargs):
        user = CustomUser.objects.create_user(
            username=username,
            password='test-password',
            full_name=full_name,
            **kwargs,
        )
        user.roles.add(*roles)
        return user

    def update_url(self, user):
        return reverse('user-college-update', kwargs={'user_id': user.pk})

    def test_admin_can_set_college_for_reviewer_missing_profile(self):
        reviewer = self.create_user(
            'reviewer-needs-college',
            'مراجع بلا ملف',
            (self.reviewer_role,),
        )

        response = self.client.patch(
            self.update_url(reviewer),
            {'college': str(self.college.pk)},
            format='json',
        )

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(
            response.data['college'],
            {'id': str(self.college.pk), 'name': self.college.name},
        )
        reviewer.refresh_from_db()
        self.assertEqual(reviewer.academic_profile.college, self.college)

    def test_updating_multi_role_reviewer_preserves_doctor_data_and_roles(self):
        reviewer = self.create_user(
            'doctor-reviewer-update',
            'دكتور ومراجع',
            (self.doctor_role, self.reviewer_role),
        )
        profile = AcademicProfile.objects.create(
            user=reviewer,
            college=self.college,
            thesis_title='الأطروحة',
            general_specialization='اختصاص عام',
            specific_specialization='اختصاص دقيق',
        )

        response = self.client.patch(
            self.update_url(reviewer),
            {'college': str(self.other_college.pk)},
            format='json',
        )

        self.assertEqual(response.status_code, 200, response.data)
        profile.refresh_from_db()
        self.assertEqual(profile.college, self.other_college)
        self.assertEqual(profile.thesis_title, 'الأطروحة')
        self.assertEqual(profile.general_specialization, 'اختصاص عام')
        self.assertEqual(profile.specific_specialization, 'اختصاص دقيق')
        self.assertEqual(
            set(reviewer.roles.values_list('code', flat=True)),
            {'doctor', 'reviewer'},
        )

    def test_assigned_reviewer_can_be_completed_only_with_track_college(self):
        reviewer = self.create_user(
            'assigned-reviewer-needs-college',
            'مراجع مكلف بلا كلية',
            (self.reviewer_role,),
        )
        track = Track.objects.create(
            name='مسار لمراجع بلا كلية', college=self.college, reviewer=reviewer
        )

        wrong_college_response = self.client.patch(
            self.update_url(reviewer),
            {'college': str(self.other_college.pk)},
            format='json',
        )
        self.assertEqual(wrong_college_response.status_code, 400)
        self.assertIn('college', wrong_college_response.data)

        valid_response = self.client.patch(
            self.update_url(reviewer),
            {'college': str(self.college.pk)},
            format='json',
        )
        self.assertEqual(valid_response.status_code, 200, valid_response.data)
        reviewer.refresh_from_db()
        self.assertEqual(reviewer.academic_profile.college, track.college)

    def test_user_update_accepts_other_roles_but_requires_admin(self):
        non_reviewer = self.create_user(
            'not-a-reviewer', 'دكتور', (self.doctor_role,)
        )
        AcademicProfile.objects.create(
            user=non_reviewer,
            thesis_title='عنوان الأطروحة',
            general_specialization='اختصاص عام',
            specific_specialization='اختصاص دقيق',
        )
        response = self.client.patch(
            self.update_url(non_reviewer),
            {'college': str(self.college.pk)},
            format='json',
        )
        self.assertEqual(response.status_code, 200, response.data)

        self.client.force_authenticate(user=None)
        self.assertEqual(
            self.client.patch(
                self.update_url(non_reviewer),
                {'college': str(self.college.pk)},
                format='json',
            ).status_code,
            401,
        )

        non_admin = self.create_user(
            'reviewer-without-admin',
            'مراجع',
            (self.reviewer_role,),
        )
        self.client.force_authenticate(user=non_admin)
        self.assertEqual(
            self.client.patch(
                self.update_url(non_admin),
                {'college': str(self.college.pk)},
                format='json',
            ).status_code,
            403,
        )


class UserManagementAPITests(APITestCase):
    def setUp(self):
        self.list_url = reverse('user-create')
        self.admin_role = self.get_role('admin')
        self.doctor_role = self.get_role('doctor')
        self.reviewer_role = self.get_role('reviewer')
        self.manager_role = self.get_role('description_manager')
        self.college = College.objects.create(name='كلية إدارة المستخدمين')
        self.other_college = College.objects.create(
            name='كلية أخرى لإدارة المستخدمين'
        )
        self.admin = self.create_user(
            'user-management-admin',
            'مدير النظام',
            roles=(self.admin_role,),
            must_change_password=False,
        )
        self.client.force_authenticate(user=self.admin)

    def get_role(self, code):
        role, _ = Role.objects.get_or_create(
            code=code, defaults={'name': code}
        )
        return role

    def create_user(self, username, full_name, roles=(), **kwargs):
        user = CustomUser.objects.create_user(
            username=username,
            password='test-password',
            full_name=full_name,
            **kwargs,
        )
        user.roles.add(*roles)
        return user

    def detail_url(self, user):
        return reverse('user-college-update', kwargs={'user_id': user.pk})

    def test_lists_users_with_roles_status_college_and_academic_data(self):
        multi_role_user = self.create_user(
            'doctor-reviewer-list',
            'دكتور ومراجع',
            roles=(self.doctor_role, self.reviewer_role),
        )
        AcademicProfile.objects.create(
            user=multi_role_user,
            college=self.college,
            thesis_title='عنوان الأطروحة',
            general_specialization='اختصاص عام',
            specific_specialization='اختصاص دقيق',
        )
        inactive_user = self.create_user(
            'inactive-manager',
            'مسؤول غير نشط',
            roles=(self.manager_role,),
            is_active=False,
        )
        deleted_user = self.create_user(
            'deleted-manager',
            'مسؤول محذوف',
            roles=(self.manager_role,),
        )
        deleted_user.deleted_at = timezone.now()
        deleted_user.save(update_fields=('deleted_at',))

        response = self.client.get(self.list_url)

        self.assertEqual(response.status_code, 200, response.data)
        results = {item['id']: item for item in response.data}
        response_ids = [item['id'] for item in response.data]
        self.assertEqual(len(response_ids), len(set(response_ids)))
        self.assertIn(str(multi_role_user.pk), results)
        self.assertIn(str(inactive_user.pk), results)
        self.assertNotIn(str(deleted_user.pk), results)
        self.assertEqual(
            [role['code'] for role in results[str(multi_role_user.pk)]['roles']],
            ['doctor', 'reviewer'],
        )
        self.assertEqual(
            results[str(multi_role_user.pk)]['college'],
            {'id': str(self.college.pk), 'name': self.college.name},
        )
        self.assertEqual(
            results[str(multi_role_user.pk)]['thesis_title'],
            'عنوان الأطروحة',
        )
        self.assertEqual(
            results[str(multi_role_user.pk)]['general_specialization'],
            'اختصاص عام',
        )
        self.assertEqual(
            results[str(multi_role_user.pk)]['specific_specialization'],
            'اختصاص دقيق',
        )
        self.assertFalse(results[str(inactive_user.pk)]['is_active'])
        self.assertNotIn('password', results[str(multi_role_user.pk)])

    def test_patch_updates_identity_roles_and_college_without_losing_profile(self):
        user = self.create_user(
            'doctor-reviewer-before',
            'الاسم السابق',
            roles=(self.doctor_role,),
        )
        profile = AcademicProfile.objects.create(
            user=user,
            college=self.college,
            thesis_title='الأطروحة',
            general_specialization='الاختصاص العام',
            specific_specialization='الاختصاص الدقيق',
        )

        response = self.client.patch(
            self.detail_url(user),
            {
                'full_name': 'الاسم الجديد',
                'username': 'doctor-reviewer-after',
                'roles': ['doctor', 'reviewer'],
                'college': str(self.other_college.pk),
            },
            format='json',
        )

        self.assertEqual(response.status_code, 200, response.data)
        user.refresh_from_db()
        profile.refresh_from_db()
        self.assertEqual(user.full_name, 'الاسم الجديد')
        self.assertEqual(user.username, 'doctor-reviewer-after')
        self.assertEqual(
            set(user.roles.values_list('code', flat=True)),
            {'doctor', 'reviewer'},
        )
        self.assertEqual(profile.college, self.other_college)
        self.assertEqual(profile.thesis_title, 'الأطروحة')
        self.assertEqual(profile.general_specialization, 'الاختصاص العام')
        self.assertEqual(profile.specific_specialization, 'الاختصاص الدقيق')

    def test_patch_rejects_duplicate_username_invalid_role_and_missing_doctor_data(self):
        existing = self.create_user(
            'existing-account', 'حساب موجود', roles=(self.manager_role,)
        )
        target = self.create_user(
            'target-account', 'الحساب المستهدف', roles=(self.manager_role,)
        )

        duplicate = self.client.patch(
            self.detail_url(target),
            {'username': existing.username},
            format='json',
        )
        invalid_role = self.client.patch(
            self.detail_url(target),
            {'roles': ['unknown-role']},
            format='json',
        )
        missing_doctor_data = self.client.patch(
            self.detail_url(target),
            {
                'roles': ['doctor'],
                'college': str(self.college.pk),
            },
            format='json',
        )

        self.assertEqual(duplicate.status_code, 400, duplicate.data)
        self.assertEqual(invalid_role.status_code, 400, invalid_role.data)
        self.assertEqual(
            missing_doctor_data.status_code, 400, missing_doctor_data.data
        )

    def test_patch_and_put_cannot_change_password(self):
        target = self.create_user(
            'password-update-target',
            'مستخدم لاختبار كلمة المرور',
            roles=(self.manager_role,),
        )
        for field in (
            'password',
            'new_password',
            'passwd',
            'must_change_password',
        ):
            with self.subTest(field=field):
                response = self.client.patch(
                    self.detail_url(target),
                    {field: 'unauthorized-change'},
                    format='json',
                )
                self.assertEqual(response.status_code, 400, response.data)
                target.refresh_from_db()
                self.assertTrue(target.check_password('test-password'))

        put_response = self.client.put(
            self.detail_url(target),
            {'password': 'unauthorized-change'},
            format='json',
        )
        self.assertEqual(put_response.status_code, 405, put_response.data)
        target.refresh_from_db()
        self.assertTrue(target.check_password('test-password'))

    def test_patch_preserves_admin_role_and_existing_reviewer_college_behavior(self):
        admin_role_removal = self.client.patch(
            self.detail_url(self.admin),
            {'roles': ['description_manager']},
            format='json',
        )
        self.assertEqual(admin_role_removal.status_code, 400)
        self.assertTrue(self.admin.roles.filter(code='admin').exists())

        reviewer = self.create_user(
            'reviewer-legacy-patch',
            'مراجع للتعديل',
            roles=(self.reviewer_role,),
        )
        legacy_patch = self.client.patch(
            self.detail_url(reviewer),
            {'college': str(self.college.pk)},
            format='json',
        )
        self.assertEqual(legacy_patch.status_code, 200, legacy_patch.data)
        reviewer.refresh_from_db()
        self.assertEqual(reviewer.academic_profile.college, self.college)

    def test_delete_soft_deletes_account_and_preserves_profile(self):
        user = self.create_user(
            'user-to-delete', 'حساب للحذف', roles=(self.manager_role,)
        )
        profile = AcademicProfile.objects.create(
            user=user, college=self.college
        )

        response = self.client.delete(self.detail_url(user))

        self.assertEqual(response.status_code, 204)
        user.refresh_from_db()
        profile.refresh_from_db()
        listing = self.client.get(self.list_url)
        self.assertFalse(user.is_active)
        self.assertIsNotNone(user.deleted_at)
        self.assertEqual(profile.college, self.college)
        self.assertNotIn(
            str(user.pk), [item['id'] for item in listing.data]
        )

    def test_delete_blocks_last_admin_and_active_assignments(self):
        admin_response = self.client.delete(self.detail_url(self.admin))
        self.assertEqual(admin_response.status_code, 400, admin_response.data)
        self.assertIsNone(self.admin.deleted_at)

        reviewer = self.create_user(
            'assigned-reviewer-delete',
            'مراجع مكلف',
            roles=(self.reviewer_role,),
        )
        AcademicProfile.objects.create(user=reviewer, college=self.college)
        track = Track.objects.create(
            name='مسار لمراجع التكليف', college=self.college,
            reviewer=reviewer,
        )
        role_removal = self.client.patch(
            self.detail_url(reviewer),
            {'roles': ['description_manager']},
            format='json',
        )
        self.assertEqual(role_removal.status_code, 400, role_removal.data)
        reviewer_response = self.client.delete(self.detail_url(reviewer))
        self.assertEqual(reviewer_response.status_code, 400)
        self.assertTrue(Track.objects.filter(pk=track.pk).exists())
        self.assertIsNone(reviewer.deleted_at)

        doctor = self.create_user(
            'assigned-doctor-delete',
            'دكتور مكلف',
            roles=(self.doctor_role,),
        )
        AcademicProfile.objects.create(
            user=doctor,
            college=self.college,
            thesis_title='الأطروحة',
            general_specialization='عام',
            specific_specialization='دقيق',
        )
        level = CourseLevel.objects.create(
            name='مستوى إدارة المستخدمين', sort_order=1
        )
        course = Course.objects.create(
            code='USERDEL101',
            name='مقرر مرتبط بالمستخدم',
            college=self.college,
            track=Track.objects.create(
                name='مسار مقرر المستخدم', college=self.college
            ),
            level=level,
        )
        CourseTeacher.objects.create(
            course=course,
            doctor=doctor,
            assignment_type=AssignmentType.RESPONSIBLE,
            assigned_by=self.admin,
        )
        doctor_role_removal = self.client.patch(
            self.detail_url(doctor),
            {'roles': ['description_manager']},
            format='json',
        )
        self.assertEqual(
            doctor_role_removal.status_code, 400, doctor_role_removal.data
        )
        doctor_response = self.client.delete(self.detail_url(doctor))
        self.assertEqual(doctor_response.status_code, 400)
        doctor.refresh_from_db()
        self.assertIsNone(doctor.deleted_at)

    def test_management_endpoints_require_admin_and_forced_change_blocks_admin(self):
        self.client.force_authenticate(user=None)
        self.assertEqual(self.client.get(self.list_url).status_code, 401)

        regular_user = self.create_user(
            'regular-management-user',
            'مستخدم عادي',
            roles=(self.manager_role,),
        )
        self.client.force_authenticate(user=regular_user)
        self.assertEqual(self.client.get(self.list_url).status_code, 403)
        self.assertEqual(
            self.client.patch(
                self.detail_url(regular_user),
                {'full_name': 'تغيير غير مصرح'},
                format='json',
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.delete(self.detail_url(regular_user)).status_code,
            403,
        )

        self.admin.must_change_password = True
        self.admin.save(update_fields=('must_change_password',))
        self.client.force_authenticate(user=self.admin)
        response = self.client.post(
            self.list_url,
            {
                'username': 'manager-created-with-admin-password-pending',
                'password': 'initial',
                'full_name': 'مسؤول جديد',
                'roles': ['description_manager'],
            },
            format='json',
        )
        self.assertEqual(response.status_code, 403, response.data)
        self.assertFalse(
            CustomUser.objects.filter(
                username='manager-created-with-admin-password-pending'
            ).exists()
        )


class DjangoAdminPasswordAccessTests(APITestCase):
    def setUp(self):
        self.admin_role, _ = Role.objects.get_or_create(
            code='admin', defaults={'name': 'مدير النظام'}
        )
        self.target = CustomUser.objects.create_user(
            username='django-admin-password-target',
            password='initial',
            full_name='مستخدم مستهدف',
        )
        self.password_url = reverse(
            'admin:auth_user_password_change',
            args=[self.target.pk],
        )

    def create_staff_user(self, username, is_application_admin=False):
        user = CustomUser.objects.create_user(
            username=username,
            password='initial',
            full_name=username,
            is_staff=True,
            is_superuser=True,
        )
        if is_application_admin:
            user.roles.add(self.admin_role)
        return user

    def test_staff_without_admin_role_cannot_change_user_passwords(self):
        staff_user = self.create_staff_user('staff-without-admin-role')
        self.client.force_login(staff_user)

        response = self.client.get(self.password_url)
        add_response = self.client.get(
            reverse('admin:accounts_customuser_add')
        )

        self.assertEqual(response.status_code, 403)
        self.assertEqual(add_response.status_code, 403)

    def test_admin_role_must_use_policy_compliant_reset_endpoint(self):
        admin = self.create_staff_user(
            'application-admin',
            is_application_admin=True,
        )
        self.client.force_login(admin)

        other_user_response = self.client.get(self.password_url)
        add_user_response = self.client.get(
            reverse('admin:accounts_customuser_add')
        )
        change_user_response = self.client.get(
            reverse(
                'admin:accounts_customuser_change',
                args=[self.target.pk],
            )
        )

        self.assertEqual(other_user_response.status_code, 403)
        self.assertEqual(add_user_response.status_code, 200)
        self.assertIn(
            'must_change_password',
            change_user_response.context['adminform'].readonly_fields,
        )


class CurrentUserMeAPITests(APITestCase):
    def setUp(self):
        self.url = reverse('accounts:current-user')
        self.college = College.objects.create(name='كلية الهندسة للمستخدم')
        self.admin_role, _ = Role.objects.get_or_create(
            code='admin', defaults={'name': 'مدير النظام'}
        )
        self.doctor_role, _ = Role.objects.get_or_create(
            code='doctor', defaults={'name': 'الدكتور'}
        )

    def test_unauthenticated_user_cannot_access_me(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 401)

    def test_admin_me_endpoint_returns_data_without_college(self):
        admin = CustomUser.objects.create_user(
            username='my-admin',
            password='initial-password',
            full_name='مدير الاختبار',
            must_change_password=False,
        )
        admin.roles.add(self.admin_role)
        self.client.force_authenticate(user=admin)

        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['username'], 'my-admin')
        self.assertEqual(response.data['full_name'], 'مدير الاختبار')
        self.assertFalse(response.data['must_change_password'])
        self.assertIsNone(response.data['college'])
        self.assertEqual(
            [r['code'] for r in response.data['roles']], ['admin']
        )

    def test_doctor_with_college_returns_college_details(self):
        doctor = CustomUser.objects.create_user(
            username='my-doctor',
            password='initial-password',
            full_name='دكتور الاختبار',
            must_change_password=False,
        )
        doctor.roles.add(self.doctor_role)
        AcademicProfile.objects.create(
            user=doctor,
            college=self.college,
            thesis_title='أطروحة الدكتور',
            general_specialization='عام',
            specific_specialization='دقيق',
        )
        self.client.force_authenticate(user=doctor)

        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['username'], 'my-doctor')
        self.assertEqual(response.data['college']['id'], str(self.college.pk))
        self.assertEqual(response.data['college']['name'], 'كلية الهندسة للمستخدم')
        self.assertEqual(
            [r['code'] for r in response.data['roles']], ['doctor']
        )

    def test_user_with_must_change_password_can_access_me(self):
        user = CustomUser.objects.create_user(
            username='pending-pwd-user',
            password='initial-password',
            full_name='مستخدم جديد',
            must_change_password=True,
        )
        user.roles.add(self.doctor_role)
        self.client.force_authenticate(user=user)

        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertTrue(response.data['must_change_password'])
