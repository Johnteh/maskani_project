from datetime import date
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.test import TestCase

from catalogue.models import ChargeType
from identity.models import Organisation
from leasing.models import Lease
from properties.models import Property, Unit

from .models import Invoice, InvoiceLine, InvoiceStatus, InvoiceType, LineKind


class BillingTestCase(TestCase):
    def setUp(self):
        self.organisation = Organisation.objects.create(name='Kilimani Ltd')
        self.other_organisation = Organisation.objects.create(name='Karen Ltd')
        property_ = Property.objects.create(organisation=self.organisation, name='Kilimani Court', address='x')
        self.unit = Unit.objects.create(
            organisation=self.organisation, property=property_, unit_number='A4', rent=Decimal('25000')
        )
        self.lease = Lease.objects.create(
            organisation=self.organisation, unit=self.unit, start_date=date(2026, 1, 1), rent=Decimal('25000')
        )
        self.other_lease = Lease.objects.create(
            organisation=self.organisation,
            unit=Unit.objects.create(
                organisation=self.organisation, property=property_, unit_number='A5', rent=Decimal('25000')
            ),
            start_date=date(2026, 1, 1),
            rent=Decimal('25000'),
        )
        self.service = ChargeType.objects.create(code='SERVICE_CHARGE', name='Service charge')

    def make_invoice(self, **kwargs):
        defaults = {
            'organisation': self.organisation,
            'lease': self.lease,
            'period_start': date(2026, 1, 1),
            'period_end': date(2026, 1, 31),
        }
        return Invoice.objects.create(**{**defaults, **kwargs})

    def issue(self, number, **kwargs):
        return self.make_invoice(
            status=InvoiceStatus.ISSUED, invoice_number=number, issue_date=date(2026, 1, 1), due_date=date(2026, 1, 5), **kwargs
        )


class InvoiceModelTests(BillingTestCase):
    def test_defaults(self):
        invoice = self.make_invoice()
        self.assertEqual(invoice.status, InvoiceStatus.DRAFT)
        self.assertEqual(invoice.total, 0)
        self.assertEqual(invoice.invoice_number, '')
        self.assertIsNone(invoice.issue_date)

    def test_str_uses_the_number_once_issued(self):
        self.assertEqual(str(self.issue('INV-000001')), 'INV-000001')

    def test_str_of_a_draft_names_the_lease_and_period(self):
        self.assertEqual(str(self.make_invoice()), 'Draft for A4 from 2026-01-01 (2026-01-01)')

    def test_period_end_before_start_is_rejected(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.make_invoice(period_start=date(2026, 2, 1), period_end=date(2026, 1, 1))

    def test_due_date_before_issue_date_is_rejected(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.make_invoice(issue_date=date(2026, 1, 10), due_date=date(2026, 1, 5))

    def test_an_issued_invoice_needs_a_number_and_an_issue_date(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.make_invoice(status=InvoiceStatus.ISSUED, issue_date=date(2026, 1, 1))
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.make_invoice(status=InvoiceStatus.ISSUED, invoice_number='INV-1')

    def test_a_negative_total_fails_validation(self):
        invoice = self.make_invoice()
        invoice.total = Decimal('-1')
        with self.assertRaises(ValidationError) as caught:
            invoice.full_clean()
        self.assertIn('total', caught.exception.message_dict)

    def test_newest_period_first(self):
        jan = self.make_invoice()
        feb = self.make_invoice(period_start=date(2026, 2, 1), period_end=date(2026, 2, 28))
        self.assertEqual(list(Invoice.objects.all()), [feb, jan])

    def test_a_lease_with_invoices_cannot_be_deleted(self):
        self.make_invoice()
        with self.assertRaises(ProtectedError):
            self.lease.delete()

    def test_the_lease_reaches_its_invoices(self):
        invoice = self.make_invoice()
        self.assertEqual(list(self.lease.invoices.all()), [invoice])


class InvoiceUniquenessTests(BillingTestCase):
    def test_invoices_are_periodic_by_default(self):
        self.assertEqual(self.make_invoice().invoice_type, InvoiceType.PERIODIC)

    def test_an_unknown_invoice_type_fails_validation(self):
        invoice = self.make_invoice()
        invoice.invoice_type = 'CREDIT'
        with self.assertRaises(ValidationError) as caught:
            invoice.full_clean()
        self.assertIn('invoice_type', caught.exception.message_dict)

    def test_a_lease_period_gets_one_periodic_invoice(self):
        self.make_invoice()
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.make_invoice()

    def test_additional_invoices_can_share_a_period_with_the_periodic_one(self):
        self.make_invoice()
        self.make_invoice(invoice_type=InvoiceType.ADDITIONAL)

    def test_a_period_can_have_several_additional_invoices(self):
        self.make_invoice(invoice_type=InvoiceType.ADDITIONAL)
        self.make_invoice(invoice_type=InvoiceType.ADDITIONAL)
        self.make_invoice(invoice_type=InvoiceType.ADDITIONAL, status=InvoiceStatus.ISSUED,
                          invoice_number='INV-9', issue_date=date(2026, 1, 1))

    def test_an_additional_invoice_does_not_block_the_periodic_one(self):
        self.make_invoice(invoice_type=InvoiceType.ADDITIONAL)
        self.make_invoice()

    def test_another_period_or_another_lease_is_fine(self):
        self.make_invoice()
        self.make_invoice(period_start=date(2026, 2, 1), period_end=date(2026, 2, 28))
        self.make_invoice(lease=self.other_lease)

    def test_voiding_an_invoice_frees_its_period(self):
        first = self.make_invoice()
        first.status = InvoiceStatus.VOID
        first.save()
        self.make_invoice()

    def test_several_voids_for_one_period_are_fine(self):
        self.make_invoice(status=InvoiceStatus.VOID)
        self.make_invoice(status=InvoiceStatus.VOID)

    def test_drafts_may_all_have_a_blank_number(self):
        self.make_invoice()
        self.make_invoice(period_start=date(2026, 2, 1), period_end=date(2026, 2, 28))

    def test_a_number_is_unique_within_an_organisation(self):
        self.issue('INV-000001')
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.issue('INV-000001', period_start=date(2026, 2, 1), period_end=date(2026, 2, 28))

    def test_two_organisations_can_use_the_same_number(self):
        self.issue('INV-000001')
        other_property = Property.objects.create(organisation=self.other_organisation, name='Karen House', address='x')
        other_unit = Unit.objects.create(
            organisation=self.other_organisation, property=other_property, unit_number='B1', rent=Decimal('1')
        )
        other_lease = Lease.objects.create(
            organisation=self.other_organisation, unit=other_unit, start_date=date(2026, 1, 1), rent=Decimal('1')
        )
        self.issue('INV-000001', organisation=self.other_organisation, lease=other_lease)


class InvoiceLineModelTests(BillingTestCase):
    def setUp(self):
        super().setUp()
        self.invoice = self.make_invoice()

    def line(self, **kwargs):
        defaults = {
            'organisation': self.organisation,
            'invoice': self.invoice,
            'kind': LineKind.RENT,
            'description': 'Rent for January',
            'amount': Decimal('25000'),
        }
        return InvoiceLine.objects.create(**{**defaults, **kwargs})

    def test_str_shows_description_and_amount(self):
        self.assertEqual(str(self.line()), 'Rent for January: 25000')

    def test_rent_line_has_no_charge_type(self):
        self.line().full_clean()

    def test_service_charge_line_needs_a_charge_type(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.line(kind=LineKind.CHARGE)

    def test_a_service_charge_line_with_a_charge_type_is_fine(self):
        self.line(kind=LineKind.CHARGE, charge_type=self.service, description='Service charge')

    def test_rent_line_cannot_carry_a_charge_type(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.line(kind=LineKind.RENT, charge_type=self.service)

    def test_an_unknown_kind_fails_validation(self):
        line = self.line()
        line.kind = 'FEE'
        with self.assertRaises(ValidationError) as caught:
            line.full_clean()
        self.assertIn('kind', caught.exception.message_dict)

    def test_a_negative_amount_fails_validation(self):
        line = self.line()
        line.amount = Decimal('-5')
        with self.assertRaises(ValidationError) as caught:
            line.full_clean()
        self.assertIn('amount', caught.exception.message_dict)

    def test_lines_stay_in_the_order_they_were_added(self):
        rent = self.line()
        charge = self.line(kind=LineKind.CHARGE, charge_type=self.service, description='Service', amount=Decimal('2000'))
        self.assertEqual(list(self.invoice.lines.all()), [rent, charge])

    def test_deleting_an_invoice_removes_its_lines(self):
        self.line()
        self.invoice.delete()
        self.assertFalse(InvoiceLine.objects.exists())

    def test_a_charge_type_used_on_an_invoice_cannot_be_deleted(self):
        self.line(kind=LineKind.CHARGE, charge_type=self.service, description='Service')
        with self.assertRaises(ProtectedError):
            self.service.delete()
