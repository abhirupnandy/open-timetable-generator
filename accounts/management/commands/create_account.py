from __future__ import annotations

from datetime import UTC, datetime
from getpass import getpass

from django.core.management.base import BaseCommand, CommandError

from app.core.security import hash_password
from accounts.models import User
from records.models import School


class Command(BaseCommand):
    help = "Create a global or school-scoped administrator account."

    def add_arguments(self, parser):
        parser.add_argument("--username")
        parser.add_argument("--full-name", default="")
        parser.add_argument("--school-id", type=int, help="Omit for a global administrator")
        parser.add_argument(
            "--role", choices=("ADMIN", "COORDINATOR"), default="ADMIN"
        )

    def handle(self, *args, **options):
        username = (options.get("username") or input("Username: ")).strip()
        if not username:
            raise CommandError("Username is required")
        if User.objects.filter(username__iexact=username).exists():
            raise CommandError(f"Username '{username}' already exists")

        school_id = options.get("school_id")
        if school_id is not None and not School.objects.filter(id=school_id).exists():
            raise CommandError(f"School {school_id} does not exist")

        full_name = options.get("full_name") or input("Full name: ").strip()
        password = getpass("Password (minimum 8 characters): ")
        confirm = getpass("Confirm password: ")
        if len(password) < 8:
            raise CommandError("Password must contain at least 8 characters")
        if password != confirm:
            raise CommandError("Passwords do not match")

        now = datetime.now(UTC)
        User.objects.create(
            username=username,
            full_name=full_name,
            password_hash=hash_password(password),
            role=options["role"],
            school_id=school_id,
            is_active=True,
            created_at=now,
            updated_at=now,
        )
        scope = "global" if school_id is None else f"school {school_id}"
        self.stdout.write(self.style.SUCCESS(f"Created {options['role']} account '{username}' ({scope})."))
