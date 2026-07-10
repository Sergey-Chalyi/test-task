"""Thin client for the National Bank of Ukraine (NBU) exchange-rate API.

The NBU publishes an open, key-less endpoint that returns the official rate of
every tracked currency against UAH for a given day::

    GET https://bank.gov.ua/NBUStatService/v1/statdirectory/exchange?date=YYYYMMDD&json

Each item looks like::

    {"r030": 840, "txt": "US Dollar", "rate": 41.5, "cc": "USD", "exchangedate": "10.07.2026"}

``rate`` is the value of one unit of ``cc`` in UAH.
"""
from __future__ import annotations

import datetime as dt
import logging
from dataclasses import dataclass
from decimal import Decimal

import requests
from django.conf import settings

logger = logging.getLogger("apps.currencies.nbu")

DEFAULT_TIMEOUT = 15


@dataclass(frozen=True)
class NBURate:
    code: str
    rate_to_uah: Decimal
    date: dt.date


class NBUClient:
    """Fetches official UAH exchange rates from the NBU."""

    def __init__(self, base_url: str | None = None, timeout: int = DEFAULT_TIMEOUT):
        self.base_url = base_url or settings.NBU_EXCHANGE_URL
        self.timeout = timeout

    def fetch_for_date(self, on_date: dt.date) -> list[NBURate]:
        """Return every currency's rate for ``on_date`` (UAH implied as 1.0).

        The NBU returns the rates effective on the requested business day; on
        weekends/holidays it returns the last published set for that date.
        """
        params = {"date": on_date.strftime("%Y%m%d"), "json": ""}
        response = requests.get(self.base_url, params=params, timeout=self.timeout)
        response.raise_for_status()
        payload = response.json()

        rates: list[NBURate] = []
        for item in payload:
            code = item.get("cc")
            raw_rate = item.get("rate")
            if not code or raw_rate is None:
                continue
            rates.append(
                NBURate(
                    code=code,
                    rate_to_uah=Decimal(str(raw_rate)),
                    date=on_date,
                )
            )
        logger.info("Fetched %s NBU rates for %s", len(rates), on_date)
        return rates
