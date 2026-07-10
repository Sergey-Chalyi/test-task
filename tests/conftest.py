from __future__ import annotations

import datetime as dt
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APIClient

from apps.catalog.models import PriceRecord, Product, ProductOffer, Store, WatchlistItem
from apps.catalog.services.pricing import compute_daily_stat
from apps.currencies.models import Currency, CurrencyRate


@pytest.fixture
def user(db):
    return get_user_model().objects.create_user(email="user@example.com", password="pw")


@pytest.fixture
def api_client(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


@pytest.fixture
def today():
    return timezone.localdate()


@pytest.fixture
def currencies(db):
    return {
        "USD": Currency.objects.create(code="USD", name="US Dollar"),
        "UAH": Currency.objects.create(code="UAH", name="Hryvnia"),
        "EUR": Currency.objects.create(code="EUR", name="Euro"),
    }


@pytest.fixture
def rates(currencies, today):
    """USD = 40 UAH, EUR = 44 UAH on `today`."""
    CurrencyRate.objects.create(currency_id="USD", date=today, rate_to_uah=Decimal("40"))
    CurrencyRate.objects.create(currency_id="EUR", date=today, rate_to_uah=Decimal("44"))
    return {"USD": Decimal("40"), "EUR": Decimal("44"), "UAH": Decimal("1")}


@pytest.fixture
def store(db):
    return Store.objects.create(code="dummyjson", name="DummyJSON", adapter_key="dummyjson")


@pytest.fixture
def store2(db):
    return Store.objects.create(code="fakestore", name="FakeStore", adapter_key="fakestore")


@pytest.fixture
def tracked_product(user, store, store2, today):
    """A watched product priced in two stores today (min 10, max 20 USD)."""
    product = Product.objects.create(name="Widget", description="A test widget")
    offer1 = ProductOffer.objects.create(product=product, store=store, external_id="1")
    offer2 = ProductOffer.objects.create(product=product, store=store2, external_id="2")
    PriceRecord.objects.create(offer=offer1, date=today, price=Decimal("10.00"))
    PriceRecord.objects.create(offer=offer2, date=today, price=Decimal("20.00"))
    # Baseline history a few days back averaging 30 -> today (avg 15) is falling.
    for offset in range(1, 6):
        day = today - dt.timedelta(days=offset)
        PriceRecord.objects.create(offer=offer1, date=day, price=Decimal("30.00"))
        PriceRecord.objects.create(offer=offer2, date=day, price=Decimal("30.00"))
    WatchlistItem.objects.create(user=user, product=product)
    compute_daily_stat(product.id, today)
    return product
