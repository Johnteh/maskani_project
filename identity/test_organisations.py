from io import StringIO

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from rest_framework.test import APIClient

from properties.models import Property

from .models import Membership, Organisation, Role

User = get_user_model()
URL = '/api/v1/organisations/'


class OrganisationCreateTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command('sync_permissions', stdout=StringIO())  # creates the owner role and its permissions

    def setUp(self):
        self.client = APIClient()
        self.user = User.objects.create_user('0712345678', password='pass12345')
        self.other = User.objects.create_user('0722345678', password='pass12345')
        self.client.force_authenticate(self.user)

    def create(self, name='Kilimani Properties', **extra):
        return self.client.post(URL, {'name': name, **extra}, format='json')

    def test_the_url_is_under_the_version_prefix(self):
        self.assertEqual(reverse('v1:organisations:organisation-list'), URL)

    def test_requires_login(self):
        self.client.force_authenticate(None)
        self.assertEqual(self.create().status_code, 401)
        self.assertEqual(Organisation.objects.count(), 0)

    def test_creates_the_organisation_the_membership_and_the_owner_role(self):
        response = self.create()
        self.assertEqual(response.status_code, 201, response.data)
        organisation = Organisation.objects.get()
        membership = Membership.objects.get()
        self.assertEqual((organisation.name, organisation.is_active), ('Kilimani Properties', True))
        self.assertEqual((membership.user, membership.organisation, membership.is_active), (self.user, organisation, True))
        self.assertEqual([role.name for role in membership.roles.all()], ['owner'])

    def test_answers_with_the_membership_the_app_needs(self):
        body = self.create().json()
        organisation = Organisation.objects.get()
        self.assertEqual(
            body,
            {
                'ref_id': str(Membership.objects.get().ref_id),
                'organisation': {'ref_id': str(organisation.ref_id), 'name': 'Kilimani Properties'},
                'roles': ['owner'],
            },
        )

    def test_the_name_is_trimmed(self):
        self.create('   Kilimani Properties  ')
        self.assertEqual(Organisation.objects.get().name, 'Kilimani Properties')

    def test_a_bad_name_is_400_and_creates_nothing(self):
        for bad in (None, '', '   ', 'x' * 151):
            payload = {} if bad is None else {'name': bad}
            response = self.client.post(URL, payload, format='json')
            self.assertEqual(response.status_code, 400, repr(bad))
            self.assertIn('name', response.json())
        self.assertEqual(Organisation.objects.count(), 0)
        self.assertEqual(Membership.objects.count(), 0)

    def test_the_client_cannot_set_other_fields(self):
        self.create(is_active=False, ref_id='00000000-0000-0000-0000-000000000000')
        organisation = Organisation.objects.get()
        self.assertTrue(organisation.is_active)
        self.assertNotEqual(str(organisation.ref_id), '00000000-0000-0000-0000-000000000000')

    def test_the_creator_can_work_in_it_straight_away(self):
        organisation_ref = self.create().json()['organisation']['ref_id']
        headers = {'HTTP_X_ORGANISATION': organisation_ref}
        self.assertEqual(self.client.get('/api/v1/properties/', **headers).status_code, 200)
        created = self.client.post('/api/v1/properties/', {'name': 'Court', 'address': 'x'}, format='json', **headers)
        self.assertEqual(created.status_code, 201, created.data)
        self.assertEqual(Property.objects.get().organisation.ref_id.hex, organisation_ref.replace('-', ''))

    def test_it_shows_up_in_my_memberships(self):
        self.create()
        [row] = self.client.get('/api/v1/auth/me/memberships/').json()
        self.assertEqual(row['organisation']['name'], 'Kilimani Properties')
        self.assertEqual(row['roles'], ['owner'])

    def test_someone_else_is_not_a_member_of_it(self):
        organisation_ref = self.create().json()['organisation']['ref_id']
        self.client.force_authenticate(self.other)
        response = self.client.get('/api/v1/properties/', HTTP_X_ORGANISATION=organisation_ref)
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.client.get('/api/v1/auth/me/memberships/').json(), [])

    def test_a_user_can_own_several_organisations(self):
        self.create('Kilimani Properties')
        self.create('Karen Homes')
        self.assertEqual(Membership.objects.filter(user=self.user).count(), 2)
        self.assertEqual(Organisation.objects.count(), 2)

    def test_there_is_no_listing_yet(self):
        self.assertEqual(self.client.get(URL).status_code, 405)


class OwnerRoleMissingTests(TestCase):
    def test_without_the_owner_role_it_is_503_and_nothing_is_created(self):
        self.assertFalse(Role.objects.filter(name='owner').exists())  # sync_permissions has not been run
        client = APIClient()
        client.force_authenticate(User.objects.create_user('0712345678', password='pass12345'))
        with self.assertLogs('identity.viewsets', level='ERROR'):
            response = client.post(URL, {'name': 'Kilimani Properties'}, format='json')
        self.assertEqual(response.status_code, 503)
        self.assertEqual(Organisation.objects.count(), 0)
        self.assertEqual(Membership.objects.count(), 0)
