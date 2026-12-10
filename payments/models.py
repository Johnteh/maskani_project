from decimal import Decimal

from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q, Sum
from django.utils import timezone

from identity.models import OrganisationOwnedModel


class PaymentMethod(models.TextChoices):
    MPESA = 'MPESA', 'M-Pesa'
    BANK = 'BANK', 'Bank transfer'
    CASH = 'CASH', 'Cash'
    CHEQUE = 'CHEQUE', 'Cheque'


class PaymentStatus(models.TextChoices):
    """RECEIVED counts towards invoices. REVERSED is money that did not stand, e.g. a bounced cheque."""

    RECEIVED = 'RECEIVED', 'Received'
    REVERSED = 'REVERSED', 'Reversed'


class Payment(OrganisationOwnedModel):
    """
    Money received from a tenant (amount in KES). A payment is never deleted: a mistake is marked
    REVERSED. Which invoices it pays is in PaymentAllocation, so one payment can cover several
    invoices and part of a payment can stay unallocated (a credit).
    """

    tenant = models.ForeignKey('partners.Tenant', on_delete=models.PROTECT, related_name='payments')
    amount = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal('0.01'))])
    payment_method = models.CharField(max_length=10, choices=PaymentMethod.choices)
    reference = models.CharField(
        max_length=50, blank=True, help_text='M-Pesa code, bank reference or cheque number. Empty for cash.'
    )
    received_at = models.DateTimeField(default=timezone.now)
    status = models.CharField(max_length=10, choices=PaymentStatus.choices, default=PaymentStatus.RECEIVED)
    notes = models.TextField(blank=True)
    invoices = models.ManyToManyField('billing.Invoice', through='PaymentAllocation', related_name='payments')

    class Meta:
        ordering = ('-received_at', '-id')
        constraints = [
            models.CheckConstraint(condition=Q(amount__gt=0), name='payment_amount_positive'),
            # the same M-Pesa code or bank reference cannot be recorded twice, e.g. when a callback is retried
            models.UniqueConstraint(
                fields=['organisation', 'payment_method', 'reference'],
                condition=~Q(reference=''),
                name='unique_payment_reference_per_payment_method',
            ),
        ]

    def __str__(self):
        return f'{self.get_payment_method_display()} {self.amount} from {self.tenant}'

    @property
    def allocated(self):
        """How much of this payment has been put towards invoices."""
        return self.allocations.aggregate(total=Sum('amount'))['total'] or Decimal('0')

    @property
    def unallocated(self):
        """What is left over, held as credit for the tenant."""
        return self.amount - self.allocated


class PaymentAllocation(OrganisationOwnedModel):
    """Part of a payment put towards one invoice (amount in KES)."""

    payment = models.ForeignKey(Payment, on_delete=models.PROTECT, related_name='allocations')
    invoice = models.ForeignKey('billing.Invoice', on_delete=models.PROTECT, related_name='allocations')
    amount = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal('0.01'))])

    class Meta:
        ordering = ('id',)
        constraints = [
            models.CheckConstraint(condition=Q(amount__gt=0), name='allocation_amount_positive'),
            models.UniqueConstraint(fields=['payment', 'invoice'], name='one_allocation_per_payment_and_invoice'),
        ]

    def __str__(self):
        return f'{self.amount} of payment {self.payment_id} to {self.invoice}'
