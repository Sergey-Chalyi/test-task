"""Price ingestion and daily-aggregate computation.

Responsibilities:

* pull current prices from a store and store one :class:`PriceRecord` per
  offer per day (USD);
* roll raw prices up into :class:`ProductDailyStat` rows (today's min/max/avg
  and the rising/falling/unchanged trend vs. the trailing-window average).
"""
from __future__ import annotations

import datetime as dt
import logging
from decimal import Decimal

from django.conf import settings
from django.db.models import Avg, Count, DecimalField, Max, Min
from django.utils import timezone

from ..models import PriceRecord, ProductDailyStat, Store, Trend
from .adapters import get_adapter

logger = logging.getLogger("apps.catalog.pricing")

_AVG_OUTPUT = DecimalField(max_digits=12, decimal_places=4)


# --------------------------------------------------------------------------- #
# Ingestion
# --------------------------------------------------------------------------- #
def ingest_store_prices(store: Store, on_date: dt.date | None = None) -> int:
    """Fetch the store's catalogue and record today's price for known offers.

    Only offers that already exist (i.e. products the service tracks in this
    store) get a price row — creating products/offers is a separate concern.
    """
    on_date = on_date or timezone.localdate()
    adapter = get_adapter(store.adapter_key, store.base_url or None)
    price_by_external = {p.external_id: p.price for p in adapter.fetch_products()}

    offers = store.offers.filter(is_active=True).values_list("id", "external_id")
    records = [
        PriceRecord(offer_id=offer_id, date=on_date, price=price_by_external[external_id])
        for offer_id, external_id in offers
        if external_id in price_by_external
    ]
    if not records:
        return 0

    PriceRecord.objects.bulk_create(
        records,
        update_conflicts=True,
        unique_fields=["offer", "date"],
        update_fields=["price"],
        batch_size=1000,
    )
    logger.info("Store %s: stored %s prices for %s", store.code, len(records), on_date)
    return len(records)


# --------------------------------------------------------------------------- #
# Trend classification
# --------------------------------------------------------------------------- #
def classify_trend(
    today_avg: Decimal | None,
    baseline_avg: Decimal | None,
    flat_threshold: float,
) -> str:
    """Compare today's average price to the trailing-window average.

    Values within ``±flat_threshold`` of the baseline count as "unchanged".
    """
    if today_avg is None or baseline_avg is None or baseline_avg == 0:
        return Trend.UNKNOWN
    band = Decimal(str(flat_threshold))
    upper = baseline_avg * (Decimal(1) + band)
    lower = baseline_avg * (Decimal(1) - band)
    if today_avg > upper:
        return Trend.UP
    if today_avg < lower:
        return Trend.DOWN
    return Trend.SAME


# --------------------------------------------------------------------------- #
# Daily aggregates
# --------------------------------------------------------------------------- #
def rebuild_daily_stats(on_date: dt.date | None = None) -> int:
    """(Re)compute :class:`ProductDailyStat` for every product priced on ``on_date``.

    Implemented as set-based ``GROUP BY`` queries (two aggregates + one bulk
    upsert) so cost scales with the number of products priced that day rather
    than issuing a query per product. For very large catalogues this task can
    be sharded by product-id range and fanned out across workers.
    """
    on_date = on_date or timezone.localdate()
    window_start = on_date - dt.timedelta(days=settings.TREND_WINDOW_DAYS)
    threshold = settings.TREND_FLAT_THRESHOLD
    now = timezone.now()

    today_rows = (
        PriceRecord.objects.filter(date=on_date)
        .values("offer__product_id")
        .annotate(
            pmin=Min("price"),
            pmax=Max("price"),
            pavg=Avg("price", output_field=_AVG_OUTPUT),
            n=Count("id"),
        )
    )
    baseline = {
        row["offer__product_id"]: row["avg"]
        for row in PriceRecord.objects.filter(
            date__gte=window_start, date__lt=on_date
        )
        .values("offer__product_id")
        .annotate(avg=Avg("price", output_field=_AVG_OUTPUT))
    }

    stats = []
    for row in today_rows:
        product_id = row["offer__product_id"]
        baseline_avg = baseline.get(product_id)
        stats.append(
            ProductDailyStat(
                product_id=product_id,
                date=on_date,
                price_min=row["pmin"],
                price_max=row["pmax"],
                price_avg=row["pavg"],
                store_count=row["n"],
                avg_prev_window=baseline_avg,
                trend=classify_trend(row["pavg"], baseline_avg, threshold),
                computed_at=now,
            )
        )
    if not stats:
        return 0

    ProductDailyStat.objects.bulk_create(
        stats,
        update_conflicts=True,
        unique_fields=["product", "date"],
        update_fields=[
            "price_min",
            "price_max",
            "price_avg",
            "store_count",
            "avg_prev_window",
            "trend",
            "computed_at",
        ],
        batch_size=1000,
    )
    logger.info("Rebuilt %s daily stats for %s", len(stats), on_date)
    return len(stats)


def compute_daily_stat(product_id: int, on_date: dt.date | None = None) -> ProductDailyStat | None:
    """Compute the daily stat for a single product (used after targeted updates/tests)."""
    on_date = on_date or timezone.localdate()
    window_start = on_date - dt.timedelta(days=settings.TREND_WINDOW_DAYS)

    today = PriceRecord.objects.filter(
        offer__product_id=product_id, date=on_date
    ).aggregate(
        pmin=Min("price"),
        pmax=Max("price"),
        pavg=Avg("price", output_field=_AVG_OUTPUT),
        n=Count("id"),
    )
    if not today["n"]:
        return None

    baseline_avg = PriceRecord.objects.filter(
        offer__product_id=product_id, date__gte=window_start, date__lt=on_date
    ).aggregate(avg=Avg("price", output_field=_AVG_OUTPUT))["avg"]

    stat, _ = ProductDailyStat.objects.update_or_create(
        product_id=product_id,
        date=on_date,
        defaults={
            "price_min": today["pmin"],
            "price_max": today["pmax"],
            "price_avg": today["pavg"],
            "store_count": today["n"],
            "avg_prev_window": baseline_avg,
            "trend": classify_trend(today["pavg"], baseline_avg, settings.TREND_FLAT_THRESHOLD),
            "computed_at": timezone.now(),
        },
    )
    return stat
