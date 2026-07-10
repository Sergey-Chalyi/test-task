"""Populate the database with a realistic, self-contained demo dataset.

It creates the two stores, imports products/offers from the real store APIs
(falling back to synthetic data when offline), then synthesizes a daily price
history and exchange-rate history so that every endpoint — list, detail, prices,
history and alerts — returns meaningful data immediately.

Usage::

    python manage.py seed_demo                 # online, fetch real products
    python manage.py seed_demo --offline       # no network, synthetic products
    python manage.py seed_demo --products 20 --days 90
"""
from __future__ import annotations

import datetime as dt
import random
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from apps.alerts.models import PriceAlert
from apps.catalog.models import (
    PriceRecord,
    Product,
    ProductOffer,
    Store,
    WatchlistItem,
)
from apps.catalog.services.adapters import get_adapter
from apps.catalog.services.pricing import rebuild_daily_stats
from apps.currencies.models import Currency, CurrencyRate

User = get_user_model()

DEMO_EMAIL = "demo@example.com"
DEMO_PASSWORD = "demo12345"

STORES = [
    {"code": "dummyjson", "name": "DummyJSON Store", "adapter_key": "dummyjson"},
    {"code": "fakestore", "name": "Fake Store", "adapter_key": "fakestore"},
]

# Base UAH values used to synthesize the rate history (approx. mid-2026 levels).
RATE_BASE = {"USD": Decimal("41.5"), "EUR": Decimal("45.0")}
TRENDS = ("rising", "falling", "flat")


class Command(BaseCommand):
    help = "Seed the database with demo stores, products, price and rate history."

    def add_arguments(self, parser):
        parser.add_argument("--products", type=int, default=15)
        parser.add_argument("--days", type=int, default=60)
        parser.add_argument(
            "--offline",
            action="store_true",
            help="Do not call external APIs; synthesize product data instead.",
        )
        parser.add_argument("--seed", type=int, default=42)

    @transaction.atomic
    def handle(self, *args, **options):
        rng = random.Random(options["seed"])
        days = options["days"]
        n_products = options["products"]
        today = timezone.localdate()

        self._seed_currencies()
        self._seed_rates(today, days, rng)
        stores = self._seed_stores()
        catalog = self._load_catalog(stores, options["offline"])
        products = self._build_products(catalog, n_products, rng)
        self._seed_price_history(products, today, days, rng)

        # Rebuild aggregates for the whole window so any date is browsable.
        for offset in range(days):
            rebuild_daily_stats(today - dt.timedelta(days=offset))

        self._seed_user_and_alerts(products, rng)

        self.stdout.write(
            self.style.SUCCESS(
                f"Seeded {len(products)} products across {len(stores)} stores "
                f"with {days} days of history. Demo login: {DEMO_EMAIL} / {DEMO_PASSWORD}"
            )
        )

    # -- currencies ---------------------------------------------------------- #
    def _seed_currencies(self):
        for code, name in [("USD", "US Dollar"), ("UAH", "Ukrainian Hryvnia"), ("EUR", "Euro")]:
            Currency.objects.update_or_create(
                code=code, defaults={"name": name, "decimals": 2, "is_active": True}
            )

    def _seed_rates(self, today: dt.date, days: int, rng: random.Random):
        for offset in range(days + 1):
            day = today - dt.timedelta(days=offset)
            for code, base in RATE_BASE.items():
                wiggle = Decimal(str(round(rng.uniform(-0.5, 0.5), 4)))
                CurrencyRate.objects.update_or_create(
                    currency_id=code,
                    date=day,
                    defaults={"rate_to_uah": base + wiggle},
                )

    # -- stores / catalog ---------------------------------------------------- #
    def _seed_stores(self) -> list[Store]:
        stores = []
        for spec in STORES:
            store, _ = Store.objects.update_or_create(
                code=spec["code"],
                defaults={
                    "name": spec["name"],
                    "adapter_key": spec["adapter_key"],
                    "is_active": True,
                },
            )
            stores.append(store)
        return stores

    def _load_catalog(self, stores: list[Store], offline: bool) -> dict[str, list]:
        """Return ``{store_code: [NormalizedProduct, ...]}``."""
        catalog: dict[str, list] = {}
        for store in stores:
            if offline:
                catalog[store.code] = self._synthetic_products(store.code)
                continue
            try:
                catalog[store.code] = get_adapter(
                    store.adapter_key, store.base_url or None
                ).fetch_products()
                self.stdout.write(f"Fetched {len(catalog[store.code])} from {store.code}")
            except Exception as exc:  # network/API issue -> fall back
                self.stdout.write(
                    self.style.WARNING(f"{store.code} fetch failed ({exc}); using synthetic data")
                )
                catalog[store.code] = self._synthetic_products(store.code)
        return catalog

    def _synthetic_products(self, store_code: str) -> list:
        from apps.catalog.services.adapters import NormalizedProduct

        return [
            NormalizedProduct(
                external_id=f"{store_code}-{i}",
                title=f"Demo Product {i} ({store_code})",
                description=f"A synthetic demo product #{i} from {store_code}.",
                price=Decimal(str(round(random.Random(i).uniform(5, 500), 2))),
            )
            for i in range(1, 31)
        ]

    def _build_products(self, catalog: dict[str, list], n_products: int, rng: random.Random):
        """Create products, arbitrarily combining offers from both stores."""
        pools = {code: list(items) for code, items in catalog.items() if items}
        for items in pools.values():
            rng.shuffle(items)

        store_by_code = {s.code: s for s in Store.objects.all()}
        cursors = {code: 0 for code in pools}
        products = []

        for _ in range(n_products):
            # Take one item from each store that still has stock, combining ids
            # from different APIs (allowed by the task).
            offers_spec = []
            for code, items in pools.items():
                if cursors[code] < len(items):
                    offers_spec.append((code, items[cursors[code]]))
                    cursors[code] += 1
            if not offers_spec:
                break

            # Name/description taken from the first available source item.
            source = offers_spec[0][1]
            product = Product.objects.create(
                name=source.title[:255],
                description=source.description,
            )
            for code, item in offers_spec:
                ProductOffer.objects.create(
                    product=product,
                    store=store_by_code[code],
                    external_id=item.external_id,
                    external_url=item.url,
                )
            # Attach a base price per offer for the history synthesizer.
            product._offer_bases = {  # type: ignore[attr-defined]
                item.external_id: item.price for _, item in offers_spec
            }
            products.append(product)
        return products

    # -- price history ------------------------------------------------------- #
    def _seed_price_history(self, products, today: dt.date, days: int, rng: random.Random):
        records = []
        for product in products:
            trend = rng.choice(TRENDS)
            slope = {"rising": 0.25, "falling": -0.25, "flat": 0.0}[trend]
            magnitude = slope
            for offer in product.offers.all():
                base = float(product._offer_bases.get(offer.external_id, Decimal("50")))
                store_bias = rng.uniform(-0.08, 0.08)  # per-store price spread
                for offset in range(days):
                    day = today - dt.timedelta(days=days - 1 - offset)
                    frac = offset / max(days - 1, 1)  # 0 -> oldest, 1 -> today
                    drift = magnitude * (frac - 0.5) * 2
                    noise = rng.uniform(-0.03, 0.03)
                    price = base * (1 + store_bias + drift + noise)
                    records.append(
                        PriceRecord(
                            offer=offer,
                            date=day,
                            price=Decimal(str(round(max(price, 0.5), 2))),
                        )
                    )
        PriceRecord.objects.bulk_create(records, batch_size=2000, ignore_conflicts=True)
        self.stdout.write(f"Created {len(records)} price records")

    # -- user / alerts ------------------------------------------------------- #
    def _seed_user_and_alerts(self, products, rng: random.Random):
        user, created = User.objects.get_or_create(email=DEMO_EMAIL)
        if created:
            user.set_password(DEMO_PASSWORD)
            user.save()

        for product in products:
            WatchlistItem.objects.get_or_create(user=user, product=product)

        if products:
            usd = Currency.objects.get(code="USD")
            target = products[0]
            # Threshold set high so the alert fires on the demo data.
            PriceAlert.objects.get_or_create(
                user=user,
                product=target,
                defaults={"threshold_price": Decimal("100000.00"), "currency": usd},
            )
