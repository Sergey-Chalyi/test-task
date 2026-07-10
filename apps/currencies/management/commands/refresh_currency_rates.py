"""Fetch NBU exchange rates synchronously (no broker required).

    python manage.py refresh_currency_rates            # today
    python manage.py refresh_currency_rates --days 30  # backfill last 30 days
"""
from django.core.management.base import BaseCommand

from apps.currencies.services import refresh_rates


class Command(BaseCommand):
    help = "Fetch and store NBU exchange rates for the last N days."

    def add_arguments(self, parser):
        parser.add_argument("--days", type=int, default=1)

    def handle(self, *args, **options):
        count = refresh_rates(days_back=options["days"])
        self.stdout.write(self.style.SUCCESS(f"Stored {count} rate rows."))
