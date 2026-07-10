"""Store integrations.

Each store exposes a different JSON shape; an adapter normalizes it into
:class:`NormalizedProduct`. New stores are added by writing an adapter and
registering it under a key referenced by ``Store.adapter_key`` — the fetch
pipeline never changes.
"""
from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

import requests

logger = logging.getLogger("apps.catalog.adapters")

DEFAULT_TIMEOUT = 20


@dataclass(frozen=True)
class NormalizedProduct:
    """A store product mapped onto our common vocabulary (price in USD)."""

    external_id: str
    title: str
    description: str
    price: Decimal
    url: str = ""


def _to_decimal(value) -> Decimal | None:
    try:
        return Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None


class StoreAdapter(ABC):
    """Base class for store integrations."""

    key: str
    default_base_url: str

    def __init__(self, base_url: str | None = None, timeout: int = DEFAULT_TIMEOUT):
        self.base_url = (base_url or self.default_base_url).rstrip("/")
        self.timeout = timeout

    @abstractmethod
    def fetch_products(self) -> list[NormalizedProduct]:
        """Return every product currently listed by the store."""

    def _get_json(self, path: str = "", **params):
        url = f"{self.base_url}{path}"
        response = requests.get(url, params=params or None, timeout=self.timeout)
        response.raise_for_status()
        return response.json()


class DummyJsonAdapter(StoreAdapter):
    """https://dummyjson.com/products — ``{"products": [...]}`` envelope."""

    key = "dummyjson"
    default_base_url = "https://dummyjson.com"

    def fetch_products(self) -> list[NormalizedProduct]:
        # limit=0 returns the full list in a single request.
        payload = self._get_json("/products", limit=0)
        items = payload.get("products", [])
        products: list[NormalizedProduct] = []
        for item in items:
            price = _to_decimal(item.get("price"))
            if price is None:
                continue
            products.append(
                NormalizedProduct(
                    external_id=str(item["id"]),
                    title=item.get("title", ""),
                    description=item.get("description", ""),
                    price=price,
                    url=item.get("thumbnail", ""),
                )
            )
        logger.info("dummyjson: normalized %s products", len(products))
        return products


class FakeStoreAdapter(StoreAdapter):
    """https://fakestoreapi.com/products — bare JSON array."""

    key = "fakestore"
    default_base_url = "https://fakestoreapi.com"

    def fetch_products(self) -> list[NormalizedProduct]:
        items = self._get_json("/products")
        products: list[NormalizedProduct] = []
        for item in items:
            price = _to_decimal(item.get("price"))
            if price is None:
                continue
            products.append(
                NormalizedProduct(
                    external_id=str(item["id"]),
                    title=item.get("title", ""),
                    description=item.get("description", ""),
                    price=price,
                    url=item.get("image", ""),
                )
            )
        logger.info("fakestore: normalized %s products", len(products))
        return products


# Registry of available adapters keyed by ``Store.adapter_key``.
_ADAPTERS: dict[str, type[StoreAdapter]] = {
    DummyJsonAdapter.key: DummyJsonAdapter,
    FakeStoreAdapter.key: FakeStoreAdapter,
}


def get_adapter(adapter_key: str, base_url: str | None = None) -> StoreAdapter:
    try:
        adapter_cls = _ADAPTERS[adapter_key]
    except KeyError as exc:
        raise ValueError(f"No adapter registered for key '{adapter_key}'") from exc
    return adapter_cls(base_url=base_url or None)


def available_adapter_keys() -> list[str]:
    return sorted(_ADAPTERS)
