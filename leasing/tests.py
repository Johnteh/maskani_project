from datetime import date
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.test import TestCase

from identity.models import Organisation
from partners.models import Agent, Landlord, Tenant
from properties.models import Frequency, Property, Unit

from .models import Lease, LeaseStatus, LeaseTenant


class LeasingTestCase(TestCase):
    def setUp(self):
        self.organisation = Organisation.objects.create(name='Kilimani Ltd')
        self.property = Property.objects.create(organisation=self.organisation, name='Kilimani Court', address='x')
        self.unit = Unit.objects.create(
            organisation=self.organisation, property=self.property, unit_number='A4', rent=Decimal('25000')
        )
        self.other_unit = Unit.objects.create(
            organisation=self.organisation, property=self.property, unit_number='A5', rent=Decimal('25000')
        )

    def make_lease(self, **kwargs):
        defaults = {
            'organisation': self.organisation,
            'unit': self.unit,
            'start_date': date(2026, 1, 1),
            'end_date': date(2026, 12, 31),
            'rent': Decimal('25000'),
        }
        return Lease.objects.create(**{**defaults, **kwargs})

    def make_tenant(self, n=1):
        return Tenant.objects.create(organisation=self.organisation, name=f'Tenant {n}', phone=f'+2547000000{n:02d}')


class LeaseModelTests(LeasingTestCase):
    def test_str_names_the_unit_and_start(self):
        self.assertEqual(str(self.make_lease()), 'A4 from 2026-01-01')

    def test_defaults(self):
        lease = self.make_lease()
        self.assertEqual(lease.status, LeaseStatus.DRAFT)
        self.assertEqual(lease.frequency, Frequency.MONTHLY)
        self.assertEqual(lease.deposit, 0)
        self.assertIsNone(lease.lease_agent)

    def test_end_date_is_optional_for_an_open_ended_lease(self):
        lease = self.make_lease(end_date=None)
        lease.full_clean()

    def test_end_before_start_is_rejected(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.make_lease(start_date=date(2026, 6, 1), end_date=date(2026, 5, 1))

    def test_a_one_day_lease_is_allowed(self):
        self.make_lease(start_date=date(2026, 6, 1), end_date=date(2026, 6, 1))

    def test_negative_rent_or_deposit_fails_validation(self):
        lease = Lease(
            organisation=self.organisation, unit=self.unit, start_date=date(2026, 1, 1),
            rent=Decimal('-1'), deposit=Decimal('-5'),
        )
        with self.assertRaises(ValidationError) as caught:
            lease.full_clean()
        self.assertEqual(set(caught.exception.message_dict), {'rent', 'deposit'})

    def test_an_unknown_status_fails_validation(self):
        lease = self.make_lease()
        lease.status = 'PENDING'
        with self.assertRaises(ValidationError) as caught:
            lease.full_clean()
        self.assertIn('status', caught.exception.message_dict)

    def test_newest_lease_first(self):
        old = self.make_lease(start_date=date(2025, 1, 1), end_date=date(2025, 12, 31))
        new = self.make_lease(start_date=date(2026, 1, 1))
        self.assertEqual(list(Lease.objects.all()), [new, old])

    def test_a_unit_with_leases_cannot_be_deleted(self):
        self.make_lease()
        with self.assertRaises(ProtectedError):
            self.unit.delete()

    def test_deleting_the_agent_keeps_the_lease(self):
        agent = Agent.objects.create(organisation=self.organisation, name='Agent', phone='+254700000099')
        lease = self.make_lease(lease_agent=agent)
        agent.delete()
        lease.refresh_from_db()
        self.assertIsNone(lease.lease_agent)

    def test_landlord_comes_from_the_units_property(self):
        landlord = Landlord.objects.create(organisation=self.organisation, name='Owner', phone='+254700000050')
        self.property.landlord = landlord
        self.property.save()
        self.assertEqual(self.make_lease().landlord, landlord)

    def test_landlord_is_none_when_the_property_has_none(self):
        self.assertIsNone(self.make_lease().landlord)

    def test_a_new_landlord_on_the_property_shows_on_existing_leases(self):
        lease = self.make_lease()
        landlord = Landlord.objects.create(organisation=self.organisation, name='New owner', phone='+254700000051')
        self.property.landlord = landlord
        self.property.save()
        lease.refresh_from_db()
        self.assertEqual(lease.landlord, landlord)

    def test_the_unit_reaches_its_leases(self):
        lease = self.make_lease()
        self.assertEqual(list(self.unit.leases.all()), [lease])


class LeaseOverlapTests(LeasingTestCase):
    def active(self, start, end, **kwargs):
        return self.make_lease(status=LeaseStatus.ACTIVE, start_date=start, end_date=end, **kwargs)

    def assertRejected(self, *args, **kwargs):
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.active(*args, **kwargs)

    def test_overlapping_active_leases_on_a_unit_are_rejected(self):
        self.active(date(2026, 1, 1), date(2026, 6, 30))
        self.assertRejected(date(2026, 6, 1), date(2026, 12, 31))

    def test_sharing_a_single_day_counts_as_overlap(self):
        self.active(date(2026, 1, 1), date(2026, 6, 30))
        self.assertRejected(date(2026, 6, 30), date(2026, 12, 31))

    def test_a_lease_that_starts_the_day_after_is_fine(self):
        self.active(date(2026, 1, 1), date(2026, 6, 30))
        self.active(date(2026, 7, 1), date(2026, 12, 31))

    def test_a_lease_fully_inside_another_is_rejected(self):
        self.active(date(2026, 1, 1), date(2026, 12, 31))
        self.assertRejected(date(2026, 3, 1), date(2026, 3, 31))

    def test_an_open_ended_active_lease_blocks_any_later_lease(self):
        self.active(date(2026, 1, 1), None)
        self.assertRejected(date(2030, 1, 1), date(2030, 12, 31))

    def test_an_open_ended_lease_does_not_block_an_earlier_one(self):
        self.active(date(2026, 1, 1), None)
        self.active(date(2024, 1, 1), date(2024, 12, 31))

    def test_two_open_ended_active_leases_are_rejected(self):
        self.active(date(2026, 1, 1), None)
        self.assertRejected(date(2027, 1, 1), None)

    def test_the_same_dates_on_another_unit_are_fine(self):
        self.active(date(2026, 1, 1), date(2026, 12, 31))
        self.active(date(2026, 1, 1), date(2026, 12, 31), unit=self.other_unit)

    def test_only_active_leases_occupy_a_unit(self):
        self.active(date(2026, 1, 1), date(2026, 12, 31))
        for status in (LeaseStatus.DRAFT, LeaseStatus.ENDED, LeaseStatus.TERMINATED):
            self.make_lease(status=status, start_date=date(2026, 3, 1), end_date=date(2026, 3, 31))

    def test_a_draft_cannot_be_activated_over_an_active_lease(self):
        self.active(date(2026, 1, 1), date(2026, 12, 31))
        draft = self.make_lease(start_date=date(2026, 3, 1), end_date=date(2026, 3, 31))
        draft.status = LeaseStatus.ACTIVE
        with self.assertRaises(IntegrityError), transaction.atomic():
            draft.save()

    def test_ending_a_lease_frees_the_unit(self):
        old = self.active(date(2026, 1, 1), date(2026, 12, 31))
        old.status = LeaseStatus.ENDED
        old.save()
        self.active(date(2026, 6, 1), date(2026, 12, 31))

    def test_a_lease_does_not_clash_with_itself_when_edited(self):
        lease = self.active(date(2026, 1, 1), date(2026, 6, 30))
        lease.notes = 'renewed verbally'
        lease.end_date = date(2026, 9, 30)
        lease.save()


class LeaseTenantModelTests(LeasingTestCase):
    def setUp(self):
        super().setUp()
        self.lease = self.make_lease()

    def add(self, tenant, **kwargs):
        defaults = {'organisation': self.organisation, 'lease': self.lease, 'tenant': tenant}
        return LeaseTenant.objects.create(**{**defaults, **kwargs})

    def test_str_names_tenant_and_lease(self):
        row = self.add(self.make_tenant(1))
        self.assertEqual(str(row), 'Tenant 1 on A4 from 2026-01-01')

    def test_not_primary_by_default(self):
        self.assertFalse(self.add(self.make_tenant(1)).is_primary)

    def test_a_lease_can_have_several_tenants_with_one_primary(self):
        self.add(self.make_tenant(1), is_primary=True)
        self.add(self.make_tenant(2))
        self.add(self.make_tenant(3))
        self.assertEqual(self.lease.tenants.count(), 3)

    def test_a_second_primary_on_one_lease_is_rejected(self):
        self.add(self.make_tenant(1), is_primary=True)
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.add(self.make_tenant(2), is_primary=True)

    def test_each_lease_has_its_own_primary(self):
        other = self.make_lease(unit=self.other_unit)
        self.add(self.make_tenant(1), is_primary=True)
        self.add(self.make_tenant(2), is_primary=True, lease=other)

    def test_the_same_tenant_cannot_be_on_a_lease_twice(self):
        tenant = self.make_tenant(1)
        self.add(tenant)
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.add(tenant)

    def test_one_tenant_can_be_on_several_leases(self):
        tenant = self.make_tenant(1)
        other = self.make_lease(unit=self.other_unit)
        self.add(tenant, is_primary=True)
        self.add(tenant, is_primary=True, lease=other)
        self.assertEqual(tenant.leases.count(), 2)

    def test_primary_is_listed_first(self):
        self.add(self.make_tenant(1))
        primary = self.add(self.make_tenant(2), is_primary=True)
        self.assertEqual(self.lease.lease_tenants.first(), primary)

    def test_a_tenant_on_a_lease_cannot_be_deleted(self):
        tenant = self.make_tenant(1)
        self.add(tenant)
        with self.assertRaises(ProtectedError):
            tenant.delete()

    def test_deleting_a_lease_removes_its_tenant_rows_but_not_the_tenants(self):
        tenant = self.make_tenant(1)
        self.add(tenant)
        self.lease.delete()
        self.assertFalse(LeaseTenant.objects.exists())
        self.assertTrue(Tenant.objects.filter(pk=tenant.pk).exists())
