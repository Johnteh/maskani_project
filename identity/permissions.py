import uuid

from django.urls import URLPattern, URLResolver, get_resolver
from rest_framework.exceptions import ParseError
from rest_framework.permissions import BasePermission

from .models import Membership

ORGANISATION_HEADER = 'X-Organisation'


def get_membership(request):
    """The requesting user's active membership in the organisation named by X-Organisation, or None."""
    if not hasattr(request, '_membership'):
        raw = request.headers.get(ORGANISATION_HEADER)
        if not raw:
            raise ParseError(f'The {ORGANISATION_HEADER} header is required.')
        try:
            ref_id = uuid.UUID(raw)
        except ValueError:
            raise ParseError(f'The {ORGANISATION_HEADER} header must be an organisation ref_id.')
        request._membership = (
            Membership.objects
            .filter(user=request.user, organisation__ref_id=ref_id, is_active=True)
            .select_related('organisation')
            .first()
        )
    return request._membership


# What each standard viewset action is called in a permission code, e.g. 'property.read'.
STANDARD_ACTIONS = {
    'list': 'read',
    'retrieve': 'read',
    'create': 'create',
    'update': 'update',
    'partial_update': 'update',
    'destroy': 'delete',
}


def get_permission_code(view, action):
    """
    The permission code `action` needs on `view`, or None if there is none (the request is then denied).
    A standard action gets '<permission_resource>.<read|create|update|delete>'.
    A custom @action has no derived code: it must name its own, @action(..., permission_code='property.retire').
    """
    code = getattr(view, 'permission_code', None)
    if code:
        return code
    resource = getattr(view, 'permission_resource', None)
    verb = STANDARD_ACTIONS.get(action)
    if not resource or verb is None:
        return None
    return f'{resource}.{verb}'


class HasPermissions(BasePermission):
    """
    Allows a request only if the user's membership in the X-Organisation organisation grants the
    permission code derived for this action (see get_permission_code).
    A view with no `permission_resource`, a custom action with no `permission_code`, or a request
    that matches no action, is denied.
    """

    def has_permission(self, request, view):
        if not request.user.is_authenticated:
            return False
        action = getattr(view, 'action', None)
        if action is None:
            return False
        code = get_permission_code(view, action)
        if code is None:
            return False
        membership = get_membership(request)
        return membership is not None and membership.has_permission(code)


def _view_callbacks(patterns):
    for pattern in patterns:
        if isinstance(pattern, URLResolver):
            yield from _view_callbacks(pattern.url_patterns)
        elif isinstance(pattern, URLPattern):
            yield pattern.callback


def discover_permission_codes(urlconf=None):
    """
    Every permission code the views check, as {code: [names of the viewsets that check it]}. It walks
    the URL configuration and, for each viewset that uses HasPermissions, asks get_permission_code what
    each routed action needs. So the codes always match what the views really check: a read-only
    viewset yields only '.read', and a custom @action yields its own permission_code.
    """
    codes = {}
    for callback in _view_callbacks(get_resolver(urlconf).url_patterns):
        view_class = getattr(callback, 'cls', None)
        actions = getattr(callback, 'actions', None)  # only viewsets route to named actions
        if view_class is None or not actions:
            continue
        if not any(issubclass(permission, HasPermissions) for permission in view_class.permission_classes):
            continue
        for action in actions.values():
            view = view_class(**getattr(callback, 'initkwargs', {}))
            view.action = action
            code = get_permission_code(view, action)
            if code:
                codes.setdefault(code, set()).add(view_class.__name__)
    return {code: sorted(views) for code, views in sorted(codes.items())}
