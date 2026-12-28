from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

from catalogue.models import ChargeType
from identity.models import Membership, Organisation, Permission, Role

from .models import Frequency, Property, PropertyCharge, Unit

User = get_user_model()

RESOURCES = ('property', 'unit', 'property_charge', 'charge_type')
VERBS = ('read', 'create', 'update', 'delete')


class ApiTestCase(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.codes = {
            f'{r}.{v}': Permission.objects.create(code=f'{r}.{v}', name=f'{r}.{v}') for r in RESOURCES for v in VERBS
        }
        self.kilimani = Organisation.objects.create(name='Kilimani Ltd')
        self.karen = Organisation.objects.create(name='Karen Ltd')
        self.user = User.objects.create_user('0712345678', password='pass12345')
        self.prop = Property.objects.create(organisation=self.kilimani, name='Kilimani Court', address='x')
        self.other_prop = Property.objects.create(organisation=self.karen, name='Karen House', address='y')

    def join(self, *codes, organisation=None):
        organisation = organisation or self.kilimani
        membership = Membership.objects.create(user=self.user, organisation=organisation)
        role = Role.objects.create(name=f'role-{organisation.name}')
        role.permissions.set([self.codes[c] for c in codes])
        membership.roles.add(role)

    def call(self, method, url, data=None, organisation=None):
        self.client.force_authenticate(user=self.user)
        headers = {'HTTP_X_ORGANISATION': str((organisation or self.kilimani).ref_id)}
        return getattr(self.client, method)(url, data, format='json', **headers)


class UnitApiTests(ApiTestCase):
    URL = '/api/v1/units/'

    def make(self, number='A1', rent='15000.00', prop=None, **kwargs):
        return Unit.objects.create(
            organisation=(prop or self.prop).organisation, property=prop or self.prop, unit_number=number, rent=rent, **kwargs
        )

    def test_create_unit_goes_to_header_organisation(self):
        self.join('unit.create')
        response = self.call('post', self.URL, {'property': self.prop.pk, 'unit_number': 'A1', 'rent': '15000.50'})
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(Unit.objects.get().organisation, self.kilimani)
        self.assertNotIn('organisation', response.data)

    def test_property_of_another_organisation_is_rejected(self):
        self.join('unit.create')
        response = self.call('post', self.URL, {'property': self.other_prop.pk, 'unit_number': 'A1', 'rent': '1'})
        self.assertEqual(response.status_code, 400)

    def test_duplicate_unit_number_in_a_property_is_400(self):
        self.join('unit.create')
        self.make('A1')
        response = self.call('post', self.URL, {'property': self.prop.pk, 'unit_number': 'A1', 'rent': '1'})
        self.assertEqual(response.status_code, 400)

    def test_negative_rent_is_400(self):
        self.join('unit.create')
        response = self.call('post', self.URL, {'property': self.prop.pk, 'unit_number': 'A1', 'rent': '-1'})
        self.assertEqual(response.status_code, 400)

    def test_list_only_shows_my_organisations_units(self):
        self.join('unit.read')
        mine = self.make('A1')
        self.make('K1', prop=self.other_prop)
        response = self.call('get', self.URL)
        self.assertEqual([r['id'] for r in response.data['results']], [mine.pk])

    def test_filters_and_search(self):
        self.join('unit.read')
        self.make('A1', '10000')
        self.make('A2', '20000', is_active=False)
        self.make('B1', '30000', unit_name='Penthouse')
        ids = lambda q: sorted(r['unit_number'] for r in self.call('get', self.URL + q).data['results'])
        self.assertEqual(ids('?is_active=false'), ['A2'])
        self.assertEqual(ids('?rent_min=15000&rent_max=25000'), ['A2'])
        self.assertEqual(ids(f'?property={self.prop.pk}'), ['A1', 'A2', 'B1'])
        self.assertEqual(ids('?search=penthouse'), ['B1'])
        self.assertEqual(ids('?search=Kilimani'), ['A1', 'A2', 'B1'])
        ordered = [r['unit_number'] for r in self.call('get', self.URL + '?ordering=-rent').data['results']]
        self.assertEqual(ordered, ['B1', 'A2', 'A1'])

    def test_needs_its_own_permission(self):
        self.join('unit.read')
        self.assertEqual(self.call('post', self.URL, {}).status_code, 403)

    def test_another_organisations_unit_is_404(self):
        self.join('unit.read')
        theirs = self.make('K1', prop=self.other_prop)
        self.assertEqual(self.call('get', f'{self.URL}{theirs.pk}/').status_code, 404)

    def test_patch_and_delete(self):
        self.join('unit.update', 'unit.delete')
        unit = self.make('A1')
        self.assertEqual(self.call('patch', f'{self.URL}{unit.pk}/', {'rent': '99.00'}).status_code, 200)
        unit.refresh_from_db()
        self.assertEqual(unit.rent, Decimal('99.00'))
        self.assertEqual(self.call('delete', f'{self.URL}{unit.pk}/').status_code, 204)

    def test_property_with_units_cannot_be_deleted_conflict(self):
        self.join('property.delete')
        self.make('A1')
        response = self.call('delete', f'/api/v1/properties/{self.prop.pk}/')
        self.assertEqual(response.status_code, 409)
        self.assertTrue(Property.objects.filter(pk=self.prop.pk).exists())


class PropertyChargeApiTests(ApiTestCase):
    URL = '/api/v1/property_charges/'

    def setUp(self):
        super().setUp()
        self.garbage = ChargeType.objects.create(code='garbage', name='Garbage')
        self.service = ChargeType.objects.create(code='service_charge', name='Service charge')

    def make(self, charge_type=None, prop=None, **kwargs):
        prop = prop or self.prop
        return PropertyCharge.objects.create(
            organisation=prop.organisation, property=prop, charge_type=charge_type or self.garbage, amount='500', **kwargs
        )

    def payload(self, **kwargs):
        return {'property': self.prop.pk, 'charge_type': self.garbage.pk, 'amount': '500.00', **kwargs}

    def test_create_defaults_to_monthly(self):
        self.join('property_charge.create')
        response = self.call('post', self.URL, self.payload())
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data['frequency'], Frequency.MONTHLY)

    def test_unknown_frequency_is_400(self):
        self.join('property_charge.create')
        self.assertEqual(self.call('post', self.URL, self.payload(frequency='WEEKLY')).status_code, 400)

    def test_property_of_another_organisation_is_rejected(self):
        self.join('property_charge.create')
        self.assertEqual(self.call('post', self.URL, self.payload(property=self.other_prop.pk)).status_code, 400)

    def test_second_active_charge_of_a_type_is_400_not_500(self):
        self.join('property_charge.create')
        self.make()
        self.assertEqual(self.call('post', self.URL, self.payload()).status_code, 400)

    def test_type_can_be_added_again_once_the_old_charge_is_retired(self):
        self.join('property_charge.create')
        self.make(is_active=False)
        self.assertEqual(self.call('post', self.URL, self.payload()).status_code, 201)

    def test_retired_charge_type_cannot_be_used_on_a_new_charge(self):
        self.join('property_charge.create')
        self.garbage.is_active = False
        self.garbage.save()
        self.assertEqual(self.call('post', self.URL, self.payload()).status_code, 400)

    def test_existing_charge_may_keep_a_retired_type(self):
        self.join('property_charge.update')
        charge = self.make()
        self.garbage.is_active = False
        self.garbage.save()
        response = self.call('put', f'{self.URL}{charge.pk}/', self.payload(amount='700.00'))
        self.assertEqual(response.status_code, 200, response.data)

    def test_filters_and_search(self):
        self.join('property_charge.read')
        self.make(self.garbage)
        self.make(self.service, frequency=Frequency.QUARTERLY)
        self.make(self.garbage, prop=self.other_prop)
        codes = lambda q: sorted(r['charge_type'] for r in self.call('get', self.URL + q).data['results'])
        self.assertEqual(codes(''), sorted([self.garbage.pk, self.service.pk]))
        self.assertEqual(codes('?frequency=QUARTERLY'), [self.service.pk])
        self.assertEqual(codes(f'?charge_type={self.garbage.pk}'), [self.garbage.pk])
        self.assertEqual(codes('?search=service'), [self.service.pk])

    def test_deleting_a_property_deletes_its_charges(self):
        self.join('property.delete')
        self.make()
        # charges cascade with their property, so the delete succeeds
        self.assertEqual(self.call('delete', f'/api/v1/properties/{self.prop.pk}/').status_code, 204)


class ChargeTypeApiTests(ApiTestCase):
    URL = '/api/v1/charge_types/'

    def setUp(self):
        super().setUp()
        self.garbage = ChargeType.objects.create(code='garbage', name='Garbage')
        ChargeType.objects.create(code='old', name='Old', is_active=False)

    def test_member_with_read_sees_all_types(self):
        self.join('charge_type.read')
        response = self.call('get', self.URL)
        self.assertEqual({r['code'] for r in response.data['results']}, {'GARBAGE', 'OLD'})

    def test_filter_active(self):
        self.join('charge_type.read')
        response = self.call('get', self.URL + '?is_active=true')
        self.assertEqual([r['code'] for r in response.data['results']], ['GARBAGE'])

    def test_retrieve(self):
        self.join('charge_type.read')
        self.assertEqual(self.call('get', f'{self.URL}{self.garbage.pk}/').status_code, 200)

    def test_without_permission_is_403(self):
        self.join('unit.read')
        self.assertEqual(self.call('get', self.URL).status_code, 403)

    def test_is_read_only(self):
        self.join(*self.codes)
        # refused (403 here: a read-only view has no write action for the permission check to allow)
        self.assertEqual(self.call('post', self.URL, {'code': 'X', 'name': 'X'}).status_code, 403)
        self.assertEqual(self.call('delete', f'{self.URL}{self.garbage.pk}/').status_code, 403)
        self.assertEqual(ChargeType.objects.count(), 2)
