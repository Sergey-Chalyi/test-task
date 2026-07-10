"""Read-side queries for the product detail sub-resources.

These return raw USD amounts; currency conversion happens in the API layer so
the same query can be rendered in any display currency.
"""
from __future__ import annotations

import datetime as dt
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal

from django.db.models import F

from .models import PriceRecord


@dataclass
class PricePoint:
    date: dt.date
    price: Decimal  # USD


@dataclass
class StoreSeries:
    store_code: str
    store_name: str
    points: list[PricePoint] = field(default_factory=list)


@dataclass
class PriceHistory:
    stores: list[StoreSeries]
    average: list[PricePoint]


def today_prices(product_id: int, on_date: dt.date) -> list[dict]:
    """"Show all prices": each store's price for ``product_id`` on ``on_date`` (USD)."""
    return list(
        PriceRecord.objects.filter(
            offer__product_id=product_id,
            offer__is_active=True,
            date=on_date,
        )
        .order_by("offer__store__name")
        .values(
            "price",
            store_code=F("offer__store__code"),
            store_name=F("offer__store__name"),
            external_url=F("offer__external_url"),
        )
    )


def price_history(
    product_id: int, start: dt.date, end: dt.date
) -> PriceHistory:
    """"Show price history": per-store series plus the cross-store average (USD).

    History windows may differ per store, so each store series only contains
    the days that store actually has data for; the average for a given day is
    taken over the stores that priced the product that day.
    """
    rows = (
        PriceRecord.objects.filter(
            offer__product_id=product_id,
            offer__is_active=True,
            date__gte=start,
            date__lte=end,
        )
        .order_by("offer__store__name", "date")
        .values(
            "date",
            "price",
            store_code=F("offer__store__code"),
            store_name=F("offer__store__name"),
        )
    )

    series: dict[str, StoreSeries] = {}
    per_day_prices: dict[dt.date, list[Decimal]] = defaultdict(list)
    for row in rows:
        code = row["store_code"]
        store = series.get(code)
        if store is None:
            store = series[code] = StoreSeries(
                store_code=code, store_name=row["store_name"]
            )
        store.points.append(PricePoint(date=row["date"], price=row["price"]))
        per_day_prices[row["date"]].append(row["price"])

    average = [
        PricePoint(date=day, price=sum(prices) / len(prices))
        for day, prices in sorted(per_day_prices.items())
    ]
    return PriceHistory(stores=list(series.values()), average=average)
