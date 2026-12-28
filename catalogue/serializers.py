from common.serializers import BaseModelSerializer

from .models import ChargeType


class ChargeTypeSerializer(BaseModelSerializer):
    class Meta:
        model = ChargeType
        fields = '__all__'
