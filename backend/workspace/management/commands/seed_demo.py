from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from workspace.definitions import definition
from workspace.models import Collection, Item


class Command(BaseCommand):
    help = "Add an example catalog collection to the local demo."

    @transaction.atomic
    def handle(self, *args, **options):
        if not settings.DEMO_ENABLED:
            raise CommandError("The demo requires development mode and the demo Compose file.")
        collection, created = Collection.objects.get_or_create(
            name="Demo storefront", defaults={"description": "Sample requests against the local mock catalog."},
        )
        if created:
            folder = Item.objects.create(collection=collection, kind="folder", name="Catalog")
            Item.objects.create(
                collection=collection, parent=folder, kind="request", name="List products",
                definition=definition({"path": "/api/products"}),
            )
            Item.objects.create(
                collection=collection, parent=folder, kind="request", name="Create product", position=1,
                definition=definition({
                    "method": "POST", "path": "/api/products",
                    "body": {"mode": "json", "raw": '{\n  "name": "Travel speaker"\n}'},
                }),
            )
        self.stdout.write(self.style.SUCCESS("Demo collection ready. Add a personal environment with baseUrl=http://mock-api:8050."))
