"""
The roles the platform ships with, and the permissions each one holds. `manage.py sync_permissions`
makes the database match this file, so changing a role is a code change that is reviewed and
deployed like any other. Roles are shared by every organisation; a user gets one through their
membership in an organisation.

List a role's permissions with the constants from each app's perms.py, so a typo fails at import:

    from properties.perms import PROPERTY_READ, UNIT_READ
    'agent_admin': [PROPERTY_READ, UNIT_READ],

To add a role, or to give one a new permission, edit ROLES and run the command. Everyone who holds
the role has the change on their next request.
"""

ALL = 'all'  # every registered permission, including ones added later

OWNER = 'owner'  # given to whoever creates an organisation

ROLES = {
    OWNER: ALL,
}
