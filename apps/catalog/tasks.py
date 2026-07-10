"""Celery tasks for price ingestion and aggregation."""
from __future__ import annotations

import logging

from celery import shared_task

from .models import Store
from .services.pricing import ingest_store_prices

logger = logging.getLogger("apps.catalog.tasks")


@shared_task(
    bind=True,
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_kwargs={"max_retries": 3},
)
def refresh_store_prices(self, store_id: int) -> int:
    """Fetch and store today's prices for a single store."""
    store = Store.objects.get(pk=store_id)
    return ingest_store_prices(store)


@shared_task
def refresh_all_store_prices() -> dict[str, int]:
    """Fan out a price refresh per active store.

    Each store is its own task so a slow/failing store cannot block the others
    and retries are isolated.
    """
    results: dict[str, int] = {}
    for store_id, code in Store.objects.filter(is_active=True).values_list(
        "id", "code"
    ):
        refresh_store_prices.delay(store_id)
        results[code] = store_id
    logger.info("Dispatched price refresh for %s stores", len(results))
    return results


@shared_task
def rebuild_daily_stats(on_date=None) -> int:
    """Recompute per-product daily aggregates (thin Celery wrapper)."""
    from .services.pricing import rebuild_daily_stats as _rebuild

    return _rebuild(on_date)
