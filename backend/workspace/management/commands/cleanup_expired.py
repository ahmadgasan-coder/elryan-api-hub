from datetime import timedelta

from django.contrib.sessions.models import Session
from django.core.management.base import BaseCommand
from django.utils import timezone

from workspace.models import Confirmation, Invite, RateBucket


class Command(BaseCommand):
    help = "Remove expired sessions, setup links, request confirmations, and old rate counters."

    def handle(self, *args, **options):
        now = timezone.now()
        Session.objects.filter(expire_date__lte=now).delete()
        Invite.objects.filter(expires_at__lte=now).delete()
        Confirmation.objects.filter(expires_at__lte=now).delete()
        RateBucket.objects.filter(window__lt=int((now - timedelta(days=2)).timestamp())).delete()
        self.stdout.write(self.style.SUCCESS("Expired workspace records removed."))
