"""
The permission registry. Each app lists the permissions it owns in its own `perms.py`:

    PROPERTY_READ = Perm('property.read', 'View properties')
    PERMISSIONS = [PROPERTY_READ, ...]

`manage.py sync_permissions` collects them here and writes them to the database. The views stay
the other half: they say which code each action needs, and the command checks that every such code
is registered.
"""

from importlib import import_module
from typing import NamedTuple

from django.apps import apps
from django.core.exceptions import ImproperlyConfigured


class Perm(NamedTuple):
    code: str  # '<resource>.<verb>', e.g. 'unit.read'
    name: str  # what a person reads, e.g. 'View units'


def _app_modules():
    """The perms module of every installed app that has one."""
    for config in apps.get_app_configs():
        module_name = f'{config.name}.perms'
        try:
            yield import_module(module_name)
        except ModuleNotFoundError as error:
            if error.name != module_name:  # the app has a perms.py that is itself broken
                raise


def load_registry(modules=None):
    """Every registered permission as {code: Perm}. A code listed twice is a mistake and is refused."""
    registry = {}
    for module in _app_modules() if modules is None else modules:
        for perm in getattr(module, 'PERMISSIONS', ()):
            if perm.code in registry:
                raise ImproperlyConfigured(f'Permission {perm.code!r} is registered more than once.')
            registry[perm.code] = perm
    return dict(sorted(registry.items()))
