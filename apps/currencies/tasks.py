"""Celery tasks that keep exchange-rate data fresh."""
from __future__ import annotations

import logging

from celery import shared_task

from .services import refresh_rates

logger = logging.getLogger("apps.currencies.tasks")


@shared_task(
    bind=True,
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_kwargs={"max_retries": 5},
)
def refresh_currency_rates(self, days_back: int = 1) -> int:
    """Fetch NBU rates for the last ``days_back`` days (idempotent upsert).

    Runs daily via Celery beat. ``days_back`` lets an operator backfill gaps,
    e.g. ``refresh_currency_rates.delay(days_back=30)``.
    """
    return refresh_rates(days_back=days_back)
