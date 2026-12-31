from identity.registry import Perm

PROPERTY_READ = Perm('property.read', 'View properties')
PROPERTY_CREATE = Perm('property.create', 'Add properties')
PROPERTY_UPDATE = Perm('property.update', 'Edit properties')
PROPERTY_DELETE = Perm('property.delete', 'Delete properties')

UNIT_READ = Perm('unit.read', 'View units')
UNIT_CREATE = Perm('unit.create', 'Add units')
UNIT_UPDATE = Perm('unit.update', 'Edit units')
UNIT_DELETE = Perm('unit.delete', 'Delete units')

PROPERTY_CHARGE_READ = Perm('property_charge.read', 'View property charges')
PROPERTY_CHARGE_CREATE = Perm('property_charge.create', 'Add property charges')
PROPERTY_CHARGE_UPDATE = Perm('property_charge.update', 'Edit property charges')
PROPERTY_CHARGE_DELETE = Perm('property_charge.delete', 'Delete property charges')

PERMISSIONS = [
    PROPERTY_READ, PROPERTY_CREATE, PROPERTY_UPDATE, PROPERTY_DELETE,
    UNIT_READ, UNIT_CREATE, UNIT_UPDATE, UNIT_DELETE,
    PROPERTY_CHARGE_READ, PROPERTY_CHARGE_CREATE, PROPERTY_CHARGE_UPDATE, PROPERTY_CHARGE_DELETE,
]
