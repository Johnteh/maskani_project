from django.contrib.auth import get_user_model
from django.db import IntegrityError
from django.db.models import ProtectedError
from django.test import SimpleTestCase, TestCase
from rest_framework import status
from rest_framework.test import APIClient

from identity.models import Membership, Organisation, Permission, Role
from properties.models import Property, Unit

from .exceptions import exception_handler


class HandlerTests(SimpleTestCase):
    def handle(self, exc):
        return exception_handler(exc, {})

    def test_protected_error_is_409_without_leaking_details(self):
        response = self.handle(ProtectedError('secret table', set()))
        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)
        self.assertNotIn('secret', str(response.data))

    def test_integrity_error_is_409_with_a_generic_message(self):
        response = self.handle(IntegrityError('duplicate key value violates "uq_secret_index"'))
        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)
        self.assertNotIn('uq_secret_index', str(response.data))

    def test_unknown_errors_are_left_alone(self):
        self.assertIsNone(self.handle(RuntimeError('bug')))


class ProtectedDeleteApiTests(TestCase):
    def test_deleting_a_property_that_has_units_is_409_and_keeps_it(self):
        organisation = Organisation.objects.create(name='Kilimani Ltd')
        prop = Property.objects.create(organisation=organisation, name='Court', address='x')
        Unit.objects.create(organisation=organisation, property=prop, unit_number='A1', rent='1')
        user = get_user_model().objects.create_user('0712345678', password='pass12345')
        role = Role.objects.create(name='r')
        role.permissions.add(Permission.objects.create(code='property.delete', name='delete'))
        Membership.objects.create(user=user, organisation=organisation).roles.add(role)
        client = APIClient()
        client.force_authenticate(user=user)

        response = client.delete(f'/api/v1/properties/{prop.pk}/', HTTP_X_ORGANISATION=str(organisation.ref_id))

        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)
        self.assertTrue(Property.objects.filter(pk=prop.pk).exists())
