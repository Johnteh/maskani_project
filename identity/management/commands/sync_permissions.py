from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from identity.models import Permission, Role
from identity.permissions import discover_permission_codes
from identity.registry import load_registry
from identity.roles import ALL, ROLES


class Command(BaseCommand):
    help = (
        'Write the permissions registered in each app\'s perms.py to the database, check that every '
        'permission the views need is registered, then make each role in identity/roles.py hold '
        'exactly the permissions it lists. Safe to run again. Never deletes anything.'
    )

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true', help='Show what would change and change nothing.')

    def handle(self, *args, dry_run=False, **options):
        registry = load_registry()
        in_use = discover_permission_codes()
        self.check_views_are_registered(registry, in_use)
        wanted = self.resolve_roles(registry)  # raises before any write if a role names an unknown code

        with transaction.atomic():
            created, renamed = self.write_permissions(registry)
            changes = [self.sync_role(name, codes) for name, codes in wanted.items()]
            if dry_run:
                transaction.set_rollback(True)

        self.report(registry, in_use, created, renamed, changes, dry_run)

    def check_views_are_registered(self, registry, in_use):
        missing = [f'{code} (checked by {", ".join(views)})' for code, views in in_use.items() if code not in registry]
        if missing:
            raise CommandError(
                'These permissions are checked by views but not listed in any perms.py. '
                'Add each one to its app\'s perms.py:\n  ' + '\n  '.join(missing)
            )

    def resolve_roles(self, registry):
        wanted = {}
        for name, perms in ROLES.items():
            if perms == ALL:
                wanted[name] = set(registry)
                continue
            codes = {getattr(perm, 'code', perm) for perm in perms}  # a Perm constant or a plain code
            unknown = codes - set(registry)
            if unknown:
                raise CommandError(f'Role {name!r} lists permissions that are not registered: {", ".join(sorted(unknown))}')
            wanted[name] = codes
        return wanted

    def write_permissions(self, registry):
        existing = {permission.code: permission for permission in Permission.objects.filter(code__in=registry)}
        missing = [code for code in registry if code not in existing]
        Permission.objects.bulk_create([Permission(code=code, name=registry[code].name) for code in missing])
        renamed = [permission for code, permission in existing.items() if permission.name != registry[code].name]
        for permission in renamed:
            permission.name = registry[permission.code].name
        Permission.objects.bulk_update(renamed, ['name'])
        return missing, sorted(permission.code for permission in renamed)

    def sync_role(self, name, codes):
        role, role_created = Role.objects.get_or_create(name=name)
        current = set(role.permissions.values_list('code', flat=True))
        to_add, to_remove = codes - current, current - codes
        if to_add:
            role.permissions.add(*Permission.objects.filter(code__in=to_add))
        if to_remove:
            role.permissions.remove(*Permission.objects.filter(code__in=to_remove))
        return name, role_created, sorted(to_add), sorted(to_remove)

    def report(self, registry, in_use, created, renamed, changes, dry_run):
        write = self.stdout.write
        prefix = '[dry run] ' if dry_run else ''
        write(f'{prefix}{len(registry)} permissions registered, {len(created)} new.')
        for code in created:
            write(self.style.SUCCESS(f'  + permission {code}'))
        for code in renamed:
            write(f'  ~ permission {code} renamed to {registry[code].name!r}')

        for name, role_created, added, removed in changes:
            if role_created:
                write(self.style.SUCCESS(f'  + role {name}'))
            if added or removed:
                write(f'  role {name}: {len(added)} added, {len(removed)} removed')
            for code in added:
                write(self.style.SUCCESS(f'      + {code}'))
            for code in removed:
                write(self.style.WARNING(f'      - {code}'))

        # these are only reported: something may still depend on them, so a person decides
        for code in sorted(set(registry) - set(in_use)):
            write(self.style.WARNING(f'  registered but no view checks it: {code}'))
        for code in Permission.objects.exclude(code__in=registry).values_list('code', flat=True):
            write(self.style.WARNING(f'  unused permission (not in any perms.py): {code}'))
        for name in Role.objects.exclude(name__in=ROLES).values_list('name', flat=True):
            write(self.style.WARNING(f'  role not defined in identity/roles.py: {name}'))

        if not created and not renamed and not any(c[1] or c[2] or c[3] for c in changes):
            write('Already in sync.')
