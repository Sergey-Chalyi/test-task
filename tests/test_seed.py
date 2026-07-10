from __future__ import annotations

import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command
from rest_framework.test import APIClient

from apps.catalog.models import PriceRecord, Product, ProductDailyStat
from apps.currencies.models import CurrencyRate

pytestmark = pytest.mark.django_db


def test_seed_demo_offline_builds_browsable_dataset():
    call_command("seed_demo", offline=True, products=5, days=10, seed=1)

    assert Product.objects.count() == 5
    assert PriceRecord.objects.exists()
    assert ProductDailyStat.objects.exists()
    assert CurrencyRate.objects.filter(currency_id="USD").exists()

    demo = get_user_model().objects.get(email="demo@example.com")
    client = APIClient()
    client.force_authenticate(demo)

    resp = client.get("/api/products/", {"currency": "UAH", "ordering": "-price"})
    assert resp.status_code == 200
    assert resp.data["count"] == 5

    # Detail + sub-resources work for a seeded product.
    product_id = resp.data["results"][0]["id"]
    assert client.get(f"/api/products/{product_id}/", {"currency": "EUR"}).status_code == 200
    assert client.get(f"/api/products/{product_id}/prices/").status_code == 200
    assert client.get(f"/api/products/{product_id}/history/").status_code == 200
