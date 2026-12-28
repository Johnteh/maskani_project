from identity.viewsets import OrgModelViewSet

from .filters import PropertyChargeFilter, UnitFilter
from .models import Property, PropertyCharge, Unit
from .serializers import PropertyChargeSerializer, PropertySerializer, UnitSerializer


class PropertyViewSet(OrgModelViewSet):
    queryset = Property.objects.all()
    serializer_class = PropertySerializer
    permission_resource = 'property'


class UnitViewSet(OrgModelViewSet):
    queryset = Unit.objects.select_related('property')
    serializer_class = UnitSerializer
    permission_resource = 'unit'
    filterset_class = UnitFilter
    ordering_fields = ['unit_number', 'rent', 'created_at']
    search_fields = ['unit_number', 'unit_name', 'property__name']


class PropertyChargeViewSet(OrgModelViewSet):
    queryset = PropertyCharge.objects.select_related('property', 'charge_type')
    serializer_class = PropertyChargeSerializer
    permission_resource = 'property_charge'
    filterset_class = PropertyChargeFilter
    ordering_fields = ['amount', 'created_at']
    search_fields = ['name', 'charge_type__name', 'property__name']
