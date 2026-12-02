from getpass import getpass

from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError

from workspace.accounts import clean_username
from workspace.api import audit
from workspace.definitions import InputError
from workspace.models import User


class Command(BaseCommand):
    help = "Create the first or an emergency Admin account from a trusted server console."

    def add_arguments(self, parser):
        parser.add_argument("username")

    def handle(self, *args, **options):
        try:
            username = clean_username(options["username"])
            if User.objects.filter(username=username).exists():
                raise InputError("That username already exists.")
            user = User(username=username, role=User.Role.ADMIN)
            password = getpass("Admin password: ")
            if password != getpass("Repeat password: "):
                raise InputError("Passwords did not match.")
            validate_password(password, user)
        except (InputError, ValidationError) as exc:
            raise CommandError(str(exc)) from exc
        user.set_password(password)
        user.save()
        audit(user, "admin.console_created", user_id=user.pk)
        self.stdout.write(self.style.SUCCESS(f"Admin {username} created."))
