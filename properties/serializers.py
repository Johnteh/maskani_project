from rest_framework import serializers

from identity.serializers import OrgModelSerializer

from .models import Property, PropertyCharge, Unit


class PropertySerializer(OrgModelSerializer):
    class Meta:
        model = Property
        fields = '__all__'


class UnitSerializer(OrgModelSerializer):
    class Meta:
        model = Unit
        fields = '__all__'


class PropertyChargeSerializer(OrgModelSerializer):
    class Meta:
        model = PropertyCharge
        fields = '__all__'

    def validate_charge_type(self, charge_type):
        # a retired type cannot be put on a new charge, but an existing charge may keep its type
        unchanged = self.instance is not None and self.instance.charge_type_id == charge_type.pk
        if not charge_type.is_active and not unchanged:
            raise serializers.ValidationError('This charge type is no longer active.')
        return charge_type
