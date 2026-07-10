"""Recompute per-product daily aggregates synchronously (no broker).

    python manage.py rebuild_stats               # today
    python manage.py rebuild_stats --date 2026-07-01
"""
from django.core.management.base import BaseCommand, CommandError
from django.utils.dateparse import parse_date

from apps.catalog.services.pricing import rebuild_daily_stats


class Command(BaseCommand):
    help = "Rebuild ProductDailyStat rows for a given date (default: today)."

    def add_arguments(self, parser):
        parser.add_argument("--date", type=str, default=None)

    def handle(self, *args, **options):
        on_date = None
        if options["date"]:
            on_date = parse_date(options["date"])
            if on_date is None:
                raise CommandError("--date must be YYYY-MM-DD")
        count = rebuild_daily_stats(on_date)
        self.stdout.write(self.style.SUCCESS(f"Rebuilt {count} daily stats."))
