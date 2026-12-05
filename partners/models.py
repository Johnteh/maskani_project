from django.conf import settings
from django.db import models

from common.phone import normalize_phone
from identity.models import OrganisationOwnedModel, phone_validator


class Partner(OrganisationOwnedModel):
    """
    Base for the people and companies an organisation deals with (landlord, tenant, agent).
    Each role has its own table, so the same person can be added once per role.
    """

    name = models.CharField(max_length=150)
    phone = models.CharField(max_length=16, validators=[phone_validator])
    email = models.EmailField(blank=True)
    id_number = models.CharField(max_length=30, blank=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='%(app_label)s_%(class)s_set',
        help_text='Set only if this person has a login.',
    )
    is_active = models.BooleanField(default=True)

    class Meta:
        abstract = True
        ordering = ('name',)
        constraints = [
            models.UniqueConstraint(
                fields=['organisation', 'phone'],
                name='%(app_label)s_%(class)s_unique_phone_per_organisation',
            ),
            models.UniqueConstraint(
                fields=['organisation', 'user'],
                condition=models.Q(user__isnull=False),
                name='%(app_label)s_%(class)s_unique_user_per_organisation',
            ),
        ]

    def save(self, *args, **kwargs):
        # so 0712... and +254712... are the same number
        self.phone = normalize_phone(self.phone)
        super().save(*args, **kwargs)


class Landlord(Partner):
    """The owner of a property."""


class Tenant(Partner):
    """A person or company that rents a unit."""


class Agent(Partner):
    """An external agent who manages properties or brings tenants, and earns commission."""
