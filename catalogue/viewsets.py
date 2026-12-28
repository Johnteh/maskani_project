from common.viewsets import BaseReadOnlyModelViewSet
from identity.permissions import HasPermissions

from .filters import ChargeTypeFilter
from .models import ChargeType
from .serializers import ChargeTypeSerializer


class ChargeTypeViewSet(BaseReadOnlyModelViewSet):
    """
    Charge types are shared by every organisation and managed by platform staff (admin), so the API
    is read-only. A member still needs `charge_type.read` in their organisation.
    """

    queryset = ChargeType.objects.all()
    serializer_class = ChargeTypeSerializer
    permission_classes = (HasPermissions,)
    permission_resource = 'charge_type'
    filterset_class = ChargeTypeFilter
    ordering_fields = ['code', 'name']
    search_fields = ['code', 'name']
