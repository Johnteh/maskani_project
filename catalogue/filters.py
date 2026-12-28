from common.filters import FilterSet

from .models import ChargeType


class ChargeTypeFilter(FilterSet):
    class Meta:
        model = ChargeType
        fields = ['is_active']
