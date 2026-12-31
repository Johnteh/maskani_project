import logging

from django.db import transaction
from rest_framework import mixins, permissions, status
from rest_framework.exceptions import APIException
from rest_framework.response import Response

from common.viewsets import BaseModelViewSet, BaseViewSet

from .models import Membership, Organisation, Role
from .permissions import HasPermissions, get_membership
from .roles import OWNER
from .serializers import CreateOrganisationSerializer, MyMembershipSerializer

logger = logging.getLogger(__name__)


class OrgModelViewSet(BaseModelViewSet):
    """
    A ModelViewSet for data owned by the organisation named in the X-Organisation header.
    Subclasses set `permission_resource` (e.g. 'property'); a custom @action sets `permission_code`.
    See get_permission_code.
    """

    permission_classes = (HasPermissions,)
    permission_resource = None
    permission_code = None

    @property
    def membership(self):
        return get_membership(self.request)

    def get_queryset(self):
        queryset = super().get_queryset()
        if self.membership is None:
            return queryset.none()
        return queryset.filter(organisation=self.membership.organisation)

    def perform_create(self, serializer):
        serializer.save(organisation=self.membership.organisation)


class RolesNotReady(APIException):
    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    default_detail = 'The platform is not set up yet. Try again later.'
    default_code = 'roles_not_ready'


class OrganisationViewSet(mixins.CreateModelMixin, BaseViewSet):
    """
    Anyone signed in can start an organisation. They become its owner: one transaction creates the
    organisation, their membership in it and the owner role on that membership. The answer is that
    membership, in the same shape as /auth/me/memberships/, so the app can start working in it at once.

    This is not an OrgModelViewSet: the creator has no membership yet, so there is no organisation in
    an X-Organisation header to act in. Actions that work inside an organisation (view, rename) will
    need HasPermissions and the header, so they will pick their permission class per action.
    """

    permission_classes = (permissions.IsAuthenticated,)
    serializer_class = CreateOrganisationSerializer

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        # the owner role comes from `manage.py sync_permissions`; an empty one made here would grant nothing
        owner = Role.objects.filter(name=OWNER).first()
        if owner is None:
            logger.error('The %r role does not exist. Run `manage.py sync_permissions`.', OWNER)
            raise RolesNotReady()

        with transaction.atomic():
            organisation = Organisation.objects.create(name=serializer.validated_data['name'])
            membership = Membership.objects.create(user=request.user, organisation=organisation)
            membership.roles.add(owner)

        return Response(MyMembershipSerializer(membership).data, status=status.HTTP_201_CREATED)
