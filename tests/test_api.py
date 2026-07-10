from __future__ import annotations

import pytest
from rest_framework.test import APIClient

pytestmark = pytest.mark.django_db


def test_requires_authentication(tracked_product):
    resp = APIClient().get("/api/products/")
    assert resp.status_code == 403


def test_product_list_returns_watchlist_with_trend(api_client, rates, tracked_product):
    resp = api_client.get("/api/products/", {"currency": "USD"})
    assert resp.status_code == 200
    results = resp.data["results"]
    assert len(results) == 1
    item = results[0]
    assert item["name"] == "Widget"
    assert item["price_min"] == "10.00"
    assert item["price_max"] == "20.00"
    assert item["trend"] == "down"
    assert item["currency"] == "USD"


def test_product_list_converts_currency(api_client, rates, tracked_product):
    resp = api_client.get("/api/products/", {"currency": "UAH"})
    item = resp.data["results"][0]
    # USD 10/20 at 40 UAH/USD
    assert item["price_min"] == "400.00"
    assert item["price_max"] == "800.00"
    assert item["currency"] == "UAH"


def test_unknown_currency_rejected(api_client, tracked_product):
    resp = api_client.get("/api/products/", {"currency": "XXX"})
    assert resp.status_code == 400


def test_product_detail(api_client, rates, tracked_product):
    resp = api_client.get(f"/api/products/{tracked_product.id}/", {"currency": "USD"})
    assert resp.status_code == 200
    assert resp.data["description"] == "A test widget"
    assert resp.data["price_min"] == "10.00"
    assert resp.data["store_count"] == 2


def test_show_all_prices(api_client, rates, tracked_product):
    resp = api_client.get(f"/api/products/{tracked_product.id}/prices/", {"currency": "USD"})
    assert resp.status_code == 200
    prices = resp.data["prices"]
    assert {p["store_code"] for p in prices} == {"dummyjson", "fakestore"}
    by_store = {p["store_code"]: p["price"] for p in prices}
    assert by_store["dummyjson"] == "10.00"
    assert by_store["fakestore"] == "20.00"


def test_price_history_has_store_and_average_series(api_client, rates, tracked_product):
    resp = api_client.get(f"/api/products/{tracked_product.id}/history/", {"currency": "USD"})
    assert resp.status_code == 200
    assert len(resp.data["stores"]) == 2
    assert len(resp.data["average"]) >= 1
    # Average on `today` should be (10 + 20) / 2 = 15.
    last_avg = resp.data["average"][-1]
    assert last_avg["price"] == "15.00"


def test_watchlist_add_and_list(api_client, currencies, store):
    from apps.catalog.models import Product

    product = Product.objects.create(name="New")
    resp = api_client.post("/api/watchlist/", {"product": product.id})
    assert resp.status_code == 201
    resp = api_client.get("/api/watchlist/")
    assert resp.data["results"][0]["product_name"] == "New"
