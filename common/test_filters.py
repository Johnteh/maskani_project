from datetime import date, datetime, timezone as dt_timezone
from decimal import Decimal

from django.test import TestCase
from rest_framework import serializers
from rest_framework.generics import ListAPIView
from rest_framework.permissions import AllowAny
from rest_framework.test import APIRequestFactory

from billing.models import Invoice, InvoiceStatus
from identity.models import Organisation
from leasing.models import Lease
from partners.models import Tenant
from payments.models import Payment, PaymentMethod
from properties.models import Property, Unit

from .filters import CharInFilter, DateFromFilter, DateToFilter, FilterSet, NumberInFilter


class InvoiceFilter(FilterSet):
    status = CharInFilter()
    id = NumberInFilter()
    issue_date_from = DateFromFilter(field_name='issue_date')
    issue_date_to = DateToFilter(field_name='issue_date')

    class Meta:
        model = Invoice
        fields = []


class PaymentFilter(FilterSet):
    received_at_from = DateFromFilter(field_name='received_at', by_day=True)
    received_at_to = DateToFilter(field_name='received_at', by_day=True)

    class Meta:
        model = Payment
        fields = []


class InvoiceSerializer(serializers.ModelSerializer):
    class Meta:
        model = Invoice
        fields = ('id', 'status', 'issue_date')


class InvoiceList(ListAPIView):
    """A bare list view that gets its filter backend from the project settings, as a real viewset does."""

    queryset = Invoice.objects.order_by('id')
    serializer_class = InvoiceSerializer
    filterset_class = InvoiceFilter
    ordering_fields = ['id', 'period_start']
    search_fields = ['invoice_number', 'notes']
    permission_classes = [AllowAny]
    authentication_classes = []


class FilterTestCase(TestCase):
    def setUp(self):
        self.organisation = Organisation.objects.create(name='Kilimani Ltd')
        property_ = Property.objects.create(organisation=self.organisation, name='Kilimani Court', address='x')
        unit = Unit.objects.create(organisation=self.organisation, property=property_, unit_number='A4', rent=Decimal('1'))
        self.lease = Lease.objects.create(
            organisation=self.organisation, unit=unit, start_date=date(2026, 1, 1), rent=Decimal('1')
        )
        self.tenant = Tenant.objects.create(organisation=self.organisation, name='Jane', phone='+254700000001')

    def invoice(self, month, status=InvoiceStatus.DRAFT, issue_date=None):
        extra = {'invoice_number': f'INV-{month}', 'issue_date': issue_date} if status == InvoiceStatus.ISSUED else {}
        return Invoice.objects.create(
            organisation=self.organisation, lease=self.lease, period_start=date(2026, month, 1),
            period_end=date(2026, month, 28), status=status, **extra,
        )

    def payment(self, received_at, reference):
        return Payment.objects.create(
            organisation=self.organisation, tenant=self.tenant, amount=Decimal('100'),
            payment_method=PaymentMethod.MPESA, reference=reference, received_at=received_at,
        )

    def filtered(self, filterset, queryset, **params):
        return set(filterset(params, queryset=queryset).qs)


class CommaSeparatedFilterTests(FilterTestCase):
    def setUp(self):
        super().setUp()
        self.draft = self.invoice(1)
        self.issued = self.invoice(2, InvoiceStatus.ISSUED, date(2026, 2, 1))
        self.void = self.invoice(3, InvoiceStatus.VOID)

    def run_filter(self, **params):
        return self.filtered(InvoiceFilter, Invoice.objects.all(), **params)

    def test_no_filter_returns_everything(self):
        self.assertEqual(self.run_filter(), {self.draft, self.issued, self.void})

    def test_one_value(self):
        self.assertEqual(self.run_filter(status='ISSUED'), {self.issued})

    def test_several_values_are_or_ed(self):
        self.assertEqual(self.run_filter(status='ISSUED,VOID'), {self.issued, self.void})

    def test_an_unknown_value_matches_nothing(self):
        self.assertEqual(self.run_filter(status='PENDING'), set())

    def test_numbers(self):
        self.assertEqual(self.run_filter(id=f'{self.draft.pk},{self.void.pk}'), {self.draft, self.void})

    def test_a_non_number_in_a_number_list_is_invalid(self):
        self.assertFalse(InvoiceFilter({'id': '1,abc'}, queryset=Invoice.objects.all()).is_valid())


class DateRangeFilterTests(FilterTestCase):
    def setUp(self):
        super().setUp()
        self.jan = self.invoice(1, InvoiceStatus.ISSUED, date(2026, 1, 1))
        self.mid = self.invoice(2, InvoiceStatus.ISSUED, date(2026, 1, 15))
        self.end = self.invoice(3, InvoiceStatus.ISSUED, date(2026, 1, 31))
        self.feb = self.invoice(4, InvoiceStatus.ISSUED, date(2026, 2, 1))

    def run_filter(self, **params):
        return self.filtered(InvoiceFilter, Invoice.objects.all(), **params)

    def test_from_and_to_are_both_inclusive(self):
        result = self.run_filter(issue_date_from='2026-01-01', issue_date_to='2026-01-31')
        self.assertEqual(result, {self.jan, self.mid, self.end})

    def test_from_alone_has_no_upper_limit(self):
        self.assertEqual(self.run_filter(issue_date_from='2026-01-31'), {self.end, self.feb})

    def test_to_alone_has_no_lower_limit(self):
        self.assertEqual(self.run_filter(issue_date_to='2026-01-01'), {self.jan})

    def test_one_day_range(self):
        self.assertEqual(self.run_filter(issue_date_from='2026-01-15', issue_date_to='2026-01-15'), {self.mid})

    def test_a_reversed_range_is_empty_not_an_error(self):
        self.assertEqual(self.run_filter(issue_date_from='2026-02-01', issue_date_to='2026-01-01'), set())

    def test_an_impossible_date_is_invalid(self):
        for bad in ('2026-02-30', 'abc', '01/02/2026x'):
            filterset = InvoiceFilter({'issue_date_from': bad}, queryset=Invoice.objects.all())
            self.assertFalse(filterset.is_valid(), bad)


class DateFilterOnADatetimeFieldTests(FilterTestCase):
    """received_at is a moment stored in UTC. A day filter must read the day in Nairobi (UTC+3)."""

    def run_filter(self, **params):
        return self.filtered(PaymentFilter, Payment.objects.all(), **params)

    def test_just_after_nairobi_midnight_belongs_to_the_next_day(self):
        # 22:00 UTC on 31 Jan is 01:00 on 1 Feb in Nairobi
        payment = self.payment(datetime(2026, 1, 31, 22, 0, tzinfo=dt_timezone.utc), 'A1')
        self.assertEqual(self.run_filter(received_at_from='2026-02-01'), {payment})
        self.assertEqual(self.run_filter(received_at_to='2026-01-31'), set())

    def test_just_before_nairobi_midnight_stays_on_its_day(self):
        # 20:59 UTC on 31 Jan is 23:59 on 31 Jan in Nairobi
        payment = self.payment(datetime(2026, 1, 31, 20, 59, tzinfo=dt_timezone.utc), 'A2')
        self.assertEqual(self.run_filter(received_at_to='2026-01-31'), {payment})
        self.assertEqual(self.run_filter(received_at_from='2026-02-01'), set())

    def test_a_whole_month(self):
        inside = self.payment(datetime(2026, 1, 20, 9, 0, tzinfo=dt_timezone.utc), 'A3')
        self.payment(datetime(2026, 2, 20, 9, 0, tzinfo=dt_timezone.utc), 'A4')
        self.assertEqual(self.run_filter(received_at_from='2026-01-01', received_at_to='2026-01-31'), {inside})


class FilterBackendTests(FilterTestCase):
    """The backend is switched on in settings, so a view needs only a filterset_class."""

    def setUp(self):
        super().setUp()
        self.draft = self.invoice(1)
        self.issued = self.invoice(2, InvoiceStatus.ISSUED, date(2026, 2, 1))
        self.void = self.invoice(3, InvoiceStatus.VOID)

    def get(self, query=''):
        request = APIRequestFactory().get(f'/invoices/{query}')
        return InvoiceList.as_view()(request)

    def test_a_list_is_filtered_by_the_query_string(self):
        response = self.get('?status=ISSUED,VOID')
        self.assertEqual(response.status_code, 200)
        self.assertEqual([row['id'] for row in response.data['results']], [self.issued.pk, self.void.pk])

    def test_a_date_range_through_the_view(self):
        response = self.get('?issue_date_from=2026-02-01&issue_date_to=2026-02-28')
        self.assertEqual([row['id'] for row in response.data['results']], [self.issued.pk])

    def test_an_unfiltered_list_returns_everything(self):
        self.assertEqual(len(self.get().data['results']), 3)

    def test_an_invalid_value_is_400_and_names_the_filter(self):
        response = self.get('?issue_date_from=not-a-date')
        self.assertEqual(response.status_code, 400)
        self.assertIn('issue_date_from', response.data)

    def test_a_parameter_that_is_not_a_filter_is_ignored(self):
        self.assertEqual(len(self.get('?colour=red').data['results']), 3)


class OrderingAndSearchTests(FilterTestCase):
    """Ordering and search are switched on in settings; a view opts in with ordering_fields and search_fields."""

    def setUp(self):
        super().setUp()
        self.jan = self.invoice(1, InvoiceStatus.ISSUED, date(2026, 1, 5))
        self.feb = self.invoice(2, InvoiceStatus.ISSUED, date(2026, 2, 5))
        self.mar = self.invoice(3)
        Invoice.objects.filter(pk=self.mar.pk).update(notes='Includes door repair')

    def get(self, query=''):
        return InvoiceList.as_view()(APIRequestFactory().get(f'/invoices/{query}'))

    def ids(self, query):
        return [row['id'] for row in self.get(query).data['results']]

    def test_ordering_ascending_and_descending(self):
        self.assertEqual(self.ids('?ordering=period_start'), [self.jan.pk, self.feb.pk, self.mar.pk])
        self.assertEqual(self.ids('?ordering=-period_start'), [self.mar.pk, self.feb.pk, self.jan.pk])

    def test_a_field_that_is_not_in_ordering_fields_is_ignored(self):
        self.assertEqual(self.ids('?ordering=-status'), [self.jan.pk, self.feb.pk, self.mar.pk])

    def test_search_matches_part_of_a_listed_field_in_any_case(self):
        self.assertEqual(self.ids('?search=inv-2'), [self.feb.pk])
        self.assertEqual(self.ids('?search=DOOR'), [self.mar.pk])

    def test_search_words_may_match_different_fields(self):
        self.assertEqual(self.ids('?search=repair door'), [self.mar.pk])

    def test_search_finds_nothing_when_a_word_matches_no_field(self):
        self.assertEqual(self.ids('?search=repair INV-2'), [])

    def test_search_does_not_look_at_unlisted_fields(self):
        self.assertEqual(self.ids('?search=ISSUED'), [])

    def test_search_filters_and_ordering_combine(self):
        self.assertEqual(
            self.ids('?status=ISSUED&search=INV&ordering=-period_start'), [self.feb.pk, self.jan.pk]
        )


class BaseFilterSetTests(FilterTestCase):
    """Filters every FilterSet inherits from common.filters.FilterSet."""

    def run_filter(self, **params):
        return InvoiceFilter(params, queryset=Invoice.objects.all()).qs

    def test_created_range_reads_the_day_in_nairobi_time(self):
        early = self.invoice(1)
        late = self.invoice(2)
        # 22:00 UTC on 31 Jan is already 1 Feb in Nairobi
        Invoice.objects.filter(pk=early.pk).update(created_at=datetime(2026, 1, 31, 22, 0, tzinfo=dt_timezone.utc))
        Invoice.objects.filter(pk=late.pk).update(created_at=datetime(2026, 2, 10, 9, 0, tzinfo=dt_timezone.utc))
        self.assertEqual(set(self.run_filter(created_at_from=date(2026, 2, 1))), {early, late})
        self.assertEqual(list(self.run_filter(created_at_to=date(2026, 1, 31))), [])
        self.assertEqual(list(self.run_filter(created_at_from=date(2026, 2, 1), created_at_to=date(2026, 2, 1))), [early])

    def test_updated_range(self):
        old = self.invoice(1)
        new = self.invoice(2)
        Invoice.objects.filter(pk=old.pk).update(updated_at=datetime(2026, 1, 5, 9, 0, tzinfo=dt_timezone.utc))
        Invoice.objects.filter(pk=new.pk).update(updated_at=datetime(2026, 3, 5, 9, 0, tzinfo=dt_timezone.utc))
        self.assertEqual(list(self.run_filter(updated_at_to=date(2026, 2, 1))), [old])
        self.assertEqual(list(self.run_filter(updated_at_from=date(2026, 2, 1))), [new])

    def test_ref_id_finds_one_record(self):
        first = self.invoice(1)
        self.invoice(2)
        self.assertEqual(list(self.run_filter(ref_id=first.ref_id)), [first])

    def test_a_bad_ref_id_is_rejected(self):
        filterset = InvoiceFilter({'ref_id': 'nope'}, queryset=Invoice.objects.all())
        self.assertFalse(filterset.is_valid())
        self.assertIn('ref_id', filterset.errors)

    def test_resource_filters_still_work_next_to_the_inherited_ones(self):
        self.invoice(1, InvoiceStatus.ISSUED, date(2026, 1, 5))
        self.invoice(2)
        self.assertEqual(self.run_filter(status='ISSUED').count(), 1)
