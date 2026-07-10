"""Fetch current prices from every active store synchronously (no broker).

    python manage.py refresh_prices
"""
from django.core.management.base import BaseCommand

from apps.catalog.models import Store
from apps.catalog.services.pricing import ingest_store_prices


class Command(BaseCommand):
    help = "Fetch today's prices from all active stores."

    def handle(self, *args, **options):
        total = 0
        for store in Store.objects.filter(is_active=True):
            try:
                count = ingest_store_prices(store)
                total += count
                self.stdout.write(f"{store.code}: {count} prices")
            except Exception as exc:  # noqa: BLE001 - surface but keep going
                self.stderr.write(self.style.WARNING(f"{store.code} failed: {exc}"))
        self.stdout.write(self.style.SUCCESS(f"Stored {total} prices total."))
