from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase

from identity.models import Organisation

from .models import Landlord

User = get_user_model()


class LandlordModelTests(TestCase):
    def setUp(self):
        self.organisation = Organisation.objects.create(name='Kilimani Ltd')
        self.other_organisation = Organisation.objects.create(name='Westlands Ltd')

    def make(self, **kwargs):
        defaults = {'organisation': self.organisation, 'name': 'John Kamau', 'phone': '+254712345678'}
        return Landlord.objects.create(**{**defaults, **kwargs})

    def test_str_is_the_name(self):
        self.assertEqual(str(self.make()), 'John Kamau')

    def test_active_by_default(self):
        self.assertTrue(self.make().is_active)

    def test_email_id_number_and_user_are_optional(self):
        landlord = self.make()
        self.assertEqual(landlord.email, '')
        self.assertEqual(landlord.id_number, '')
        self.assertIsNone(landlord.user)

    def test_phone_is_stored_in_international_format(self):
        self.assertEqual(self.make(phone='0712 345 678').phone, '+254712345678')

    def test_phone_is_required(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.make(phone='')

    def test_phone_must_look_like_a_phone_number(self):
        landlord = Landlord(organisation=self.organisation, name='Bad', phone='12')
        with self.assertRaises(ValidationError) as caught:
            landlord.full_clean()
        self.assertIn('phone', caught.exception.message_dict)

    def test_same_phone_twice_in_one_organisation_is_rejected(self):
        self.make()
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.make(name='Someone Else', phone='0712345678')

    def test_same_phone_is_allowed_in_another_organisation(self):
        self.make()
        self.make(organisation=self.other_organisation)
        self.assertEqual(Landlord.objects.count(), 2)

    def test_organisation_is_required(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Landlord.objects.create(name='Orphan', phone='+254712345678')

    def test_organisation_is_not_editable(self):
        self.assertFalse(Landlord._meta.get_field('organisation').editable)

    def test_ordered_by_name(self):
        self.make(name='Zawadi', phone='+254700000001')
        self.make(name='Amina', phone='+254700000002')
        self.assertEqual([x.name for x in Landlord.objects.all()], ['Amina', 'Zawadi'])

    def test_landlord_can_be_linked_to_a_user(self):
        user = User.objects.create_user(phone='+254722000000', password='pass12345')
        landlord = self.make(user=user)
        self.assertEqual(landlord.user, user)

    def test_same_user_twice_in_one_organisation_is_rejected(self):
        user = User.objects.create_user(phone='+254722000000', password='pass12345')
        self.make(user=user)
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.make(phone='+254700000009', user=user)

    def test_same_user_is_allowed_in_another_organisation(self):
        user = User.objects.create_user(phone='+254722000000', password='pass12345')
        self.make(user=user)
        self.make(organisation=self.other_organisation, user=user)
        self.assertEqual(user.partners_landlord_set.count(), 2)

    def test_many_landlords_can_have_no_user(self):
        self.make(phone='+254700000001')
        self.make(phone='+254700000002')
        self.assertEqual(Landlord.objects.filter(user__isnull=True).count(), 2)

    def test_deleting_the_user_keeps_the_landlord(self):
        user = User.objects.create_user(phone='+254722000000', password='pass12345')
        landlord = self.make(user=user)
        user.delete()
        landlord.refresh_from_db()
        self.assertIsNone(landlord.user)
