from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from .dropbox_models import DropboxConnection, DropboxFolder, DropboxFiling, ProjectFolder
from .freshbooks_project_models import FreshBooksProject
from .models import Client, QueueState, WorkItem, WorkProject
from .pm_models import ProjectEvent


@override_settings(WORK_QUEUE_ENABLED=True, BOOKING_ENABLED=False)
class ProjectNumberSyncTests(TestCase):
    def setUp(self):
        self.owner = get_user_model().objects.create_superuser('number-owner', 'owner@example.invalid', 'test-only')
        self.client.force_login(self.owner)
        QueueState.objects.get_or_create(pk=1)
        DropboxConnection.objects.create(account_id='test', namespace_id='test-namespace', root_id='id:root', enabled=True)
        self.folder = DropboxFolder.objects.create(id='id:example', name='261007 - Example', number='261007',
            path='/Projects/261007 - Example')
        self.project = WorkProject.objects.create(name='Example', canonical_reference='261011')
        self.binding = ProjectFolder.objects.create(project=self.project, folder=self.folder,
            number='261011', intended_name='261011 - Example')
        self.url = reverse('workqueue:project_detail', args=[self.project.pk])
        self.data = dict(action='sync_job_number', folder_id=self.folder.pk, old_number='261011', new_number='261007',
            confirm_number_sync='yes')
        self.remote = {'.tag': 'folder', 'id': self.folder.pk, 'name': self.folder.name,
            'path_lower': self.folder.path.lower(), 'path_display': self.folder.path}
        self.entries = [self.remote.copy()]
        token = patch('workqueue.dropbox_provider.token', return_value='test-token')
        token.start()
        self.addCleanup(token.stop)
        mock = patch('workqueue.dropbox_provider.api', side_effect=self.provider_api)
        self.api = mock.start()
        self.addCleanup(mock.stop)

    def provider_api(self, endpoint, payload, **kwargs):
        if endpoint == 'files/list_folder':
            self.assertEqual(payload['path'], 'id:root')
            return {'entries': self.entries, 'has_more': False}
        self.assertEqual(endpoint, 'files/get_metadata')
        if payload['path'] == 'id:root':
            return {'.tag': 'folder', 'id': 'id:root', 'path_lower': '/projects'}
        self.assertEqual(payload['path'], self.folder.pk)
        return self.remote

    def test_corrects_number_without_rebinding_or_filing(self):
        self.assertContains(self.client.get(self.url), 'Correct job number')
        self.assertRedirects(self.client.post(self.url, self.data), self.url)
        self.project.refresh_from_db()
        self.binding.refresh_from_db()
        self.assertEqual(self.binding.pk, self.project.filing_folder.pk)
        self.assertEqual(self.binding.folder_id, self.folder.pk)
        self.assertEqual(self.binding.intended_name, self.folder.name)
        self.assertEqual(self.project.canonical_reference, '261007')
        self.assertEqual(self.project.display_reference, '261007')
        self.assertEqual(ProjectEvent.objects.get(action='job_number_synced').details['previous'], '261011')
        self.assertEqual(self.api.call_count, 3)
        self.assertFalse(DropboxFiling.objects.exists())
        self.assertFalse(WorkItem.objects.exists())

    def test_rejects_taken_number_and_stale_folder_metadata(self):
        WorkProject.objects.create(name='Another job', canonical_reference='261007')
        self.assertContains(self.client.post(self.url, self.data), 'already used', status_code=400)
        WorkProject.objects.filter(name='Another job').delete()
        self.remote['name'] = '261008 - Example'
        self.assertContains(self.client.post(self.url, self.data), 'folder number changed', status_code=409)
        self.binding.refresh_from_db()
        self.assertEqual(self.binding.number, '261011')
        self.assertFalse(ProjectEvent.objects.exists())

    def test_unconfirmed_change_has_no_provider_calls(self):
        self.assertContains(self.client.post(self.url, {**self.data, 'confirm_number_sync': ''}),
            'Confirm the local job-number correction', status_code=400)
        self.api.assert_not_called()

    def test_checks_live_duplicate_even_when_not_in_local_index(self):
        self.entries.append({**self.remote, 'id': 'id:other', 'name': '261007 - Other',
                             'path_lower': '/projects/261007 - other'})
        self.assertContains(self.client.post(self.url, self.data), 'Multiple Dropbox folders', status_code=400)
        self.binding.refresh_from_db()
        self.assertEqual(self.binding.number, '261011')

    def test_rejects_reserved_number(self):
        self.entries[0]['name'] = '261000 - Example'
        self.assertContains(self.client.post(self.url, {**self.data, 'new_number': '261000'}),
            'cannot end in 00', status_code=400)

    def test_updates_blank_reference_and_preserves_established_freshbooks_link(self):
        self.project.canonical_reference = None
        self.project.save(update_fields=['canonical_reference'])
        client = Client.objects.create(name='Example client')
        billing = FreshBooksProject.objects.create(project=self.project, client=client, account_id='test',
            business_id=2, customer_id=3, remote_id=4, title='Original billing title',
            marker='test-number-sync', state='linked')
        self.assertRedirects(self.client.post(self.url, self.data), self.url)
        self.project.refresh_from_db()
        billing.refresh_from_db()
        self.assertEqual(self.project.canonical_reference, '261007')
        self.assertEqual((billing.state, billing.remote_id, billing.title), ('linked', 4, 'Original billing title'))

    def test_pending_freshbooks_setup_blocks_correction(self):
        client = Client.objects.create(name='Example client')
        item = WorkItem.objects.create(reference='PHD-00001', project=self.project, queue_order=1)
        billing = FreshBooksProject.objects.create(project=self.project, client=client, account_id='test',
            business_id=2, work_item=item, title='261011 - Example', marker='test-pending', state='queued')
        self.assertContains(self.client.post(self.url, self.data), 'pending FreshBooks setup', status_code=400)
        self.binding.refresh_from_db()
        billing.refresh_from_db()
        self.assertEqual(self.binding.number, '261011')
        self.assertEqual((billing.state, billing.title), ('queued', '261011 - Example'))
