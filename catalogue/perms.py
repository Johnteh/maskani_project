from identity.registry import Perm

# charge types are shared by every organisation and managed by platform staff, so the API only reads them
CHARGE_TYPE_READ = Perm('charge_type.read', 'View charge types')

PERMISSIONS = [CHARGE_TYPE_READ]
