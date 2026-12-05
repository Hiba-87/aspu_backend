from importlib import import_module
from unittest.mock import patch

from django.apps import apps
from django.core.exceptions import ValidationError
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APITestCase

from accounts.models import AcademicProfile, CustomUser, Role
from academics.models import (
    College,
    Course,
    CourseLevel,
    SpecState,
    StudentOutcome,
    Track,
)
from assignments.models import AssignmentType, CourseTeacher
from descriptions.models import (
    BloomLevel,
    BloomVerb,
    SpecOutcome,
    SpecOutcomeCategory,
    SpecSoLink,
    SpecSubmission,
    SpecSubmissionStatus,
)
from descriptions.workflow_context import _allow_submission_workflow_write


class BloomLevelAPITests(APITestCase):
    def setUp(self):
        self.url = reverse('descriptions:bloom-level-list')
        self.verb_url = reverse('descriptions:bloom-verb-list')
        self.college = College.objects.create(name='كلية بلوم')

        self.admin_role, _ = Role.objects.get_or_create(code='admin', defaults={'name': 'مدير'})
        self.doctor_role, _ = Role.objects.get_or_create(code='doctor', defaults={'name': 'دكتور'})
        self.reviewer_role, _ = Role.objects.get_or_create(code='reviewer', defaults={'name': 'مراجع'})

        self.admin = CustomUser.objects.create_user(
            username='bloom-admin', password='password', full_name='الأدمن', must_change_password=False
        )
        self.admin.roles.add(self.admin_role)

        self.doctor = CustomUser.objects.create_user(
            username='bloom-doctor', password='password', full_name='دكتور بلوم', must_change_password=False
        )
        self.doctor.roles.add(self.doctor_role)
        AcademicProfile.objects.create(user=self.doctor, college=self.college)

        self.reviewer = CustomUser.objects.create_user(
            username='bloom-reviewer', password='password', full_name='مراجع بلوم', must_change_password=False
        )
        self.reviewer.roles.add(self.reviewer_role)
        AcademicProfile.objects.create(user=self.reviewer, college=self.college)

        # Ensure bloom levels are created if not seeded
        BloomLevel.objects.get_or_create(
            level=1, defaults={'name_ar': 'التذكر', 'name_en': 'Remembering'}
        )
        BloomLevel.objects.get_or_create(
            level=2, defaults={'name_ar': 'الفهم', 'name_en': 'Understanding'}
        )

    def test_unauthenticated_cannot_access_bloom_levels(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 401)

    def test_admin_doctor_and_reviewer_can_list_bloom_levels(self):
        # Admin
        self.client.force_authenticate(user=self.admin)
        r_admin = self.client.get(self.url)
        self.assertEqual(r_admin.status_code, 200)
        self.assertGreaterEqual(len(r_admin.data), 2)

        # Doctor
        self.client.force_authenticate(user=self.doctor)
        r_doc = self.client.get(self.url)
        self.assertEqual(r_doc.status_code, 200)
        self.assertEqual(r_doc.data, r_admin.data)

        # Reviewer
        self.client.force_authenticate(user=self.reviewer)
        r_rev = self.client.get(self.url)
        self.assertEqual(r_rev.status_code, 200)
        self.assertEqual(r_rev.data, r_admin.data)

    def test_post_is_method_not_allowed(self):
        self.client.force_authenticate(user=self.admin)
        response = self.client.post(self.url, {'level': 7, 'name_ar': 'جديد', 'name_en': 'New'})
        self.assertEqual(response.status_code, 405)

    def test_api_returns_all_six_arabic_bloom_levels(self):
        self.client.force_authenticate(user=self.doctor)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [(row['level'], row['name_ar']) for row in response.data],
            [
                (1, 'التذكر'),
                (2, 'الفهم'),
                (3, 'التطبيق'),
                (4, 'التحليل'),
                (5, 'التقييم'),
                (6, 'الإبداع'),
            ],
        )

    def test_api_returns_the_approved_verbs_for_each_level(self):
        expected_verbs = {
            1: (
                'يعرّف', 'يذكر', 'يعدد', 'يسمي', 'يحدد',
                'يتعرف على', 'يسترجع', 'يسرد', 'يصف', 'يطابق',
            ),
            2: (
                'يشرح', 'يفسر', 'يلخص', 'يوضح', 'يصنف',
                'يعطي أمثلة', 'يعيد صياغة', 'يقارن', 'يستنتج', 'يميز',
            ),
            3: (
                'يطبق', 'يستخدم', 'ينفذ', 'يحسب', 'يحل',
                'يشغل', 'يوظف', 'يرسم', 'يبرمج', 'يجري',
            ),
            4: (
                'يحلل', 'يميز', 'يقارن', 'يربط', 'يفكك',
                'يصنف', 'يستكشف', 'يستدل', 'يحدد العلاقات', 'يكتشف الأسباب',
            ),
            5: (
                'يقيّم', 'ينقد', 'يبرر', 'يحكم', 'يتحقق من',
                'يدافع عن', 'يراجع', 'يختار بناءً على معايير', 'يوصي',
                'يستنتج مدى الفاعلية',
            ),
            6: (
                'يصمم', 'ينشئ', 'يطور', 'يبتكر', 'يؤلف',
                'يخطط', 'يبني', 'ينتج', 'يركب', 'يقترح حلاً',
            ),
        }
        self.client.force_authenticate(user=self.doctor)

        for level, expected in expected_verbs.items():
            with self.subTest(level=level):
                response = self.client.get(self.verb_url, {'level': level})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(
                    {row['verb'] for row in response.data},
                    set(expected),
                )
                self.assertTrue(
                    all(row['level']['level'] == level for row in response.data)
                )

        repeated_verbs = ('يقارن', 'يميز', 'يصنف')
        for verb in repeated_verbs:
            rows = BloomVerb.objects.filter(verb=verb, is_active=True)
            self.assertEqual(rows.count(), 2)
            self.assertEqual(
                set(rows.values_list('level_id', flat=True)),
                {2, 4},
            )

    def test_catalog_seed_is_idempotent_and_preserves_existing_references(self):
        catalog_ids = {
            (verb.level_id, verb.normalized_verb): verb.pk
            for verb in BloomVerb.objects.filter(is_active=True)
        }
        legacy_verb = BloomVerb.objects.create(
            level_id=1,
            verb='فعل قديم',
        )
        course_level = CourseLevel.objects.create(name='مستوى حفظ فعل بلوم')
        track = Track.objects.create(name='مسار حفظ فعل بلوم', college=self.college)
        course = Course.objects.create(
            code='BLOOM-HISTORY',
            name='مقرر حفظ فعل بلوم',
            college=self.college,
            track=track,
            level=course_level,
        )
        with _allow_submission_workflow_write():
            submission = SpecSubmission.objects.create(
                course=course,
                cycle_no=1,
                attempt_no=1,
                author=self.doctor,
                knowledge_measure='اختبار',
                skill_measure='تطبيق',
                competency_measure='مشروع',
                teaching_method='محاضرة',
                exam_template='أسئلة',
            )
        outcome = SpecOutcome.objects.create(
            submission=submission,
            category=SpecOutcomeCategory.KNOWLEDGE,
            position=1,
            text='مخرج تاريخي',
            bloom_verb=legacy_verb,
        )
        migration = import_module(
            'descriptions.migrations.0004_bloom_catalog_per_level'
        )

        migration.seed_bloom_catalog(apps, None)
        migration.seed_bloom_catalog(apps, None)

        active_catalog_ids = {
            (verb.level_id, verb.normalized_verb): verb.pk
            for verb in BloomVerb.objects.filter(is_active=True)
        }
        self.assertEqual(active_catalog_ids, catalog_ids)
        self.assertEqual(BloomVerb.objects.get(pk=legacy_verb.pk).is_active, False)
        self.assertEqual(
            SpecOutcome.objects.get(pk=outcome.pk).bloom_verb_id,
            legacy_verb.pk,
        )
        self.assertEqual(BloomVerb.objects.filter(is_active=True).count(), 60)
        self.client.force_authenticate(user=self.doctor)
        response = self.client.get(self.verb_url)
        self.assertEqual(response.status_code, 200)
        self.assertNotIn(
            str(legacy_verb.pk),
            {row['id'] for row in response.data},
        )


class CourseSpecificationAPITests(APITestCase):
    def setUp(self):
        self.college = College.objects.create(name='كلية التوصيف')
        self.other_college = College.objects.create(name='كلية أخرى للتوصيف')
        self.level = CourseLevel.objects.create(name='مستوى التوصيف')
        self.track = Track.objects.create(
            name='مسار التوصيف',
            college=self.college,
        )
        self.course = Course.objects.create(
            code='SPEC-101',
            name='مقرر التوصيف',
            college=self.college,
            track=self.track,
            level=self.level,
        )
        self.outcome_one = StudentOutcome.objects.create(
            college=self.college,
            code='PLO-1',
            title='المخرج الأول',
            sort_order=1,
        )
        self.outcome_two = StudentOutcome.objects.create(
            college=self.college,
            code='PLO-2',
            title='المخرج الثاني',
            sort_order=2,
        )
        self.foreign_outcome = StudentOutcome.objects.create(
            college=self.other_college,
            code='OTHER-1',
            title='مخرج كلية أخرى',
        )
        self.bloom_level, _ = BloomLevel.objects.get_or_create(
            level=3,
            defaults={
                'name_ar': 'التطبيق',
                'name_en': 'Applying',
            },
        )
        self.bloom_verb, _ = BloomVerb.objects.get_or_create(
            level=self.bloom_level,
            normalized_verb='يطبق',
            defaults={'verb': 'يطبق', 'is_active': True},
        )
        self.second_bloom_level, _ = BloomLevel.objects.get_or_create(
            level=4,
            defaults={
                'name_ar': 'التحليل',
                'name_en': 'Analyzing',
            },
        )
        self.second_bloom_verb, _ = BloomVerb.objects.get_or_create(
            level=self.second_bloom_level,
            normalized_verb='يقارن',
            defaults={'verb': 'يقارن', 'is_active': True},
        )

        self.doctor = self.create_user('spec-doctor', ('doctor', 'reviewer'))
        self.viewer = self.create_user('spec-viewer', ('doctor',))
        self.unassigned_doctor = self.create_user('spec-unassigned', ('doctor',))
        self.reviewer = self.create_user('spec-reviewer', ('reviewer',))
        self.admin = self.create_user('spec-admin', ('admin',))
        manager_role, _ = Role.objects.get_or_create(
            code='description_manager',
            defaults={'name': 'مسؤول التوصيفات'},
        )
        self.description_manager = CustomUser.objects.create_user(
            username='spec-description-manager',
            password='password',
            full_name='مسؤول التوصيفات',
            must_change_password=False,
        )
        self.description_manager.roles.add(manager_role)
        self.track.reviewer = self.reviewer
        self.track.save(update_fields=('reviewer',))
        CourseTeacher.objects.create(
            course=self.course,
            doctor=self.doctor,
            assignment_type=AssignmentType.RESPONSIBLE,
        )
        CourseTeacher.objects.create(
            course=self.course,
            doctor=self.viewer,
            assignment_type=AssignmentType.VIEWER,
        )
        self.url = reverse(
            'descriptions:course-specification',
            kwargs={'course_id': self.course.pk},
        )
        self.reopen_url = reverse(
            'descriptions:course-specification-reopen',
            kwargs={'course_id': self.course.pk},
        )
        self.accept_url = lambda submission: reverse(
            'descriptions:submission-accept',
            kwargs={'submission_id': submission.pk},
        )
        self.reject_url = lambda submission: reverse(
            'descriptions:submission-reject',
            kwargs={'submission_id': submission.pk},
        )

    def create_user(self, username, role_codes):
        user = CustomUser.objects.create_user(
            username=username,
            password='password',
            full_name=username,
            must_change_password=False,
        )
        for code in role_codes:
            role, _ = Role.objects.get_or_create(
                code=code,
                defaults={'name': code},
            )
            user.roles.add(role)
        AcademicProfile.objects.create(user=user, college=self.college)
        return user

    def payload(self):
        return {
            'knowledge_measure': 'اختبار تحريري',
            'skill_measure': 'تقييم عملي',
            'competency_measure': 'تقييم مشروع',
            'teaching_method': 'محاضرة وتطبيق',
            'exam_template': 'أسئلة متنوعة',
            'outcomes': [
                {
                    'category': SpecOutcomeCategory.KNOWLEDGE,
                    'position': 1,
                    'text': 'أن يطبق المعرفة',
                    'bloom_verb': str(self.bloom_verb.pk),
                },
                {
                    'category': SpecOutcomeCategory.SKILL,
                    'position': 1,
                    'text': 'أن ينفذ المهارة',
                },
                {
                    'category': SpecOutcomeCategory.COMPETENCY,
                    'position': 1,
                    'text': 'أن ينجز المهمة باستقلالية',
                },
            ],
            'program_outcomes': [
                {'outcome': str(self.outcome_one.pk), 'linked': True},
                {'outcome': str(self.outcome_two.pk), 'linked': False},
            ],
        }

    def authenticate(self, user):
        self.client.force_authenticate(user=user)

    def create_submitted_specification(self):
        self.authenticate(self.doctor)
        response = self.client.post(self.url, self.payload(), format='json')
        self.assertEqual(response.status_code, 201, response.data)
        self.course.refresh_from_db()
        return SpecSubmission.objects.get(pk=response.data['id'])

    def test_responsible_doctor_creates_complete_submission_and_reads_snapshot(self):
        self.authenticate(self.doctor)

        response = self.client.post(self.url, self.payload(), format='json')

        self.assertEqual(response.status_code, 201, response.data)
        submission = SpecSubmission.objects.get(course=self.course)
        self.assertEqual(submission.outcomes.count(), 3)
        self.assertEqual(
            list(submission.outcomes.order_by('category', 'position').values_list(
                'category', 'position'
            )),
            [
                (SpecOutcomeCategory.COMPETENCY, 1),
                (SpecOutcomeCategory.KNOWLEDGE, 1),
                (SpecOutcomeCategory.SKILL, 1),
            ],
        )
        links = {
            link.outcome_id: link
            for link in SpecSoLink.objects.filter(submission=submission)
        }
        self.assertEqual(links[self.outcome_one.pk].linked, True)
        self.assertEqual(links[self.outcome_two.pk].linked, False)
        self.assertEqual(links[self.outcome_one.pk].so_code, 'PLO-1')

        StudentOutcome.objects.filter(pk=self.outcome_one.pk).update(
            code='PLO-1-UPDATED',
            title='عنوان محدث',
        )
        self.assertEqual(
            SpecSoLink.objects.get(
                submission=submission,
                outcome=self.outcome_one,
            ).so_code,
            'PLO-1',
        )

        read_response = self.client.get(self.url)
        self.assertEqual(read_response.status_code, 200, read_response.data)
        self.assertEqual(
            read_response.data['current_submission']['id'],
            str(submission.pk),
        )
        self.assertEqual(
            [row['linked'] for row in read_response.data['program_outcomes']],
            [True, False],
        )
        self.assertEqual(len(read_response.data['current_submission']['outcomes']), 3)
        self.course.refresh_from_db()
        self.assertEqual(self.course.spec_state, SpecState.PENDING)
        self.assertEqual(self.course.current_submission_id, submission.pk)

    def test_specification_exposes_course_details_and_read_only_submission_history(self):
        self.authenticate(self.doctor)
        first_response = self.client.post(
            self.url, self.payload(), format='json'
        )
        self.assertEqual(first_response.status_code, 201, first_response.data)
        first = SpecSubmission.objects.get(pk=first_response.data['id'])
        self.authenticate(self.reviewer)
        rejection = self.client.post(
            self.reject_url(first),
            {'review_note': 'أكمل توضيح مخرجات المعرفة.'},
            format='json',
        )
        self.assertEqual(rejection.status_code, 200, rejection.data)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(
            response.data['course'],
            {
                'id': str(self.course.pk),
                'code': self.course.code,
                'name': self.course.name,
                'college': {
                    'id': str(self.college.pk),
                    'name': self.college.name,
                },
                'track': {
                    'id': str(self.track.pk),
                    'name': self.track.name,
                },
                'level': {
                    'id': str(self.level.pk),
                    'name': self.level.name,
                },
                'prerequisite': None,
                'theory_hours': format(self.course.theory_hours, '.1f'),
                'practical_hours': format(self.course.practical_hours, '.1f'),
                'credit_hours': str(self.course.credit_hours),
            },
        )
        self.assertEqual(
            response.data['current_submission']['review_note'],
            'أكمل توضيح مخرجات المعرفة.',
        )
        self.assertEqual(len(response.data['submission_history']), 1)
        self.assertEqual(
            response.data['submission_history'][0]['id'],
            str(first.pk),
        )
        self.assertEqual(
            response.data['submission_history'][0]['status'],
            SpecSubmissionStatus.REJECTED,
        )
    def test_program_outcomes_must_be_complete_unique_active_and_same_college(self):
        self.authenticate(self.doctor)
        cases = []

        missing = self.payload()
        missing['program_outcomes'].pop()
        cases.append(missing)

        duplicate = self.payload()
        duplicate['program_outcomes'][1]['outcome'] = str(self.outcome_one.pk)
        cases.append(duplicate)

        foreign = self.payload()
        foreign['program_outcomes'][0]['outcome'] = str(self.foreign_outcome.pk)
        cases.append(foreign)

        inactive_outcome = StudentOutcome.objects.create(
            college=self.college,
            code='PLO-DELETED',
            title='مخرج غير فعال',
        )
        inactive_outcome.deleted_at = timezone.now()
        inactive_outcome.save(update_fields=('deleted_at',))
        inactive = self.payload()
        inactive['program_outcomes'].append({
            'outcome': str(inactive_outcome.pk),
            'linked': False,
        })
        cases.append(inactive)

        for payload in cases:
            with self.subTest(payload=payload):
                response = self.client.post(self.url, payload, format='json')
                self.assertEqual(response.status_code, 400, response.data)

        self.assertEqual(SpecSubmission.objects.filter(course=self.course).count(), 0)
        self.assertEqual(SpecSoLink.objects.count(), 0)

    def test_knowledge_requires_valid_bloom_and_other_categories_reject_it(self):
        self.authenticate(self.doctor)

        missing_verb = self.payload()
        missing_verb['outcomes'][0].pop('bloom_verb')
        response = self.client.post(self.url, missing_verb, format='json')
        self.assertEqual(response.status_code, 400, response.data)

        invalid_verb = self.payload()
        invalid_verb['outcomes'][0]['bloom_verb'] = (
            '00000000-0000-0000-0000-000000000001'
        )
        response = self.client.post(self.url, invalid_verb, format='json')
        self.assertEqual(response.status_code, 400, response.data)

        skill_with_verb = self.payload()
        skill_with_verb['outcomes'][1]['bloom_verb'] = str(self.bloom_verb.pk)
        response = self.client.post(self.url, skill_with_verb, format='json')
        self.assertEqual(response.status_code, 400, response.data)

        competency_with_verb = self.payload()
        competency_with_verb['outcomes'][2]['bloom_verb'] = str(self.bloom_verb.pk)
        response = self.client.post(
            self.url, competency_with_verb, format='json'
        )
        self.assertEqual(response.status_code, 400, response.data)

        invalid_category = self.payload()
        invalid_category['outcomes'][0]['category'] = 'other'
        response = self.client.post(self.url, invalid_category, format='json')
        self.assertEqual(response.status_code, 400, response.data)
        self.assertFalse(SpecSubmission.objects.filter(course=self.course).exists())

    def test_every_outcome_category_is_required(self):
        self.authenticate(self.doctor)
        category_cases = (
            SpecOutcomeCategory.KNOWLEDGE,
            SpecOutcomeCategory.SKILL,
            SpecOutcomeCategory.COMPETENCY,
        )

        for missing_category in category_cases:
            payload = self.payload()
            payload['outcomes'] = [
                outcome
                for outcome in payload['outcomes']
                if outcome['category'] != missing_category
            ]
            with self.subTest(missing_category=missing_category):
                response = self.client.post(self.url, payload, format='json')
                self.assertEqual(response.status_code, 400, response.data)

        self.assertFalse(SpecSubmission.objects.filter(course=self.course).exists())

    def test_multiple_outcomes_can_have_independent_bloom_levels(self):
        self.authenticate(self.doctor)
        payload = self.payload()
        payload['outcomes'].extend([
            {
                'category': SpecOutcomeCategory.KNOWLEDGE,
                'position': 2,
                'text': 'أن يقارن بين المفاهيم',
                'bloom_verb': str(self.second_bloom_verb.pk),
            },
            {
                'category': SpecOutcomeCategory.SKILL,
                'position': 2,
                'text': 'أن يستخدم الأداة',
            },
        ])

        response = self.client.post(self.url, payload, format='json')

        self.assertEqual(response.status_code, 201, response.data)
        outcomes = response.data['outcomes']
        knowledge_outcomes = [
            outcome
            for outcome in outcomes
            if outcome['category'] == SpecOutcomeCategory.KNOWLEDGE
        ]
        self.assertEqual(len(knowledge_outcomes), 2)
        self.assertEqual(
            {
                outcome['bloom_verb']['level']['level']
                for outcome in knowledge_outcomes
            },
            {self.bloom_level.level, self.second_bloom_level.level},
        )
        self.assertEqual(
            {
                outcome['bloom_verb']['verb']
                for outcome in knowledge_outcomes
            },
            {self.bloom_verb.verb, self.second_bloom_verb.verb},
        )
        self.assertEqual(
            SpecOutcome.objects.filter(
                submission_id=response.data['id'],
                category=SpecOutcomeCategory.SKILL,
            ).count(),
            2,
        )

    def test_viewer_can_read_but_cannot_create_and_unassigned_doctor_cannot_read(self):
        self.authenticate(self.viewer)
        self.assertEqual(self.client.get(self.url).status_code, 200)
        self.assertEqual(
            self.client.post(self.url, self.payload(), format='json').status_code,
            403,
        )

        self.authenticate(self.unassigned_doctor)
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertEqual(
            self.client.post(self.url, self.payload(), format='json').status_code,
            403,
        )
        self.assertFalse(SpecSubmission.objects.filter(course=self.course).exists())

    def test_pending_specification_cannot_be_submitted_twice(self):
        self.authenticate(self.doctor)
        first = self.client.post(self.url, self.payload(), format='json')
        self.assertEqual(first.status_code, 201, first.data)

        duplicate = self.client.post(self.url, self.payload(), format='json')

        self.assertEqual(duplicate.status_code, 409, duplicate.data)
        self.assertEqual(SpecSubmission.objects.filter(course=self.course).count(), 1)

    def test_reviewer_and_admin_can_read_without_gaining_submission_rights(self):
        self.authenticate(self.reviewer)
        self.assertEqual(self.client.get(self.url).status_code, 200)
        self.assertEqual(
            self.client.post(self.url, self.payload(), format='json').status_code,
            403,
        )

        self.authenticate(self.admin)
        self.assertEqual(self.client.get(self.url).status_code, 200)
        self.assertEqual(
            self.client.post(self.url, self.payload(), format='json').status_code,
            403,
        )

    def test_dual_role_reviewer_cannot_submit_without_doctor_assignment(self):
        self.reviewer.roles.add(Role.objects.get(code='doctor'))
        self.authenticate(self.reviewer)

        self.assertEqual(self.client.get(self.url).status_code, 200)
        response = self.client.post(self.url, self.payload(), format='json')

        self.assertEqual(response.status_code, 403, response.data)
        self.assertFalse(SpecSubmission.objects.filter(course=self.course).exists())

    def test_description_manager_reads_all_versions_and_cannot_change_them(self):
        first_submission = self.create_submitted_specification()
        self.authenticate(self.reviewer)
        rejected = self.client.post(
            self.reject_url(first_submission),
            {'review_note': 'ملاحظة مراجعة محفوظة'},
            format='json',
        )
        self.assertEqual(rejected.status_code, 200, rejected.data)

        self.authenticate(self.doctor)
        second_response = self.client.post(
            self.url, self.payload(), format='json'
        )
        self.assertEqual(second_response.status_code, 201, second_response.data)
        second_submission = SpecSubmission.objects.get(
            pk=second_response.data['id']
        )
        self.authenticate(self.reviewer)
        accepted = self.client.post(
            self.accept_url(second_submission), {}, format='json'
        )
        self.assertEqual(accepted.status_code, 200, accepted.data)

        other_track = Track.objects.create(
            name='مسار كلية أخرى',
            college=self.other_college,
        )
        other_course = Course.objects.create(
            code='OTHER-SPEC-101',
            name='مقرر كلية أخرى',
            college=self.other_college,
            track=other_track,
            level=self.level,
        )

        self.authenticate(self.description_manager)
        response = self.client.get(self.url)
        other_course_response = self.client.get(
            reverse(
                'descriptions:course-specification',
                kwargs={'course_id': other_course.pk},
            )
        )
        bloom_levels_response = self.client.get(
            reverse('descriptions:bloom-level-list')
        )
        bloom_verbs_response = self.client.get(
            reverse('descriptions:bloom-verb-list')
        )

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['spec_state'], SpecState.ACCEPTED)
        self.assertEqual(
            response.data['accepted_submission']['id'],
            str(second_submission.pk),
        )
        history = response.data['submission_history']
        self.assertEqual(
            [item['id'] for item in history],
            [str(first_submission.pk), str(second_submission.pk)],
        )
        self.assertEqual(
            history[0]['review_note'],
            'ملاحظة مراجعة محفوظة',
        )
        self.assertEqual(
            history[0]['status'],
            SpecSubmissionStatus.REJECTED,
        )
        self.assertEqual(
            history[1]['status'],
            SpecSubmissionStatus.ACCEPTED,
        )
        self.assertEqual(
            other_course_response.status_code,
            200,
            other_course_response.data,
        )
        self.assertEqual(
            other_course_response.data['spec_state'],
            SpecState.NOT_SUBMITTED,
        )
        self.assertEqual(bloom_levels_response.status_code, 200)
        self.assertEqual(bloom_verbs_response.status_code, 200)

        for url, payload in (
            (self.url, self.payload()),
            (
                self.accept_url(second_submission),
                {},
            ),
            (
                self.reject_url(second_submission),
                {'review_note': 'محاولة غير مصرح بها'},
            ),
            (
                reverse(
                    'descriptions:course-specification-reopen',
                    kwargs={'course_id': self.course.pk},
                ),
                {},
            ),
        ):
            with self.subTest(url=url):
                denied = self.client.post(url, payload, format='json')
                self.assertEqual(denied.status_code, 403, denied.data)

        self.assertEqual(self.client.patch(self.url, self.payload()).status_code, 405)
        self.assertEqual(self.client.delete(self.url).status_code, 405)

        first_submission.refresh_from_db()
        second_submission.refresh_from_db()
        self.course.refresh_from_db()
        self.assertEqual(
            first_submission.review_note,
            'ملاحظة مراجعة محفوظة',
        )
        self.assertEqual(
            second_submission.status,
            SpecSubmissionStatus.ACCEPTED,
        )
        self.assertEqual(self.course.spec_state, SpecState.ACCEPTED)

    def test_description_manager_and_doctor_roles_remain_independent(self):
        manager_doctor = self.create_user(
            'spec-manager-doctor',
            ('description_manager', 'doctor'),
        )
        manager_course_track = Track.objects.create(
            name='مسار الدكتور المدير',
            college=self.college,
        )
        manager_course = Course.objects.create(
            code='MANAGER-DOC-101',
            name='مقرر مسند للدكتور المدير',
            college=self.college,
            track=manager_course_track,
            level=self.level,
        )
        CourseTeacher.objects.create(
            course=manager_course,
            doctor=manager_doctor,
            assignment_type=AssignmentType.RESPONSIBLE,
        )
        other_track = Track.objects.create(
            name='مسار كلية أخرى',
            college=self.other_college,
        )
        other_course = Course.objects.create(
            code='MANAGER-OTHER-101',
            name='مقرر غير مسند للدكتور المدير',
            college=self.other_college,
            track=other_track,
            level=self.level,
        )
        self.authenticate(manager_doctor)

        self.assertEqual(
            self.client.get(
                reverse(
                    'descriptions:course-specification',
                    kwargs={'course_id': other_course.pk},
                )
            ).status_code,
            200,
        )
        self.assertEqual(
            self.client.post(
                reverse(
                    'descriptions:course-specification',
                    kwargs={'course_id': other_course.pk},
                ),
                self.payload(),
                format='json',
            ).status_code,
            403,
        )
        response = self.client.post(
            reverse(
                'descriptions:course-specification',
                kwargs={'course_id': manager_course.pk},
            ),
            self.payload(),
            format='json',
        )
        self.assertEqual(response.status_code, 201, response.data)

    def test_rejected_submission_can_be_resubmitted_without_losing_accepted_history(self):
        self.authenticate(self.doctor)
        first_response = self.client.post(
            self.url, self.payload(), format='json'
        )
        self.assertEqual(first_response.status_code, 201, first_response.data)
        accepted = SpecSubmission.objects.get(pk=first_response.data['id'])
        self.authenticate(self.reviewer)
        accept_response = self.client.post(
            self.accept_url(accepted), {}, format='json'
        )
        self.assertEqual(accept_response.status_code, 200, accept_response.data)

        self.authenticate(self.admin)
        reopen_response = self.client.post(self.reopen_url, {}, format='json')
        self.assertEqual(reopen_response.status_code, 200, reopen_response.data)
        self.assertEqual(reopen_response.data['spec_state'], SpecState.REOPENED)
        self.assertEqual(
            reopen_response.data['accepted_submission'], str(accepted.pk)
        )
        self.course.refresh_from_db()
        self.assertEqual(self.course.accepted_submission_id, accepted.pk)
        self.assertEqual(self.course.current_submission_id, accepted.pk)

        self.authenticate(self.doctor)
        reopened_response = self.client.post(
            self.url, self.payload(), format='json'
        )
        self.assertEqual(reopened_response.status_code, 201, reopened_response.data)
        reopened = SpecSubmission.objects.get(pk=reopened_response.data['id'])
        self.assertEqual((reopened.cycle_no, reopened.attempt_no), (2, 1))

        self.authenticate(self.reviewer)
        rejection_response = self.client.post(
            self.reject_url(reopened),
            {'review_note': 'تحتاج إلى مراجعة'},
            format='json',
        )
        self.assertEqual(rejection_response.status_code, 200, rejection_response.data)

        self.authenticate(self.doctor)
        resubmitted_response = self.client.post(
            self.url, self.payload(), format='json'
        )
        self.assertEqual(resubmitted_response.status_code, 201, resubmitted_response.data)
        resubmitted = SpecSubmission.objects.get(pk=resubmitted_response.data['id'])

        self.assertEqual((resubmitted.cycle_no, resubmitted.attempt_no), (2, 2))
        self.course.refresh_from_db()
        self.assertEqual(self.course.current_submission_id, resubmitted.pk)
        self.assertEqual(self.course.accepted_submission_id, accepted.pk)
        self.assertEqual(
            SpecSubmission.objects.get(pk=accepted.pk).status,
            SpecSubmissionStatus.ACCEPTED,
        )
        self.assertEqual(
            SpecOutcome.objects.filter(submission=accepted).count(),
            3,
        )

    def test_only_admin_can_reopen_accepted_specification(self):
        accepted = self.create_submitted_specification()
        self.authenticate(self.reviewer)
        decision = self.client.post(self.accept_url(accepted), {}, format='json')
        self.assertEqual(decision.status_code, 200, decision.data)

        for user in (self.doctor, self.viewer, self.reviewer):
            self.authenticate(user)
            response = self.client.post(self.reopen_url, {}, format='json')
            with self.subTest(user=user.username):
                self.assertEqual(response.status_code, 403, response.data)

        self.course.refresh_from_db()
        self.assertEqual(self.course.spec_state, SpecState.ACCEPTED)
        self.assertEqual(self.course.accepted_submission_id, accepted.pk)

    def test_reopen_requires_an_accepted_current_submission_and_cannot_repeat(self):
        self.authenticate(self.admin)
        no_submission = self.client.post(self.reopen_url, {}, format='json')
        self.assertEqual(no_submission.status_code, 409, no_submission.data)

        accepted = self.create_submitted_specification()
        self.authenticate(self.admin)
        pending = self.client.post(self.reopen_url, {}, format='json')
        self.assertEqual(pending.status_code, 409, pending.data)

        self.authenticate(self.reviewer)
        decision = self.client.post(self.accept_url(accepted), {}, format='json')
        self.assertEqual(decision.status_code, 200, decision.data)

        self.authenticate(self.admin)
        first_reopen = self.client.post(self.reopen_url, {}, format='json')
        second_reopen = self.client.post(self.reopen_url, {}, format='json')

        self.assertEqual(first_reopen.status_code, 200, first_reopen.data)
        self.assertEqual(second_reopen.status_code, 409, second_reopen.data)
        self.course.refresh_from_db()
        self.assertEqual(self.course.spec_state, SpecState.REOPENED)
        self.assertEqual(self.course.cycle_no, accepted.cycle_no)
        self.assertEqual(self.course.current_submission_id, accepted.pk)
        self.assertEqual(self.course.accepted_submission_id, accepted.pk)

    def test_reviewer_accepts_current_submission_and_updates_course_and_decision(self):
        submission = self.create_submitted_specification()
        current_submission_id = self.course.current_submission_id
        self.authenticate(self.reviewer)

        response = self.client.post(
            self.accept_url(submission),
            {},
            format='json',
        )

        self.assertEqual(response.status_code, 200, response.data)
        submission.refresh_from_db()
        self.course.refresh_from_db()
        self.assertEqual(submission.status, SpecSubmissionStatus.ACCEPTED)
        self.assertEqual(submission.decided_by_id, self.reviewer.pk)
        self.assertIsNotNone(submission.decided_at)
        self.assertEqual(self.course.spec_state, SpecState.ACCEPTED)
        self.assertEqual(self.course.accepted_submission_id, submission.pk)
        self.assertEqual(self.course.current_submission_id, current_submission_id)
        self.assertEqual(response.data['status'], SpecSubmissionStatus.ACCEPTED)
        self.assertEqual(response.data['review_note'], '')

        second_decision = self.client.post(
            self.reject_url(submission),
            {'review_note': 'محاولة قرار ثانية'},
            format='json',
        )
        self.assertEqual(second_decision.status_code, 409, second_decision.data)

    def test_reviewer_rejects_with_note_and_updates_course(self):
        submission = self.create_submitted_specification()
        current_submission_id = self.course.current_submission_id
        self.authenticate(self.reviewer)

        response = self.client.post(
            self.reject_url(submission),
            {'review_note': 'يجب استكمال المخرجات'},
            format='json',
        )

        self.assertEqual(response.status_code, 200, response.data)
        submission.refresh_from_db()
        self.course.refresh_from_db()
        self.assertEqual(submission.status, SpecSubmissionStatus.REJECTED)
        self.assertEqual(submission.review_note, 'يجب استكمال المخرجات')
        self.assertEqual(submission.decided_by_id, self.reviewer.pk)
        self.assertIsNotNone(submission.decided_at)
        self.course.refresh_from_db()
        self.assertEqual(self.course.spec_state, SpecState.REJECTED)
        self.assertIsNone(self.course.accepted_submission_id)
        self.assertEqual(self.course.current_submission_id, current_submission_id)

    def test_rejection_requires_a_nonblank_note(self):
        submission = self.create_submitted_specification()
        self.authenticate(self.reviewer)

        for payload in ({}, {'review_note': '   '}):
            with self.subTest(payload=payload):
                response = self.client.post(
                    self.reject_url(submission),
                    payload,
                    format='json',
                )
                self.assertEqual(response.status_code, 400, response.data)

        submission.refresh_from_db()
        self.course.refresh_from_db()
        self.assertEqual(submission.status, SpecSubmissionStatus.SUBMITTED)
        self.assertEqual(self.course.spec_state, SpecState.PENDING)

    def test_unassigned_reviewer_cannot_decide_submission(self):
        submission = self.create_submitted_specification()
        unassigned_reviewer = self.create_user(
            'spec-unassigned-reviewer',
            ('reviewer', 'description_manager'),
        )
        self.authenticate(unassigned_reviewer)

        for url, payload in (
            (self.accept_url(submission), {}),
            (self.reject_url(submission), {'review_note': 'رفض'}),
        ):
            with self.subTest(url=url):
                response = self.client.post(url, payload, format='json')
                self.assertEqual(response.status_code, 403, response.data)

        submission.refresh_from_db()
        self.assertEqual(submission.status, SpecSubmissionStatus.SUBMITTED)

    def test_doctor_and_viewer_cannot_accept_or_reject(self):
        submission = self.create_submitted_specification()

        for user in (self.doctor, self.viewer):
            self.authenticate(user)
            for url, payload in (
                (self.accept_url(submission), {}),
                (self.reject_url(submission), {'review_note': 'رفض'}),
            ):
                with self.subTest(user=user.username, url=url):
                    response = self.client.post(url, payload, format='json')
                    self.assertEqual(response.status_code, 403, response.data)

        submission.refresh_from_db()
        self.assertEqual(submission.status, SpecSubmissionStatus.SUBMITTED)

    def test_non_submitted_submission_cannot_receive_another_decision(self):
        submission = self.create_submitted_specification()
        self.authenticate(self.reviewer)
        accepted = self.client.post(
            self.accept_url(submission), {}, format='json'
        )
        self.assertEqual(accepted.status_code, 200, accepted.data)
        for url, payload in (
            (self.accept_url(submission), {}),
            (self.reject_url(submission), {'review_note': 'رفض جديد'}),
        ):
            response = self.client.post(url, payload, format='json')
            self.assertEqual(response.status_code, 409, response.data)

        self.authenticate(self.admin)
        reopened = self.client.post(self.reopen_url, {}, format='json')
        self.assertEqual(reopened.status_code, 200, reopened.data)
        self.authenticate(self.doctor)
        second_response = self.client.post(
            self.url, self.payload(), format='json'
        )
        self.assertEqual(second_response.status_code, 201, second_response.data)
        rejected = SpecSubmission.objects.get(pk=second_response.data['id'])
        self.authenticate(self.reviewer)
        response = self.client.post(
            self.reject_url(rejected),
            {'review_note': 'سبب الرفض'},
            format='json',
        )
        self.assertEqual(response.status_code, 200, response.data)
        for url, payload in (
            (self.accept_url(rejected), {}),
            (self.reject_url(rejected), {'review_note': 'رفض جديد'}),
        ):
            response = self.client.post(url, payload, format='json')
            self.assertEqual(response.status_code, 409, response.data)

    def test_submission_workflow_fields_cannot_be_changed_with_model_save(self):
        submission = self.create_submitted_specification()
        changes = (
            ('status', SpecSubmissionStatus.ACCEPTED),
            ('decided_by', self.reviewer),
            ('decided_at', timezone.now()),
            ('review_note', 'قرار مباشر'),
            ('cancel_reason', 'إلغاء مباشر'),
        )
        for field, value in changes:
            with self.subTest(field=field):
                submission.refresh_from_db()
                setattr(submission, field, value)
                with self.assertRaises(ValidationError):
                    submission.save(update_fields=(field,))
                submission.refresh_from_db()
                self.assertEqual(submission.status, SpecSubmissionStatus.SUBMITTED)
                self.assertIsNone(submission.decided_by_id)
                self.assertIsNone(submission.decided_at)
                self.assertEqual(submission.review_note, '')
                self.assertEqual(submission.cancel_reason, '')

    def test_submission_workflow_fields_cannot_be_changed_with_queryset_updates(self):
        submission = self.create_submitted_specification()
        updates = (
            {'status': SpecSubmissionStatus.ACCEPTED},
            {'decided_by': self.reviewer},
            {'decided_at': timezone.now()},
            {'review_note': 'قرار مباشر'},
            {'cancel_reason': 'إلغاء مباشر'},
        )
        for values in updates:
            with self.subTest(values=tuple(values)):
                for manager in (SpecSubmission.objects, SpecSubmission._base_manager):
                    with self.assertRaises(ValidationError):
                        manager.filter(pk=submission.pk).update(**values)
                submission.refresh_from_db()
                self.assertEqual(submission.status, SpecSubmissionStatus.SUBMITTED)
                self.assertIsNone(submission.decided_by_id)

    def test_submission_workflow_fields_cannot_be_changed_with_bulk_update(self):
        submission = self.create_submitted_specification()
        values = (
            ('status', SpecSubmissionStatus.ACCEPTED),
            ('decided_by', self.reviewer),
            ('decided_at', timezone.now()),
            ('review_note', 'قرار مباشر'),
            ('cancel_reason', 'إلغاء مباشر'),
        )
        for field, value in values:
            with self.subTest(field=field):
                submission.refresh_from_db()
                setattr(submission, field, value)
                with self.assertRaises(ValidationError):
                    SpecSubmission.objects.bulk_update([submission], [field])
                submission.refresh_from_db()
                self.assertEqual(submission.status, SpecSubmissionStatus.SUBMITTED)
                self.assertIsNone(submission.decided_by_id)

    def test_bulk_create_cannot_insert_submissions(self):
        submission = self.create_submitted_specification()
        for state in (
            SpecSubmissionStatus.SUBMITTED,
            SpecSubmissionStatus.ACCEPTED,
        ):
            with self.subTest(state=state):
                candidate = SpecSubmission.objects.get(pk=submission.pk)
                candidate.pk = None
                candidate.status = state
                with self.assertRaises(ValidationError):
                    SpecSubmission.objects.bulk_create([candidate])

    def test_model_save_cannot_create_a_submission_outside_the_workflow(self):
        with self.assertRaises(ValidationError):
            SpecSubmission.objects.create(
                course=self.course,
                cycle_no=2,
                attempt_no=1,
                author=self.doctor,
                knowledge_measure='اختبار',
                skill_measure='تطبيق',
                competency_measure='مشروع',
                teaching_method='محاضرة',
                exam_template='أسئلة',
            )

    def test_failed_decision_rolls_back_submission_and_course_state(self):
        submission = self.create_submitted_specification()
        original_save = SpecSubmission.save

        def save_then_fail(instance, *args, **kwargs):
            original_save(instance, *args, **kwargs)
            raise RuntimeError('simulated failure after submission decision save')

        self.authenticate(self.reviewer)
        with patch.object(SpecSubmission, 'save', save_then_fail):
            with self.assertRaises(RuntimeError):
                self.client.post(
                    self.accept_url(submission), {}, format='json'
                )

        submission.refresh_from_db()
        self.course.refresh_from_db()
        self.assertEqual(submission.status, SpecSubmissionStatus.SUBMITTED)
        self.assertIsNone(submission.decided_by_id)
        self.assertEqual(self.course.spec_state, SpecState.PENDING)
        self.assertEqual(self.course.current_submission_id, submission.pk)
        self.assertIsNone(self.course.accepted_submission_id)

    def test_rejected_version_remains_unchanged_after_doctor_resubmits(self):
        rejected = self.create_submitted_specification()
        saved_text = rejected.outcomes.get(
            category=SpecOutcomeCategory.KNOWLEDGE
        ).text
        saved_links = list(
            rejected.so_links.order_by('so_code').values_list(
                'so_code', 'so_title', 'linked'
            )
        )
        self.authenticate(self.reviewer)
        rejection = self.client.post(
            self.reject_url(rejected),
            {'review_note': 'تعديل صياغة المخرج'},
            format='json',
        )
        self.assertEqual(rejection.status_code, 200, rejection.data)

        self.authenticate(self.doctor)
        resubmission_response = self.client.post(
            self.url,
            self.payload(),
            format='json',
        )

        self.assertEqual(
            resubmission_response.status_code,
            201,
            resubmission_response.data,
        )
        resubmitted = SpecSubmission.objects.get(
            pk=resubmission_response.data['id']
        )
        self.authenticate(self.reviewer)
        for url, payload in (
            (self.accept_url(rejected), {}),
            (self.reject_url(rejected), {'review_note': 'قرار قديم'}),
        ):
            response = self.client.post(url, payload, format='json')
            self.assertEqual(response.status_code, 409, response.data)

        rejected.refresh_from_db()
        self.assertNotEqual(resubmitted.pk, rejected.pk)
        self.assertEqual((resubmitted.cycle_no, resubmitted.attempt_no), (1, 2))
        self.assertEqual(rejected.status, SpecSubmissionStatus.REJECTED)
        self.assertEqual(rejected.review_note, 'تعديل صياغة المخرج')
        self.assertEqual(
            rejected.outcomes.get(category=SpecOutcomeCategory.KNOWLEDGE).text,
            saved_text,
        )
        self.assertEqual(
            list(rejected.so_links.order_by('so_code').values_list(
                'so_code', 'so_title', 'linked'
            )),
            saved_links,
        )
