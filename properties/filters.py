import django_filters

from common.filters import CharInFilter, FilterSet, NumberInFilter

from .models import PropertyCharge, Unit


class UnitFilter(FilterSet):
    property = NumberInFilter()
    rent_min = django_filters.NumberFilter(field_name='rent', lookup_expr='gte')
    rent_max = django_filters.NumberFilter(field_name='rent', lookup_expr='lte')

    class Meta:
        model = Unit
        fields = ['is_active']


class PropertyChargeFilter(FilterSet):
    property = NumberInFilter()
    charge_type = NumberInFilter()
    frequency = CharInFilter()

    class Meta:
        model = PropertyCharge
        fields = ['is_active']
