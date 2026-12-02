import uuid

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django_otp.plugins.otp_totp.models import TOTPDevice

from workspace.api import audit
from workspace.models import User


class Command(BaseCommand):
    help = "Reset an Admin's authenticator and revoke their sessions from a trusted server console."

    def add_arguments(self, parser):
        parser.add_argument("username")

    @transaction.atomic
    def handle(self, *args, **options):
        username = options["username"]
        user = User.objects.select_for_update().filter(username=username, role=User.Role.ADMIN).first()
        if not user:
            raise CommandError("Admin account not found.")
        if input(f"Type {username} to reset their authenticator and revoke sessions: ") != username:
            raise CommandError("Reset canceled.")
        TOTPDevice.objects.filter(user=user).delete()
        user.session_version = uuid.uuid4()
        user.save(update_fields=["session_version"])
        audit(None, "mfa.console_reset", user_id=user.pk)
        self.stdout.write(self.style.SUCCESS("Reset complete. The Admin must sign in and enroll again."))
