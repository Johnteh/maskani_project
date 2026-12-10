from datetime import date, datetime, timezone as dt_timezone
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.test import TestCase
from django.utils import timezone

from billing.models import Invoice
from identity.models import Organisation
from leasing.models import Lease
from partners.models import Tenant
from properties.models import Property, Unit

from .models import Payment, PaymentAllocation, PaymentMethod, PaymentStatus


class PaymentsTestCase(TestCase):
    def setUp(self):
        self.organisation = Organisation.objects.create(name='Kilimani Ltd')
        self.other_organisation = Organisation.objects.create(name='Karen Ltd')
        self.property = Property.objects.create(organisation=self.organisation, name='Kilimani Court', address='x')
        self.unit = Unit.objects.create(
            organisation=self.organisation, property=self.property, unit_number='A4', rent=Decimal('25000')
        )
        self.lease = Lease.objects.create(
            organisation=self.organisation, unit=self.unit, start_date=date(2026, 1, 1), rent=Decimal('25000')
        )
        self.tenant = Tenant.objects.create(organisation=self.organisation, name='Jane Wanjiru', phone='+254700000001')

    def make_invoice(self, month=1, **kwargs):
        defaults = {
            'organisation': self.organisation,
            'lease': self.lease,
            'period_start': date(2026, month, 1),
            'period_end': date(2026, month, 28),
            'total': Decimal('25000'),
        }
        return Invoice.objects.create(**{**defaults, **kwargs})

    def make_payment(self, **kwargs):
        defaults = {
            'organisation': self.organisation,
            'tenant': self.tenant,
            'amount': Decimal('25000'),
            'payment_method': PaymentMethod.MPESA,
            'reference': 'QGH7XK2LMN',
        }
        return Payment.objects.create(**{**defaults, **kwargs})

    def allocate(self, payment, invoice, amount):
        return PaymentAllocation.objects.create(
            organisation=self.organisation, payment=payment, invoice=invoice, amount=Decimal(amount)
        )


class PaymentModelTests(PaymentsTestCase):
    def test_str_names_payment_method_amount_and_tenant(self):
        self.assertEqual(str(self.make_payment()), 'M-Pesa 25000 from Jane Wanjiru')

    def test_defaults(self):
        payment = self.make_payment()
        self.assertEqual(payment.status, PaymentStatus.RECEIVED)
        self.assertIsNotNone(payment.received_at)
        self.assertEqual(payment.notes, '')

    def test_received_at_defaults_to_now(self):
        before = timezone.now()
        payment = self.make_payment()
        self.assertGreaterEqual(payment.received_at, before)
        self.assertLessEqual(payment.received_at, timezone.now())

    def test_cash_needs_no_reference(self):
        payment = self.make_payment(payment_method=PaymentMethod.CASH, reference='')
        payment.full_clean()

    def test_zero_or_negative_amounts_are_rejected_by_the_database(self):
        for amount in ('0', '-100'):
            with self.assertRaises(IntegrityError), transaction.atomic():
                self.make_payment(amount=Decimal(amount), reference=f'R{amount}')

    def test_zero_or_negative_amounts_fail_validation(self):
        for amount in ('0', '-100'):
            payment = Payment(
                organisation=self.organisation, tenant=self.tenant, amount=Decimal(amount), payment_method=PaymentMethod.CASH
            )
            with self.assertRaises(ValidationError) as caught:
                payment.full_clean()
            self.assertIn('amount', caught.exception.message_dict)

    def test_an_unknown_payment_method_or_status_fails_validation(self):
        payment = self.make_payment()
        payment.payment_method, payment.status = 'CRYPTO', 'PENDING'
        with self.assertRaises(ValidationError) as caught:
            payment.full_clean()
        self.assertEqual({'payment_method', 'status'}, set(caught.exception.message_dict) & {'payment_method', 'status'})

    def test_newest_payment_first(self):
        old = self.make_payment(received_at=datetime(2026, 1, 5, tzinfo=dt_timezone.utc), reference='A1')
        new = self.make_payment(received_at=datetime(2026, 2, 5, tzinfo=dt_timezone.utc), reference='A2')
        self.assertEqual(list(Payment.objects.all()), [new, old])

    def test_a_tenant_with_payments_cannot_be_deleted(self):
        self.make_payment()
        with self.assertRaises(ProtectedError):
            self.tenant.delete()

    def test_the_tenant_reaches_their_payments(self):
        payment = self.make_payment()
        self.assertEqual(list(self.tenant.payments.all()), [payment])


class PaymentReferenceTests(PaymentsTestCase):
    def test_the_same_reference_cannot_be_recorded_twice(self):
        self.make_payment()
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.make_payment()

    def test_cash_payments_may_all_have_no_reference(self):
        self.make_payment(payment_method=PaymentMethod.CASH, reference='')
        self.make_payment(payment_method=PaymentMethod.CASH, reference='')

    def test_the_same_reference_under_another_payment_method_is_fine(self):
        self.make_payment(reference='123456', payment_method=PaymentMethod.BANK)
        self.make_payment(reference='123456', payment_method=PaymentMethod.CHEQUE)

    def test_two_organisations_can_have_the_same_reference(self):
        self.make_payment()
        other = Tenant.objects.create(organisation=self.other_organisation, name='Other', phone='+254700000002')
        self.make_payment(organisation=self.other_organisation, tenant=other)

    def test_a_reversed_payment_still_holds_its_reference(self):
        payment = self.make_payment()
        payment.status = PaymentStatus.REVERSED
        payment.save()
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.make_payment()


class PaymentAllocationModelTests(PaymentsTestCase):
    def test_str_names_amount_payment_and_invoice(self):
        payment, invoice = self.make_payment(), self.make_invoice()
        row = self.allocate(payment, invoice, '1000')
        self.assertEqual(str(row), f'1000 of payment {payment.pk} to {invoice}')

    def test_one_payment_can_pay_several_invoices(self):
        payment = self.make_payment(amount=Decimal('50000'))
        self.allocate(payment, self.make_invoice(1), '25000')
        self.allocate(payment, self.make_invoice(2), '25000')
        self.assertEqual(payment.allocations.count(), 2)

    def test_one_invoice_can_be_paid_by_several_payments(self):
        invoice = self.make_invoice()
        self.allocate(self.make_payment(amount=Decimal('10000'), reference='A'), invoice, '10000')
        self.allocate(self.make_payment(amount=Decimal('15000'), reference='B'), invoice, '15000')
        self.assertEqual(invoice.allocations.count(), 2)

    def test_a_payment_reaches_its_invoices_and_an_invoice_its_payments(self):
        payment, other = self.make_payment(amount=Decimal('50000')), self.make_payment(reference='B')
        jan, feb = self.make_invoice(1), self.make_invoice(2)
        self.allocate(payment, jan, '25000')
        self.allocate(payment, feb, '25000')
        self.allocate(other, jan, '1000')
        self.assertEqual(set(payment.invoices.all()), {jan, feb})
        self.assertEqual(set(jan.payments.all()), {payment, other})
        self.assertEqual(list(feb.payments.all()), [payment])

    def test_payments_can_be_filtered_by_invoice(self):
        payment, unrelated = self.make_payment(), self.make_payment(reference='B')
        invoice = self.make_invoice()
        self.allocate(payment, invoice, '25000')
        self.assertEqual(list(Payment.objects.filter(invoices=invoice)), [payment])
        self.assertNotIn(unrelated, Payment.objects.filter(invoices=invoice))

    def test_a_payment_allocates_to_an_invoice_only_once(self):
        payment, invoice = self.make_payment(), self.make_invoice()
        self.allocate(payment, invoice, '1000')
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.allocate(payment, invoice, '2000')

    def test_zero_or_negative_allocations_are_rejected(self):
        payment, invoice = self.make_payment(), self.make_invoice()
        for amount in ('0', '-5'):
            with self.assertRaises(IntegrityError), transaction.atomic():
                self.allocate(payment, invoice, amount)

    def test_a_paid_invoice_cannot_be_deleted(self):
        invoice = self.make_invoice()
        self.allocate(self.make_payment(), invoice, '25000')
        with self.assertRaises(ProtectedError):
            invoice.delete()

    def test_a_payment_with_allocations_cannot_be_deleted(self):
        payment = self.make_payment()
        self.allocate(payment, self.make_invoice(), '25000')
        with self.assertRaises(ProtectedError):
            payment.delete()


class PaymentBalanceTests(PaymentsTestCase):
    def test_an_unallocated_payment_is_all_credit(self):
        payment = self.make_payment(amount=Decimal('30000'))
        self.assertEqual(payment.allocated, 0)
        self.assertEqual(payment.unallocated, Decimal('30000'))

    def test_allocated_and_unallocated_add_up_to_the_amount(self):
        payment = self.make_payment(amount=Decimal('30000'))
        self.allocate(payment, self.make_invoice(1), '25000')
        self.assertEqual(payment.allocated, Decimal('25000'))
        self.assertEqual(payment.unallocated, Decimal('5000'))

    def test_a_fully_allocated_payment_has_nothing_left(self):
        payment = self.make_payment(amount=Decimal('50000'))
        self.allocate(payment, self.make_invoice(1), '25000')
        self.allocate(payment, self.make_invoice(2), '25000')
        self.assertEqual(payment.unallocated, 0)
