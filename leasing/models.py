from django.contrib.postgres.constraints import ExclusionConstraint
from django.contrib.postgres.fields import DateRangeField, RangeOperators
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import F, Func, Q, Value

from identity.models import OrganisationOwnedModel
from properties.models import Frequency


class LeaseStatus(models.TextChoices):
    """Where a lease is in its life. Only an ACTIVE lease occupies its unit."""

    DRAFT = 'DRAFT', 'Draft'
    ACTIVE = 'ACTIVE', 'Active'
    ENDED = 'ENDED', 'Ended'
    TERMINATED = 'TERMINATED', 'Terminated early'


class Lease(OrganisationOwnedModel):
    """
    An agreement for one tenant party to rent one unit (amounts in KES). Who is on the lease is in
    LeaseTenant. The landlord is not stored here: it is the unit's property's landlord.
    """

    unit = models.ForeignKey('properties.Unit', on_delete=models.PROTECT, related_name='leases')
    lease_agent = models.ForeignKey(
        'partners.Agent',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='leases',
        help_text='The agent who brought the tenant and earns commission, if any.',
    )
    start_date = models.DateField()
    end_date = models.DateField(null=True, blank=True, help_text='Empty for an open-ended lease.')
    rent = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(0)],
        help_text='Agreed rent per frequency. Copied from the unit when the lease is made, so later unit changes leave it alone.',
    )
    frequency = models.CharField(max_length=20, choices=Frequency.choices, default=Frequency.MONTHLY)
    deposit = models.DecimalField(max_digits=12, decimal_places=2, default=0, validators=[MinValueValidator(0)])
    status = models.CharField(max_length=20, choices=LeaseStatus.choices, default=LeaseStatus.DRAFT)
    terminated_on = models.DateField(null=True, blank=True)
    termination_reason = models.TextField(blank=True)
    notes = models.TextField(blank=True)
    tenants = models.ManyToManyField('partners.Tenant', through='LeaseTenant', related_name='leases')

    class Meta:
        ordering = ('-start_date', '-id')
        constraints = [
            models.CheckConstraint(
                condition=Q(end_date__isnull=True) | Q(end_date__gte=F('start_date')),
                name='lease_end_not_before_start',
            ),
            # A unit cannot be let twice at once. An open-ended lease has no upper bound.
            ExclusionConstraint(
                name='lease_no_overlap_per_unit',
                expressions=[
                    ('unit', RangeOperators.EQUAL),
                    (
                        Func(F('start_date'), F('end_date'), Value('[]'), function='daterange', output_field=DateRangeField()),
                        RangeOperators.OVERLAPS,
                    ),
                ],
                condition=Q(status=LeaseStatus.ACTIVE),
            ),
        ]

    def __str__(self):
        return f'{self.unit} from {self.start_date}'

    @property
    def landlord(self):
        """The owner, read from the unit's property so there is only one place to change it. May be None."""
        return self.unit.property.landlord


class LeaseTenant(OrganisationOwnedModel):
    """One tenant on a lease. Several can share a lease; exactly one is the primary contact."""

    lease = models.ForeignKey(Lease, on_delete=models.CASCADE, related_name='lease_tenants')
    tenant = models.ForeignKey('partners.Tenant', on_delete=models.PROTECT, related_name='lease_tenants')
    is_primary = models.BooleanField(default=False)

    class Meta:
        ordering = ('-is_primary', 'id')
        constraints = [
            models.UniqueConstraint(fields=['lease', 'tenant'], name='one_row_per_tenant_per_lease'),
            models.UniqueConstraint(
                fields=['lease'],
                condition=Q(is_primary=True),
                name='one_primary_tenant_per_lease',
            ),
        ]

    def __str__(self):
        return f'{self.tenant} on {self.lease}'
