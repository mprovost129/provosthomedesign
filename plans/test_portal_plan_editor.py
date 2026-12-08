from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse

from .models import HouseStyle, Plans
from .portal_forms import PlanForm


class PortalPlanEditorTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.staff = get_user_model().objects.create_user(
            username='catalog-editor', password='test-catalog-password', is_staff=True,
        )
        cls.style = HouseStyle.objects.create(style_name='Carriage House / ADU', slug='carriage-house-adu')
        cls.specs = {
            'square_footage': 900, 'bedrooms': 1, 'bathrooms': '1.0', 'stories': 1,
            'garage_stalls': 0, 'house_width_in': 288, 'house_depth_in': 384,
        }
        cls.plan = cls.make_plan(
            'CAT-ADU', is_adu=True, narrow_lot=True,
            plan_name='The Garden Cottage', package_contents='Floor plans',
        )
        cls.style_only = cls.make_plan('CAT-OTHER')
        cls.unavailable = cls.make_plan('CAT-HIDDEN', is_adu=True, is_available=False)

    @classmethod
    def make_plan(cls, number, **kwargs):
        plan = Plans.objects.create(plan_number=number, **cls.specs, **kwargs)
        plan.house_styles.add(cls.style)
        return plan

    def setUp(self):
        self.client.force_login(self.staff)
        self.edit_url = reverse('plans:portal_plan_edit', args=[self.plan.pk])
        self.create_url = reverse('plans:portal_plan_create')

    def data(self, **values):
        return {
            **self.specs, 'plan_number': self.plan.plan_number,
            'house_styles': [self.style.pk], 'is_available': 'on',
            'description': 'Edited overview', **values,
        }

    def test_create_and_edit_render_every_bound_plan_field(self):
        for url in (self.create_url, self.edit_url):
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 200)
                self.assertIn('no-store', response.headers['Cache-Control'])
                for name in response.context['form'].fields:
                    self.assertContains(response, f'name="{name}"')
                self.assertContains(response, 'ADU or carriage house')
                if url == self.edit_url:
                    self.assertContains(
                        response,
                        '<input type="checkbox" name="is_adu" class="form-check-input" id="id_is_adu" checked>',
                        html=True,
                    )

    def test_staff_catalog_routes_render_with_the_current_workspace_layout(self):
        routes = (
            ('portal_plan_list', []), ('portal_plan_detail', [self.plan.pk]),
            ('portal_plan_gallery', [self.plan.pk]), ('portal_plan_delete', [self.plan.pk]),
            ('portal_style_list', []), ('portal_style_create', []),
            ('portal_style_edit', [self.style.pk]), ('portal_style_delete', [self.style.pk]),
        )
        for name, args in routes:
            with self.subTest(name=name):
                response = self.client.get(reverse(f'plans:{name}', args=args))
                self.assertEqual(response.status_code, 200)
                self.assertIn('no-store', response.headers['Cache-Control'])
                self.assertTemplateUsed(response, 'workqueue/site_base.html')

    def test_catalog_staff_can_sign_in_without_work_queue_permissions(self):
        self.assertFalse(self.staff.has_perm('workqueue.view_workitem'))
        browser = Client()
        response = browser.get(self.edit_url)
        login_url = reverse('admin:login')
        self.assertRedirects(response, f'{login_url}?next={self.edit_url}')
        self.assertIn('no-store', response.headers['Cache-Control'])
        response = browser.post(login_url, {
            'username': self.staff.username, 'password': 'test-catalog-password',
            'next': self.edit_url,
        }, follow=True)
        self.assertRedirects(response, self.edit_url)
        self.assertContains(response, 'Catalog Filters')

    def test_older_submission_cannot_overwrite_concurrent_catalog_edits(self):
        save_editor_update = PlanForm.save_editor_update

        def save_after_another_editor(form):
            Plans.objects.filter(pk=self.plan.pk).update(is_adu=False, package_contents='New package')
            return save_editor_update(form)

        with patch.object(PlanForm, 'save_editor_update', autospec=True, side_effect=save_after_another_editor):
            response = self.client.post(self.edit_url, self.data())
        self.assertEqual(response.status_code, 302)
        self.plan.refresh_from_db()
        self.assertEqual(self.plan.description, 'Edited overview')
        self.assertFalse(self.plan.is_adu)
        self.assertEqual(self.plan.package_contents, 'New package')

    def test_older_editor_submission_does_not_erase_unrendered_metadata(self):
        response = self.client.post(self.edit_url, self.data())
        self.assertEqual(response.status_code, 302)
        self.plan.refresh_from_db()
        self.assertEqual(self.plan.description, 'Edited overview')
        self.assertTrue(self.plan.is_adu)
        self.assertTrue(self.plan.narrow_lot)
        self.assertEqual(self.plan.plan_name, 'The Garden Cottage')
        self.assertEqual(self.plan.package_contents, 'Floor plans')

    def test_modern_editor_round_trips_and_explicitly_clears_flags(self):
        data = self.data(
            catalog_fields_shown='1', is_adu='on', narrow_lot='on',
            plan_name='The Garden Cottage', package_contents='Floor plans',
        )
        self.assertEqual(self.client.post(self.edit_url, data).status_code, 302)
        self.plan.refresh_from_db()
        self.assertTrue(self.plan.is_adu)
        self.assertTrue(self.plan.narrow_lot)
        self.assertEqual(self.plan.package_contents, 'Floor plans')
        category_url = reverse('plans:plan_category', args=['adu-carriage-house-plans'])

        def catalog_ids():
            response = Client().get(category_url)
            self.assertEqual(response.status_code, 200)
            return [plan.pk for plan in response.context['plans']]

        self.assertEqual(catalog_ids(), [self.plan.pk])
        del data['is_adu']  # Browsers omit an unchecked checkbox.
        self.assertEqual(self.client.post(self.edit_url, data).status_code, 302)
        self.plan.refresh_from_db()
        self.assertFalse(self.plan.is_adu)
        self.assertTrue(self.plan.narrow_lot)
        self.assertEqual(catalog_ids(), [])

    def test_staff_can_classify_an_adu_when_creating_a_plan(self):
        response = self.client.post(self.create_url, self.data(
            plan_number='CAT-NEW', catalog_fields_shown='1', is_adu='on',
            plan_name='The New Cottage',
        ))
        self.assertEqual(response.status_code, 302)
        created = Plans.objects.get(plan_number='CAT-NEW')
        self.assertTrue(created.is_adu)
        self.assertEqual(created.plan_name, 'The New Cottage')
