from io import StringIO
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.exceptions import ImproperlyConfigured
from django.core.management import CommandError, call_command
from django.test import SimpleTestCase, TestCase, override_settings
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.routers import SimpleRouter

from properties.models import Property
from properties.serializers import PropertySerializer

from .models import Membership, Organisation, Permission, Role
from .permissions import discover_permission_codes
from .registry import Perm, load_registry
from .viewsets import OrgModelViewSet

User = get_user_model()
ROLES_PATH = 'identity.management.commands.sync_permissions.ROLES'
REGISTRY_PATH = 'identity.management.commands.sync_permissions.load_registry'

# every code the API checks today: charge types are read-only, so they have no write codes
EXPECTED_CODES = {
    'charge_type.read',
    *(f'{resource}.{verb}' for resource in ('property', 'unit', 'property_charge') for verb in ('read', 'create', 'update', 'delete')),
}


class RetirableViewSet(OrgModelViewSet):
    """A viewset with a custom action, routed by this module's own URL configuration."""

    queryset = Property.objects.all()
    serializer_class = PropertySerializer
    permission_resource = 'property'

    @action(detail=True, methods=['post'], permission_code='property.retire')
    def retire(self, request, pk=None):
        return Response({})


router = SimpleRouter()
router.register('retirable', RetirableViewSet, basename='retirable')
urlpatterns = router.urls  # ROOT_URLCONF for the custom-action test below


class DiscoveryTests(SimpleTestCase):
    def test_finds_every_code_the_api_checks_and_nothing_else(self):
        self.assertEqual(set(discover_permission_codes()), EXPECTED_CODES)

    def test_a_read_only_viewset_only_needs_read(self):
        codes = discover_permission_codes()
        self.assertIn('charge_type.read', codes)
        self.assertNotIn('charge_type.create', codes)
        self.assertNotIn('charge_type.delete', codes)

    @override_settings(ROOT_URLCONF='identity.test_sync_permissions')
    def test_a_custom_action_contributes_its_own_code(self):
        codes = discover_permission_codes()
        self.assertIn('property.retire', codes)
        self.assertEqual(set(codes), {'property.read', 'property.create', 'property.update', 'property.delete', 'property.retire'})

    def test_each_code_names_the_viewsets_that_check_it(self):
        codes = discover_permission_codes()
        self.assertEqual(codes['unit.read'], ['UnitViewSet'])
        self.assertEqual(codes['charge_type.read'], ['ChargeTypeViewSet'])

    @override_settings(ROOT_URLCONF='identity.test_sync_permissions')
    def test_a_custom_action_names_its_viewset(self):
        self.assertEqual(discover_permission_codes()['property.retire'], ['RetirableViewSet'])


class RegistryTests(SimpleTestCase):
    def test_every_permission_the_views_check_is_registered(self):
        registry = load_registry()
        self.assertEqual(set(registry), EXPECTED_CODES)
        self.assertTrue(all(perm.name for perm in registry.values()))
        self.assertEqual(registry['unit.read'], Perm('unit.read', 'View units'))

    def test_a_code_registered_twice_is_refused(self):
        module = mock.Mock(PERMISSIONS=[Perm('unit.read', 'View units')])
        other = mock.Mock(PERMISSIONS=[Perm('unit.read', 'See units')])
        with self.assertRaisesMessage(ImproperlyConfigured, 'unit.read'):
            load_registry([module, other])

    def test_a_module_without_permissions_adds_nothing(self):
        self.assertEqual(load_registry([mock.Mock(spec=[])]), {})


class SyncPermissionsTests(TestCase):
    def sync(self, *args):
        out = StringIO()
        call_command('sync_permissions', *args, stdout=out)
        return out.getvalue()

    def codes(self, role_name):
        return set(Role.objects.get(name=role_name).permissions.values_list('code', flat=True))

    def test_creates_every_permission_and_gives_the_owner_all_of_them(self):
        self.sync()
        self.assertEqual(set(Permission.objects.values_list('code', flat=True)), EXPECTED_CODES)
        self.assertEqual(self.codes('owner'), EXPECTED_CODES)
        self.assertEqual(Permission.objects.get(code='unit.read').name, 'View units')

    def test_running_it_again_changes_nothing(self):
        self.sync()
        before = (Permission.objects.count(), Role.objects.count(), Role.permissions.through.objects.count())
        output = self.sync()
        after = (Permission.objects.count(), Role.objects.count(), Role.permissions.through.objects.count())
        self.assertEqual(before, after)
        self.assertIn('Already in sync', output)

    def test_a_new_permission_reaches_the_owner_automatically(self):
        self.sync()
        Permission.objects.get(code='unit.delete').delete()  # as if the viewset were new
        self.sync()
        self.assertIn('unit.delete', self.codes('owner'))

    def test_a_role_ends_up_with_exactly_the_permissions_listed(self):
        with mock.patch(ROLES_PATH, {'agent_admin': ['property.read', 'unit.read']}):
            self.sync()
            self.assertEqual(self.codes('agent_admin'), {'property.read', 'unit.read'})
            Role.objects.get(name='agent_admin').permissions.add(Permission.objects.get(code='unit.delete'))  # drift
            self.sync()
            self.assertEqual(self.codes('agent_admin'), {'property.read', 'unit.read'})

    def test_existing_members_get_a_permission_added_to_their_role(self):
        user = User.objects.create_user('0712345678', password='pass12345')
        membership = Membership.objects.create(user=user, organisation=Organisation.objects.create(name='Kilimani Ltd'))
        with mock.patch(ROLES_PATH, {'agent_admin': ['property.read']}):
            self.sync()
            membership.roles.add(Role.objects.get(name='agent_admin'))
            self.assertFalse(Membership.objects.get(pk=membership.pk).has_permission('unit.update'))
        with mock.patch(ROLES_PATH, {'agent_admin': ['property.read', 'unit.update']}):
            self.sync()
        refreshed = Membership.objects.get(pk=membership.pk)  # what a later request sees
        self.assertTrue(refreshed.has_permission('unit.update'))
        self.assertTrue(refreshed.has_permission('property.read'))

    def test_a_role_naming_an_unknown_code_fails_before_anything_is_written(self):
        with mock.patch(ROLES_PATH, {'agent_admin': ['property.read', 'property.reed']}):
            with self.assertRaisesMessage(CommandError, 'property.reed'):
                self.sync()
        self.assertEqual(Permission.objects.count(), 0)
        self.assertEqual(Role.objects.count(), 0)

    def test_dry_run_reports_but_writes_nothing(self):
        output = self.sync('--dry-run')
        self.assertIn('[dry run]', output)
        self.assertIn('+ permission unit.read', output)
        self.assertEqual(Permission.objects.count(), 0)
        self.assertEqual(Role.objects.count(), 0)

    def test_unused_permissions_and_undefined_roles_are_reported_never_deleted(self):
        self.sync()
        Permission.objects.create(code='legacy.thing', name='Legacy')
        Role.objects.create(name='old_role')
        output = self.sync()
        self.assertIn('unused permission (not in any perms.py): legacy.thing', output)
        self.assertIn('role not defined in identity/roles.py: old_role', output)
        self.assertTrue(Permission.objects.filter(code='legacy.thing').exists())
        self.assertTrue(Role.objects.filter(name='old_role').exists())

    def test_an_unused_permission_is_taken_off_the_owner_but_kept(self):
        self.sync()
        legacy = Permission.objects.create(code='legacy.thing', name='Legacy')
        Role.objects.get(name='owner').permissions.add(legacy)
        self.sync()
        self.assertNotIn('legacy.thing', self.codes('owner'))
        self.assertTrue(Permission.objects.filter(code='legacy.thing').exists())

    def test_a_permission_a_view_checks_but_no_perms_file_lists_stops_the_command(self):
        registry = {code: perm for code, perm in load_registry().items() if code != 'unit.read'}
        with mock.patch(REGISTRY_PATH, return_value=registry):
            with self.assertRaises(CommandError) as raised:
                self.sync()
        self.assertIn('unit.read (checked by UnitViewSet)', str(raised.exception))
        self.assertEqual(Permission.objects.count(), 0)

    def test_a_registered_permission_no_view_checks_is_created_and_reported(self):
        registry = {**load_registry(), 'widget.read': Perm('widget.read', 'View widgets')}
        with mock.patch(REGISTRY_PATH, return_value=registry):
            output = self.sync()
        self.assertIn('registered but no view checks it: widget.read', output)
        self.assertEqual(Permission.objects.get(code='widget.read').name, 'View widgets')
        self.assertIn('widget.read', self.codes('owner'))  # ALL means everything registered

    def test_a_changed_name_in_the_registry_updates_the_row(self):
        self.sync()
        Permission.objects.filter(code='unit.read').update(name='old name')
        output = self.sync()
        self.assertEqual(Permission.objects.get(code='unit.read').name, 'View units')
        self.assertIn("~ permission unit.read renamed to 'View units'", output)

    def test_roles_can_list_perm_constants(self):
        from properties.perms import PROPERTY_READ, UNIT_READ

        with mock.patch(ROLES_PATH, {'agent_admin': [PROPERTY_READ, UNIT_READ]}):
            self.sync()
        self.assertEqual(self.codes('agent_admin'), {'property.read', 'unit.read'})
