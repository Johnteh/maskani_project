from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import F, Q

from identity.models import OrganisationOwnedModel


class InvoiceStatus(models.TextChoices):
    """DRAFT can still change. ISSUED is final. VOID is cancelled, and its period can be billed again."""

    DRAFT = 'DRAFT', 'Draft'
    ISSUED = 'ISSUED', 'Issued'
    VOID = 'VOID', 'Void'


class InvoiceType(models.TextChoices):
    """PERIODIC is the regular rent and charges invoice for a period. ADDITIONAL is any other invoice raised for a lease."""

    PERIODIC = 'PERIODIC', 'Periodic'
    ADDITIONAL = 'ADDITIONAL', 'Additional'


class Invoice(OrganisationOwnedModel):
    """
    What a lease owes for one period (amounts in KES). Lines hold the detail; `total` is copied from
    them when the invoice is issued and never changes after that. Payments are recorded elsewhere,
    so an invoice does not know whether it has been paid.
    """

    lease = models.ForeignKey('leasing.Lease', on_delete=models.PROTECT, related_name='invoices')
    invoice_type = models.CharField(max_length=10, choices=InvoiceType.choices, default=InvoiceType.PERIODIC)
    invoice_number = models.CharField(max_length=30, blank=True, help_text='Given when the invoice is issued.')
    period_start = models.DateField()
    period_end = models.DateField()
    issue_date = models.DateField(null=True, blank=True)
    due_date = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=10, choices=InvoiceStatus.choices, default=InvoiceStatus.DRAFT)
    total = models.DecimalField(max_digits=12, decimal_places=2, default=0, validators=[MinValueValidator(0)])
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ('-period_start', '-id')
        constraints = [
            models.CheckConstraint(condition=Q(period_end__gte=F('period_start')), name='invoice_period_end_not_before_start'),
            models.CheckConstraint(
                condition=Q(due_date__isnull=True) | Q(issue_date__isnull=True) | Q(due_date__gte=F('issue_date')),
                name='invoice_due_not_before_issue',
            ),
            # an issued invoice must be identifiable and dated
            models.CheckConstraint(
                condition=~Q(status=InvoiceStatus.ISSUED) | (Q(issue_date__isnull=False) & ~Q(invoice_number='')),
                name='issued_invoice_has_number_and_date',
            ),
            # the regular invoice is raised once per lease period, however many times billing runs;
            # voiding it frees the period. Additional invoices are not limited.
            models.UniqueConstraint(
                fields=['lease', 'period_start', 'period_end'],
                condition=Q(invoice_type=InvoiceType.PERIODIC) & ~Q(status=InvoiceStatus.VOID),
                name='one_live_periodic_invoice_per_lease_period',
            ),
            # numbers are unique within an organisation; drafts have none yet
            models.UniqueConstraint(
                fields=['organisation', 'invoice_number'],
                condition=~Q(invoice_number=''),
                name='unique_invoice_number_per_organisation',
            ),
        ]

    def __str__(self):
        return self.invoice_number or f'Draft for {self.lease} ({self.period_start})'


class LineKind(models.TextChoices):
    RENT = 'RENT', 'Rent'
    CHARGE = 'CHARGE', 'Service charge'


class InvoiceLine(OrganisationOwnedModel):
    """One amount on an invoice: the rent, or a service charge such as garbage or security."""

    invoice = models.ForeignKey(Invoice, on_delete=models.CASCADE, related_name='lines')
    kind = models.CharField(max_length=10, choices=LineKind.choices)
    charge_type = models.ForeignKey(
        'catalogue.ChargeType',
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name='invoice_lines',
        help_text='Set for a service charge line, empty for rent.',
    )
    description = models.CharField(max_length=200)
    amount = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(0)])

    class Meta:
        ordering = ('id',)
        constraints = [
            models.CheckConstraint(
                condition=(Q(kind=LineKind.RENT) & Q(charge_type__isnull=True))
                | (Q(kind=LineKind.CHARGE) & Q(charge_type__isnull=False)),
                name='invoice_line_kind_matches_charge_type',
            ),
        ]

    def __str__(self):
        return f'{self.description}: {self.amount}'
