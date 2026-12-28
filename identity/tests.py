from types import SimpleNamespace

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.test import SimpleTestCase, TestCase
from rest_framework import serializers
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.routers import SimpleRouter
from rest_framework.test import APIClient, APIRequestFactory, force_authenticate

from common.phone import normalize_phone

from .models import Membership, Organisation, Permission, Profile, Role
from .permissions import get_permission_code
from .serializers import OrgModelSerializer, OrgScopedRelatedField
from .viewsets import OrgModelViewSet

User = get_user_model()


class NormalizePhoneTests(SimpleTestCase):
    def test_formats(self):
        for raw, expected in [
            ('0712345678', '+254712345678'),
            ('+254712345678', '+254712345678'),
            ('254712345678', '+254712345678'),
            ('0712 345-678', '+254712345678'),
            ('00254712345678', '+254712345678'),
            ('+447911123456', '+447911123456'),
            ('', None),
            (None, None),
            ('  ', None),
        ]:
            self.assertEqual(normalize_phone(raw), expected, raw)


class UserModelTests(TestCase):
    def test_create_user_normalises_phone(self):
        user = User.objects.create_user('0712345678', password='pass12345')
        self.assertEqual(user.phone, '+254712345678')
        self.assertEqual(str(user), '+254712345678')
        self.assertIsNone(user.email)
        self.assertFalse(user.phone_verified)

    def test_phone_is_required(self):
        for missing in (None, '', '  '):
            with self.assertRaises(ValueError):
                User.objects.create_user(missing, password='pass12345')

    def test_email_is_optional_and_many_users_can_have_none(self):
        User.objects.create_user('0712345678', password='pass12345')
        User.objects.create_user('0722345678', password='pass12345', email='')
        User.objects.create_user('0732345678', password='pass12345', email='a@example.com')

    def test_duplicate_phone_rejected(self):
        User.objects.create_user('0712345678', password='pass12345')
        with self.assertRaises(IntegrityError), transaction.atomic():
            User.objects.create_user('+254712345678', password='pass12345')

    def test_duplicate_email_rejected(self):
        User.objects.create_user('0712345678', password='pass12345', email='a@example.com')
        with self.assertRaises(IntegrityError), transaction.atomic():
            User.objects.create_user('0722345678', password='pass12345', email='a@example.com')

    def test_full_clean_keeps_missing_email_null(self):
        user = User.objects.create_user('0712345678', password='pass12345')
        user.full_clean()
        user.save()
        user.refresh_from_db()
        self.assertIsNone(user.email)

    def test_superuser(self):
        admin = User.objects.create_superuser('0712345678', password='pass12345')
        self.assertTrue(admin.is_staff and admin.is_superuser)


class ProfileTests(TestCase):
    def test_profile_created_with_every_user(self):
        user = User.objects.create_user('0712345678', password='pass12345')
        admin = User.objects.create_superuser('0722345678', password='pass12345')
        self.assertEqual(Profile.objects.count(), 2)
        self.assertEqual(user.profile.user, user)
        self.assertEqual(admin.profile.user, admin)
        self.assertTrue(user.profile.sms_opt_in)
        self.assertEqual(user.profile.id_number, '')

    def test_profile_not_duplicated_on_user_save(self):
        user = User.objects.create_user('0712345678', password='pass12345')
        user.first_name = 'Amina'
        user.save()
        self.assertEqual(Profile.objects.filter(user=user).count(), 1)

    def test_profile_deleted_with_user(self):
        user = User.objects.create_user('0712345678', password='pass12345')
        user.delete()
        self.assertEqual(Profile.objects.count(), 0)


class AuthApiTests(TestCase):
    def setUp(self):
        self.client = APIClient()

    def register(self, **extra):
        data = {'phone': '0712345678', 'password': 'pass12345', **extra}
        return self.client.post('/api/v1/auth/register/', data, format='json')

    def login(self, phone, password='pass12345'):
        return self.client.post('/api/v1/auth/token/', {'phone': phone, 'password': password}, format='json')

    def test_register_with_phone_only(self):
        response = self.register()
        self.assertEqual(response.status_code, 200)
        user = response.json()['user']
        self.assertEqual(user['phone'], '+254712345678')
        self.assertIsNone(user['email'])
        self.assertFalse(user['phone_verified'])
        self.assertTrue(Profile.objects.filter(user__phone='+254712345678').exists())

    def test_register_with_optional_email(self):
        response = self.register(email='a@example.com', first_name='Amina')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['user']['email'], 'a@example.com')

    def test_register_needs_a_valid_phone(self):
        no_phone = self.client.post('/api/v1/auth/register/', {'password': 'pass12345'}, format='json')
        self.assertEqual(no_phone.status_code, 400)
        self.assertIn('phone', no_phone.json())
        self.assertEqual(self.register(phone='12').status_code, 400)
        self.assertEqual(self.register(phone='abc').status_code, 400)

    def test_register_rejects_duplicates(self):
        self.assertEqual(self.register(email='a@example.com').status_code, 200)
        same_phone = self.register(phone='+254712345678')
        self.assertEqual(same_phone.status_code, 400)
        self.assertIn('phone', same_phone.json())
        same_email = self.register(phone='0722345678', email='a@example.com')
        self.assertEqual(same_email.status_code, 400)
        self.assertIn('email', same_email.json())

    def test_register_rejects_short_password(self):
        self.assertEqual(self.register(password='short').status_code, 400)

    def test_login_with_any_phone_format(self):
        self.register()
        for form in ('0712345678', '+254712345678', '254712345678', '0712 345 678'):
            response = self.login(form)
            self.assertEqual(response.status_code, 200, form)
            self.assertIn('access', response.json())

    def test_login_wrong_password(self):
        self.register()
        self.assertEqual(self.login('0712345678', 'wrong-password').status_code, 401)

    def test_login_unknown_phone(self):
        self.assertEqual(self.login('0799999999').status_code, 401)

    def test_login_needs_a_phone(self):
        self.assertEqual(self.login('   ').status_code, 400)
        response = self.client.post('/api/v1/auth/token/', {'password': 'pass12345'}, format='json')
        self.assertEqual(response.status_code, 400)

    def test_email_is_not_a_login(self):
        self.register(email='a@example.com')
        self.assertEqual(self.login('a@example.com').status_code, 401)

    def test_inactive_user_cannot_log_in(self):
        self.register()
        User.objects.filter(phone='+254712345678').update(is_active=False)
        self.assertEqual(self.login('0712345678').status_code, 401)

    def test_me_and_refresh(self):
        self.register()
        tokens = self.login('0712345678').json()
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {tokens["access"]}')
        me = self.client.get('/api/v1/auth/me/')
        self.assertEqual(me.status_code, 200)
        self.assertEqual(me.json()['phone'], '+254712345678')
        self.client.credentials()
        refreshed = self.client.post('/api/v1/auth/token/refresh/', {'refresh': tokens['refresh']}, format='json')
        self.assertEqual(refreshed.status_code, 200)


class AdminTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser('0712345678', password='pass12345')

    def test_superuser_has_permissions(self):
        self.assertTrue(self.admin.has_perm('identity.view_user'))
        self.assertTrue(self.admin.has_module_perms('identity'))
        self.assertFalse(User.objects.create_user('0722345678', password='pass12345').has_perm('identity.view_user'))

    def test_names(self):
        self.admin.first_name, self.admin.last_name = 'Amina', 'Odhiambo'
        self.assertEqual(self.admin.get_full_name(), 'Amina Odhiambo')
        self.assertEqual(self.admin.get_short_name(), 'Amina')


class ModelStrTests(SimpleTestCase):
    def test_a_model_with_a_name_shows_it(self):
        self.assertEqual(str(Organisation(name='Kilimani Ltd')), 'Kilimani Ltd')
        self.assertEqual(str(Role(name='Caretaker')), 'Caretaker')

    def test_a_blank_name_falls_back_to_the_model_and_pk(self):
        self.assertEqual(str(Organisation(name='', pk=7)), 'Organisation 7')

    def test_a_model_with_its_own_str_keeps_it(self):
        self.assertEqual(str(User(phone='+254712345678')), '+254712345678')
        self.assertEqual(str(Permission(code='property.read')), 'property.read')


class MembershipPermissionTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('0712345678', password='pass12345')
        self.org = Organisation.objects.create(name='Kilimani Court')
        self.read = Permission.objects.create(code='property.read', name='Read properties')
        self.edit = Permission.objects.create(code='property.edit', name='Edit properties')
        self.delete = Permission.objects.create(code='property.delete', name='Delete properties')
        self.membership = Membership.objects.create(user=self.user, organisation=self.org)

    def role(self, name, *permissions):
        role = Role.objects.create(name=name)
        role.permissions.set(permissions)
        self.membership.roles.add(role)
        return role

    def fresh(self):
        return Membership.objects.get(pk=self.membership.pk)

    def test_no_roles_grants_nothing(self):
        self.assertEqual(self.membership.permission_codes, frozenset())
        self.assertFalse(self.membership.has_permission('property.read'))

    def test_role_grants_its_permissions_only(self):
        self.role('caretaker', self.read)
        membership = self.fresh()
        self.assertTrue(membership.has_permission('property.read'))
        self.assertFalse(membership.has_permission('property.edit'))

    def test_several_roles_are_combined(self):
        self.role('viewer', self.read)
        self.role('editor', self.read, self.edit)
        self.assertEqual(self.fresh().permission_codes, {'property.read', 'property.edit'})

    def test_unknown_code_is_denied(self):
        self.role('caretaker', self.read)
        self.assertFalse(self.fresh().has_permission('nonsense'))

    def test_inactive_membership_grants_nothing(self):
        self.role('caretaker', self.read)
        Membership.objects.filter(pk=self.membership.pk).update(is_active=False)
        self.assertFalse(self.fresh().has_permission('property.read'))

    def test_permissions_do_not_leak_between_memberships(self):
        self.role('caretaker', self.read)
        other_org = Organisation.objects.create(name='Karen House')
        other = Membership.objects.create(user=self.user, organisation=other_org)
        self.assertFalse(other.has_permission('property.read'))

    def test_one_query_per_membership(self):
        self.role('editor', self.read, self.edit)
        membership = self.fresh()
        with self.assertNumQueries(1):
            membership.has_permission('property.read')
            membership.has_permission('property.edit')
            membership.has_permission('property.delete')


class MembershipSerializer(serializers.ModelSerializer):
    class Meta:
        model = Membership
        fields = ('ref_id', 'user', 'is_active')


class MembershipViewSet(OrgModelViewSet):
    """Memberships are organisation-scoped, so they stand in for a real model such as Property."""

    queryset = Membership.objects.all()
    serializer_class = MembershipSerializer
    permission_resource = 'member'

    @action(detail=True, methods=['post'], permission_code='member.deactivate')
    def deactivate(self, request, pk=None):
        membership = self.get_object()
        membership.is_active = False
        membership.save()
        return Response(status=204)

    @action(detail=True, methods=['post'])
    def forgotten(self, request, pk=None):
        """A custom action that names no permission_code."""
        return Response(status=204)


class NoResourceViewSet(MembershipViewSet):
    permission_resource = None


LIST = MembershipViewSet.as_view({'get': 'list', 'post': 'create'})
DETAIL = MembershipViewSet.as_view({'get': 'retrieve', 'patch': 'partial_update'})
NO_RESOURCE_LIST = NoResourceViewSet.as_view({'get': 'list'})

# The router is what applies an @action's keyword arguments (permission_code) to its view.
_router = SimpleRouter()
_router.register('memberships', MembershipViewSet, basename='membership')
_routes = {route.name: route.callback for route in _router.urls}
DEACTIVATE = _routes['membership-deactivate']
FORGOTTEN = _routes['membership-forgotten']


class PermissionCodeTests(SimpleTestCase):
    def view(self, **attrs):
        return SimpleNamespace(permission_resource='property', permission_code=None, **attrs)

    def test_standard_actions_derive_their_code_from_the_resource(self):
        view = self.view()
        for action_name, code in [
            ('list', 'property.read'),
            ('retrieve', 'property.read'),
            ('create', 'property.create'),
            ('update', 'property.update'),
            ('partial_update', 'property.update'),
            ('destroy', 'property.delete'),
        ]:
            self.assertEqual(get_permission_code(view, action_name), code, action_name)

    def test_a_custom_action_has_no_derived_code(self):
        self.assertIsNone(get_permission_code(self.view(), 'retire'))

    def test_a_custom_action_uses_the_code_it_names(self):
        view = self.view()
        view.permission_code = 'property.retire'
        self.assertEqual(get_permission_code(view, 'retire'), 'property.retire')

    def test_no_resource_means_no_code(self):
        view = self.view()
        view.permission_resource = None
        self.assertIsNone(get_permission_code(view, 'list'))


class AllFieldsMembershipSerializer(OrgModelSerializer):
    class Meta:
        model = Membership
        fields = '__all__'


class OrgModelSerializerTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(phone='0712345678', password='pass12345')
        self.organisation = Organisation.objects.create(name='Kilimani Court')
        self.membership = Membership.objects.create(user=self.user, organisation=self.organisation)

    def test_organisation_is_hidden_even_with_all_fields(self):
        fields = AllFieldsMembershipSerializer().fields
        self.assertNotIn('organisation', fields)
        self.assertIn('id', fields)
        self.assertIn('created_at', fields)

    def test_organisation_is_not_in_the_response(self):
        data = AllFieldsMembershipSerializer(self.membership).data
        self.assertNotIn('organisation', data)

    def test_organisation_sent_by_client_is_ignored(self):
        other = Organisation.objects.create(name='Other Court')
        other_user = User.objects.create_user(phone='0722222222', password='pass12345')
        serializer = AllFieldsMembershipSerializer(data={'user': other_user.pk, 'organisation': other.pk})
        self.assertTrue(serializer.is_valid(), serializer.errors)
        self.assertNotIn('organisation', serializer.validated_data)

    def test_created_at_and_updated_at_cannot_be_written(self):
        serializer = AllFieldsMembershipSerializer()
        self.assertTrue(serializer.fields['created_at'].read_only)
        self.assertTrue(serializer.fields['updated_at'].read_only)


class OrgScopedRelatedFieldTests(TestCase):
    """Ids from another organisation are rejected, for a single relation and for a list of them."""

    def setUp(self):
        from partners.models import Landlord

        self.kilimani = Organisation.objects.create(name='Kilimani Ltd')
        self.karen = Organisation.objects.create(name='Karen Ltd')
        self.user = User.objects.create_user('0712345678', password='pass12345')
        Membership.objects.create(user=self.user, organisation=self.kilimani)
        make = lambda org, n: Landlord.objects.create(organisation=org, name=n, phone=f'+2547000000{n[-1]}')
        self.mine, self.also_mine = make(self.kilimani, 'Mine 1'), make(self.kilimani, 'Mine 2')
        self.theirs = make(self.karen, 'Theirs 3')

        class Body(serializers.Serializer):
            landlord = OrgScopedRelatedField(queryset=Landlord.objects.all())
            landlords = OrgScopedRelatedField(queryset=Landlord.objects.all(), many=True)

        self.Body = Body

    def context(self, with_header=True):
        raw = APIRequestFactory().get('/', HTTP_X_ORGANISATION=str(self.kilimani.ref_id) if with_header else '')
        from rest_framework.request import Request

        request = Request(raw)
        request.user = self.user
        return {'request': request}

    def errors(self, data, **kwargs):
        serializer = self.Body(data=data, context=self.context(**kwargs))
        return None if serializer.is_valid() else serializer.errors

    def test_own_organisations_ids_are_accepted(self):
        data = {'landlord': self.mine.pk, 'landlords': [self.mine.pk, self.also_mine.pk]}
        self.assertIsNone(self.errors(data))

    def test_another_organisations_id_is_rejected_on_a_single_relation(self):
        errors = self.errors({'landlord': self.theirs.pk, 'landlords': [self.mine.pk]})
        self.assertEqual(set(errors), {'landlord'})

    def test_one_foreign_id_in_a_list_rejects_the_list(self):
        errors = self.errors({'landlord': self.mine.pk, 'landlords': [self.mine.pk, self.theirs.pk]})
        self.assertEqual(set(errors), {'landlords'})

    def test_with_no_request_nothing_is_allowed(self):
        serializer = self.Body(data={'landlord': self.mine.pk, 'landlords': []})
        self.assertFalse(serializer.is_valid())
        self.assertIn('landlord', serializer.errors)


class OrgViewSetTests(TestCase):
    def setUp(self):
        self.factory = APIRequestFactory()
        self.read = Permission.objects.create(code='member.read', name='Read members')
        self.create_code = Permission.objects.create(code='member.create', name='Create members')
        self.update_code = Permission.objects.create(code='member.update', name='Update members')
        self.deactivate_code = Permission.objects.create(code='member.deactivate', name='Deactivate members')
        self.kilimani = Organisation.objects.create(name='Kilimani Court')
        self.karen = Organisation.objects.create(name='Karen House')
        self.user = User.objects.create_user('0712345678', password='pass12345')
        self.other = User.objects.create_user('0722345678', password='pass12345')

    def join(self, user, organisation, *permissions, **extra):
        membership = Membership.objects.create(user=user, organisation=organisation, **extra)
        role = Role.objects.create(name=f'{user.phone}@{organisation.name}')
        role.permissions.set(permissions)
        membership.roles.add(role)
        return membership

    def call(self, view, method, user, org=None, header=None, data=None, **kwargs):
        headers = {}
        if org is not None:
            headers['HTTP_X_ORGANISATION'] = str(org.ref_id)
        if header is not None:
            headers['HTTP_X_ORGANISATION'] = header
        request = getattr(self.factory, method)('/', data, format='json', **headers)
        if user is not None:
            force_authenticate(request, user=user)
        return view(request, **kwargs)

    def test_member_with_permission_sees_only_their_organisation(self):
        mine = self.join(self.user, self.kilimani, self.read)
        self.join(self.other, self.karen)
        response = self.call(LIST, 'get', self.user, self.kilimani)
        self.assertEqual(response.status_code, 200)
        self.assertEqual([row['ref_id'] for row in response.data['results']], [str(mine.ref_id)])

    def test_unauthenticated_is_401(self):
        self.assertEqual(self.call(LIST, 'get', None, self.kilimani).status_code, 401)

    def test_missing_or_malformed_header_is_400(self):
        self.join(self.user, self.kilimani, self.read)
        self.assertEqual(self.call(LIST, 'get', self.user).status_code, 400)
        self.assertEqual(self.call(LIST, 'get', self.user, header='not-a-uuid').status_code, 400)

    def test_not_a_member_is_403(self):
        self.join(self.user, self.kilimani, self.read)
        self.assertEqual(self.call(LIST, 'get', self.user, self.karen).status_code, 403)

    def test_unknown_organisation_is_403_like_not_a_member(self):
        self.join(self.user, self.kilimani, self.read)
        unknown = '00000000-0000-4000-8000-000000000000'
        self.assertEqual(self.call(LIST, 'get', self.user, header=unknown).status_code, 403)

    def test_inactive_membership_is_403(self):
        self.join(self.user, self.kilimani, self.read, is_active=False)
        self.assertEqual(self.call(LIST, 'get', self.user, self.kilimani).status_code, 403)

    def test_member_without_the_permission_is_403(self):
        self.join(self.user, self.kilimani, self.create_code)
        self.assertEqual(self.call(LIST, 'get', self.user, self.kilimani).status_code, 403)

    def test_permissions_come_from_the_header_organisation(self):
        self.join(self.user, self.kilimani, self.read)
        self.join(self.user, self.karen)
        self.assertEqual(self.call(LIST, 'get', self.user, self.kilimani).status_code, 200)
        self.assertEqual(self.call(LIST, 'get', self.user, self.karen).status_code, 403)

    def test_standard_action_needs_the_code_derived_from_the_resource(self):
        mine = self.join(self.user, self.kilimani, self.read)
        response = self.call(DETAIL, 'patch', self.user, self.kilimani, data={'is_active': False}, pk=mine.pk)
        self.assertEqual(response.status_code, 403)
        self.join(self.other, self.kilimani, self.read, self.update_code)
        theirs = Membership.objects.get(user=self.other)
        response = self.call(DETAIL, 'patch', self.other, self.kilimani, data={'is_active': False}, pk=theirs.pk)
        self.assertEqual(response.status_code, 200)

    def test_view_without_a_resource_is_denied(self):
        self.join(self.user, self.kilimani, self.read, self.create_code, self.update_code)
        self.assertEqual(self.call(NO_RESOURCE_LIST, 'get', self.user, self.kilimani).status_code, 403)

    def test_request_matching_no_action_is_denied(self):
        self.join(self.user, self.kilimani, self.read)
        self.assertEqual(self.call(LIST, 'options', self.user, self.kilimani).status_code, 403)

    def test_custom_action_needs_the_code_it_names(self):
        self.join(self.user, self.kilimani, self.deactivate_code)
        target = self.join(self.other, self.kilimani)
        response = self.call(DEACTIVATE, 'post', self.user, self.kilimani, pk=target.pk)
        self.assertEqual(response.status_code, 204)
        target.refresh_from_db()
        self.assertFalse(target.is_active)

    def test_standard_codes_do_not_open_a_custom_action(self):
        self.join(self.user, self.kilimani, self.read, self.create_code, self.update_code)
        target = self.join(self.other, self.kilimani)
        response = self.call(DEACTIVATE, 'post', self.user, self.kilimani, pk=target.pk)
        self.assertEqual(response.status_code, 403)
        target.refresh_from_db()
        self.assertTrue(target.is_active)

    def test_custom_action_without_a_named_code_is_denied(self):
        self.join(self.user, self.kilimani, self.read, self.create_code, self.update_code, self.deactivate_code)
        target = self.join(self.other, self.kilimani)
        self.assertEqual(self.call(FORGOTTEN, 'post', self.user, self.kilimani, pk=target.pk).status_code, 403)

    def test_custom_action_is_scoped_to_the_organisation(self):
        self.join(self.user, self.kilimani, self.deactivate_code)
        theirs = self.join(self.other, self.karen)
        response = self.call(DEACTIVATE, 'post', self.user, self.kilimani, pk=theirs.pk)
        self.assertEqual(response.status_code, 404)
        theirs.refresh_from_db()
        self.assertTrue(theirs.is_active)

    def test_other_organisations_object_is_404(self):
        self.join(self.user, self.kilimani, self.read)
        theirs = self.join(self.other, self.karen)
        self.assertEqual(self.call(DETAIL, 'get', self.user, self.kilimani, pk=theirs.pk).status_code, 404)

    def test_create_is_placed_in_the_header_organisation(self):
        self.join(self.user, self.kilimani, self.create_code)
        response = self.call(LIST, 'post', self.user, self.kilimani, data={'user': self.other.pk})
        self.assertEqual(response.status_code, 201)
        created = Membership.objects.get(user=self.other)
        self.assertEqual(created.organisation, self.kilimani)

    def test_create_needs_the_add_permission(self):
        self.join(self.user, self.kilimani, self.read)
        response = self.call(LIST, 'post', self.user, self.kilimani, data={'user': self.other.pk})
        self.assertEqual(response.status_code, 403)
        self.assertFalse(Membership.objects.filter(user=self.other).exists())


class MyMembershipsApiTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.user = User.objects.create_user('0712345678', password='pass12345')
        self.other = User.objects.create_user('0722345678', password='pass12345')
        self.kilimani = Organisation.objects.create(name='Kilimani Court')
        self.karen = Organisation.objects.create(name='Karen House')

    def get(self, user=None):
        if user is not None:
            self.client.force_authenticate(user)
        return self.client.get('/api/v1/auth/me/memberships/')

    def test_requires_login(self):
        self.assertEqual(self.get().status_code, 401)

    def test_lists_own_memberships_with_organisation_and_roles(self):
        membership = Membership.objects.create(user=self.user, organisation=self.kilimani)
        membership.roles.add(Role.objects.create(name='property-admin'), Role.objects.create(name='caretaker'))
        response = self.get(self.user)
        self.assertEqual(response.status_code, 200)
        [row] = response.json()
        self.assertEqual(row['ref_id'], str(membership.ref_id))
        self.assertEqual(row['organisation'], {'ref_id': str(self.kilimani.ref_id), 'name': 'Kilimani Court'})
        self.assertEqual(sorted(row['roles']), ['caretaker', 'property-admin'])

    def test_ordered_by_organisation_name(self):
        Membership.objects.create(user=self.user, organisation=self.kilimani)
        Membership.objects.create(user=self.user, organisation=self.karen)
        names = [row['organisation']['name'] for row in self.get(self.user).json()]
        self.assertEqual(names, ['Karen House', 'Kilimani Court'])

    def test_only_active_memberships(self):
        Membership.objects.create(user=self.user, organisation=self.kilimani)
        Membership.objects.create(user=self.user, organisation=self.karen, is_active=False)
        names = [row['organisation']['name'] for row in self.get(self.user).json()]
        self.assertEqual(names, ['Kilimani Court'])

    def test_never_shows_another_users_memberships(self):
        Membership.objects.create(user=self.other, organisation=self.karen)
        self.assertEqual(self.get(self.user).json(), [])

    def test_no_membership_gives_an_empty_list(self):
        self.assertEqual(self.get(self.user).json(), [])

    def test_needs_no_organisation_header(self):
        Membership.objects.create(user=self.user, organisation=self.kilimani)
        self.assertEqual(self.get(self.user).status_code, 200)
