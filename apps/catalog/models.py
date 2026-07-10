"""Catalog domain models: stores, products, offers, price history and stats.

Scale considerations (from the task's "questions left for clarification"):

* There may be millions of products and years of daily price history, so
  :class:`PriceRecord` is the high-volume table. It is indexed for the two
  access patterns we need (per-offer time series, and per-day aggregation) and
  is a natural candidate for range partitioning by ``date`` in production.
* The product-list page must stay fast regardless of history size, so per-day
  aggregates are pre-computed into :class:`ProductDailyStat` (one row per
  product per day) instead of being aggregated from raw prices on each request.
"""
from __future__ import annotations

from django.conf import settings
from django.db import models
from django.utils import timezone


class Trend(models.TextChoices):
    UP = "up", "Rising"
    DOWN = "down", "Falling"
    SAME = "same", "Unchanged"
    UNKNOWN = "unknown", "Unknown"


class Store(models.Model):
    """An external shop we pull prices from.

    ``adapter_key`` selects the integration class (see ``services.adapters``),
    which keeps the set of stores open for extension without code changes to
    the fetch pipeline.
    """

    code = models.SlugField(max_length=64, unique=True)
    name = models.CharField(max_length=128)
    adapter_key = models.CharField(max_length=64)
    base_url = models.URLField(blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("name",)

    def __str__(self) -> str:
        return self.name


class Product(models.Model):
    """A logical product the service tracks across one or more stores."""

    name = models.CharField(max_length=255)
    description = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [models.Index(fields=["name"])]
        ordering = ("name",)

    def __str__(self) -> str:
        return self.name


class ProductOffer(models.Model):
    """A product's presence in a specific store (its listing there).

    A product may exist in some stores or all of them; each store lists it at
    most once. ``external_id`` is the product's id in that store's API.
    """

    product = models.ForeignKey(
        Product, on_delete=models.CASCADE, related_name="offers"
    )
    store = models.ForeignKey(Store, on_delete=models.CASCADE, related_name="offers")
    external_id = models.CharField(max_length=64)
    external_url = models.URLField(blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["store", "external_id"], name="uniq_offer_per_store_external"
            ),
            models.UniqueConstraint(
                fields=["product", "store"], name="uniq_offer_per_product_store"
            ),
        ]
        indexes = [models.Index(fields=["product", "store"])]

    def __str__(self) -> str:
        return f"{self.product.name} @ {self.store.code}"


class PriceRecord(models.Model):
    """One observed price for an offer on a given day, stored in USD (base).

    History periods may differ per store (each offer has its own rows), and
    prices are kept indefinitely. One row per offer per day; a same-day refetch
    updates the existing row.
    """

    offer = models.ForeignKey(
        ProductOffer, on_delete=models.CASCADE, related_name="prices"
    )
    date = models.DateField()
    price = models.DecimalField(max_digits=12, decimal_places=2)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["offer", "date"], name="uniq_price_per_offer_day"
            )
        ]
        indexes = [
            # Per-offer time series (product history graph).
            models.Index(fields=["offer", "-date"]),
            # Per-day scans (daily-stat rebuild, "all prices today").
            models.Index(fields=["date"]),
        ]
        ordering = ("-date",)

    def __str__(self) -> str:
        return f"{self.offer_id} {self.date}: ${self.price}"


class ProductDailyStat(models.Model):
    """Pre-computed per-day aggregate powering the product-list page.

    Prices are in USD. Because converting to any display currency multiplies
    every row on a given day by the same factor, ordering by these USD columns
    is identical to ordering by the converted amount — so the list page can
    sort/paginate in the database without per-row conversion.
    """

    product = models.ForeignKey(
        Product, on_delete=models.CASCADE, related_name="daily_stats"
    )
    date = models.DateField()
    price_min = models.DecimalField(max_digits=12, decimal_places=2)
    price_max = models.DecimalField(max_digits=12, decimal_places=2)
    price_avg = models.DecimalField(max_digits=12, decimal_places=4)
    store_count = models.PositiveIntegerField(default=0)
    # Average price over the previous TREND_WINDOW_DAYS days (null if no history).
    avg_prev_window = models.DecimalField(
        max_digits=12, decimal_places=4, null=True, blank=True
    )
    trend = models.CharField(
        max_length=8, choices=Trend.choices, default=Trend.UNKNOWN
    )
    # Set explicitly by the aggregation service (also on bulk upsert), so it is
    # a plain default rather than auto_now.
    computed_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["product", "date"], name="uniq_stat_per_product_day"
            )
        ]
        indexes = [
            # Sorting the "today" list by price or by trend.
            models.Index(fields=["date", "price_min"]),
            models.Index(fields=["date", "price_max"]),
            models.Index(fields=["date", "trend"]),
        ]

    def __str__(self) -> str:
        return f"{self.product_id} {self.date}: {self.price_min}-{self.price_max} ({self.trend})"


class WatchlistItem(models.Model):
    """A product a user has chosen to track (the user's product list)."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="watchlist"
    )
    product = models.ForeignKey(
        Product, on_delete=models.CASCADE, related_name="watchers"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["user", "product"], name="uniq_watchlist_user_product"
            )
        ]
        indexes = [models.Index(fields=["user", "product"])]

    def __str__(self) -> str:
        return f"{self.user_id} -> {self.product_id}"
