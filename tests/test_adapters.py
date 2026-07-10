from __future__ import annotations

from decimal import Decimal

import responses

from apps.catalog.services.adapters import DummyJsonAdapter, FakeStoreAdapter


@responses.activate
def test_dummyjson_adapter_normalizes():
    responses.add(
        responses.GET,
        "https://dummyjson.com/products",
        json={
            "products": [
                {"id": 1, "title": "Phone", "description": "d", "price": 9.99, "thumbnail": "u"},
                {"id": 2, "title": "NoPrice", "description": "d", "price": None},
            ]
        },
    )
    products = DummyJsonAdapter().fetch_products()
    assert len(products) == 1  # item without a price is skipped
    assert products[0].external_id == "1"
    assert products[0].price == Decimal("9.99")
    assert products[0].url == "u"


@responses.activate
def test_fakestore_adapter_normalizes():
    responses.add(
        responses.GET,
        "https://fakestoreapi.com/products",
        json=[{"id": 5, "title": "Shirt", "description": "d2", "price": "12.50", "image": "i"}],
    )
    products = FakeStoreAdapter().fetch_products()
    assert products[0].external_id == "5"
    assert products[0].price == Decimal("12.50")
    assert products[0].url == "i"
