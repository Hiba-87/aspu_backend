from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APITestCase

from academics.models import College

from .models import CustomUser, Role


class AuthenticationAPITests(APITestCase):
    def setUp(self):
        self.login_url = reverse('accounts:login')
        self.refresh_url = reverse('accounts:token-refresh')
        self.change_password_url = reverse('accounts:change-password')
        self.admin_role, _ = Role.objects.get_or_create(
            code='admin', defaults={'name': 'مدير النظام'}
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

    def test_optional_password_change_requires_and_checks_current_password(self):
        user = self.create_user('optional', must_change_password=False)
        tokens = self.login('optional', 'initial')
        self.authorize(tokens['access'])

        response = self.client.post(
            self.change_password_url,
            {'new_password': 'simple'},
            format='json',
        )
        self.assertEqual(response.status_code, 400)

        response = self.client.post(
            self.change_password_url,
            {'current_password': 'wrong', 'new_password': 'simple'},
            format='json',
        )
        self.assertEqual(response.status_code, 400)

        response = self.client.post(
            self.change_password_url,
            {'current_password': 'initial', 'new_password': 'simple'},
            format='json',
        )
        self.assertEqual(response.status_code, 200, response.data)
        user.refresh_from_db()
        self.assertTrue(user.check_password('simple'))

    def test_only_admin_role_can_reset_password_and_reset_revokes_refresh(self):
        admin = self.create_user(
            'admin',
            must_change_password=False,
        )
        admin.roles.add(self.admin_role)
        target = self.create_user('target', must_change_password=False)
        target_tokens = self.login('target', 'initial')
        admin_tokens = self.login('admin', 'initial')
        reset_url = reverse(
            'accounts:reset-password', kwargs={'user_id': target.id}
        )

        self.authorize(admin_tokens['access'])
        response = self.client.post(
            reset_url, {'new_password': 'temporary'}, format='json'
        )
        self.assertEqual(response.status_code, 200, response.data)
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

    def test_user_forced_to_change_password_cannot_reset_password(self):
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
        self.assertEqual(response.status_code, 403)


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
        self.assertEqual(str(doctor_data['college']), str(self.college.pk))
        self.assertEqual(doctor.roles.count(), 1)
        self.assertTrue(doctor.check_password('initial'))
        self.assertEqual(doctor.academic_profile.thesis_title, 'عنوان الأطروحة')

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
            response.data,
            [
                {
                    'id': str(user.pk),
                    'full_name': user.full_name,
                    'username': user.username,
                }
                for user in sorted(
                    (doctor, dual_role_doctor),
                    key=lambda account: (account.full_name, account.username),
                )
            ],
        )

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

    def test_excludes_soft_deleted_and_inactive_doctors(self):
        self.authenticate_as_admin()
        deleted_doctor = self.create_user(
            'deleted-doctor', 'دكتور محذوف', roles=(self.doctor_role,)
        )
        deleted_doctor.deleted_at = timezone.now()
        deleted_doctor.save(update_fields=('deleted_at',))
        self.create_user(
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
        self.assertEqual(
            [doctor['id'] for doctor in response.data],
            [str(active_doctor.pk)],
        )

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

    def test_admin_can_list_doctors_before_changing_password(self):
        self.authenticate_as_admin(must_change_password=True)
        doctor = self.create_user(
            'listed-doctor', 'دكتور بالقائمة', roles=(self.doctor_role,)
        )

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(
            response.data,
            [
                {
                    'id': str(doctor.pk),
                    'full_name': doctor.full_name,
                    'username': doctor.username,
                }
            ],
        )
