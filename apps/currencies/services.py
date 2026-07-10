"""Currency storage + conversion services.

All product prices are stored in the base currency (USD). Any display currency
is derived through UAH cross rates sourced from the NBU:

    amount_to = amount_from * rate_to_uah(from) / rate_to_uah(to)

``rate_to_uah("UAH")`` is defined as 1 by construction.
"""
from __future__ import annotations

import bisect
import datetime as dt
import logging
from collections.abc import Iterable
from decimal import Decimal

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from .models import Currency, CurrencyRate
from .nbu import NBUClient, NBURate

logger = logging.getLogger("apps.currencies")

UAH = "UAH"
# Look-back buffer (days) used to resolve a rate when the exact date has none
# (NBU publishes no rates on weekends/holidays).
RATE_FALLBACK_DAYS = 10


class RateUnavailable(Exception):
    """Raised when no exchange rate can be resolved for a currency/date."""


# --------------------------------------------------------------------------- #
# Ingestion
# --------------------------------------------------------------------------- #
@transaction.atomic
def store_rates(rates: Iterable[NBURate]) -> int:
    """Upsert a batch of NBU rates, creating missing :class:`Currency` rows."""
    count = 0
    for rate in rates:
        Currency.objects.get_or_create(code=rate.code)
        CurrencyRate.objects.update_or_create(
            currency_id=rate.code,
            date=rate.date,
            defaults={"rate_to_uah": rate.rate_to_uah},
        )
        count += 1
    return count


def refresh_rates(days_back: int = 1, client: NBUClient | None = None) -> int:
    """Fetch and store NBU rates for the last ``days_back`` days (idempotent)."""
    client = client or NBUClient()
    today = timezone.localdate()
    total = 0
    for offset in range(days_back):
        day = today - dt.timedelta(days=offset)
        total += store_rates(client.fetch_for_date(day))
    logger.info("Stored %s rate rows across %s day(s)", total, days_back)
    return total


# --------------------------------------------------------------------------- #
# Point lookups
# --------------------------------------------------------------------------- #
def get_rate_to_uah(code: str, on_date: dt.date) -> Decimal:
    """Rate for ``code`` on ``on_date`` (or the most recent prior published day)."""
    if code == UAH:
        return Decimal(1)
    row = (
        CurrencyRate.objects.filter(currency_id=code, date__lte=on_date)
        .order_by("-date")
        .first()
    )
    if row is None:
        raise RateUnavailable(f"No rate for {code} on or before {on_date}")
    return row.rate_to_uah


def conversion_factor(
    on_date: dt.date, to_code: str, from_code: str | None = None
) -> Decimal:
    """Multiplier that converts an amount in ``from_code`` to ``to_code``.

    Because the factor is identical for every product on a given day, callers
    on the list endpoint compute it once and reuse it for the whole page.
    """
    from_code = from_code or settings.BASE_CURRENCY
    if from_code == to_code:
        return Decimal(1)
    return get_rate_to_uah(from_code, on_date) / get_rate_to_uah(to_code, on_date)


def convert(
    amount: Decimal, on_date: dt.date, to_code: str, from_code: str | None = None
) -> Decimal:
    return amount * conversion_factor(on_date, to_code, from_code)


# --------------------------------------------------------------------------- #
# Batch lookups (history endpoint)
# --------------------------------------------------------------------------- #
class RateProvider:
    """Preloads rates for a set of currencies over a date range.

    Avoids per-point DB round-trips when converting a whole price-history
    series. Uses binary search with the same weekend/holiday fallback as
    :func:`get_rate_to_uah`.
    """

    def __init__(self, codes: Iterable[str], start: dt.date, end: dt.date):
        wanted = {c for c in codes if c != UAH}
        lower_bound = start - dt.timedelta(days=RATE_FALLBACK_DAYS)
        self._series: dict[str, tuple[list[dt.date], list[Decimal]]] = {}

        rows = (
            CurrencyRate.objects.filter(
                currency_id__in=wanted, date__gte=lower_bound, date__lte=end
            )
            .order_by("currency_id", "date")
            .values_list("currency_id", "date", "rate_to_uah")
        )
        for code, date, rate in rows:
            dates, values = self._series.setdefault(code, ([], []))
            dates.append(date)
            values.append(rate)

    def rate_to_uah(self, code: str, on_date: dt.date) -> Decimal:
        if code == UAH:
            return Decimal(1)
        series = self._series.get(code)
        if not series or not series[0]:
            # Fall back to a direct query outside the preloaded window.
            return get_rate_to_uah(code, on_date)
        dates, values = series
        idx = bisect.bisect_right(dates, on_date) - 1
        if idx < 0:
            return get_rate_to_uah(code, on_date)
        return values[idx]

    def convert(
        self,
        amount: Decimal,
        on_date: dt.date,
        to_code: str,
        from_code: str | None = None,
    ) -> Decimal:
        from_code = from_code or settings.BASE_CURRENCY
        if from_code == to_code:
            return amount
        return (
            amount
            * self.rate_to_uah(from_code, on_date)
            / self.rate_to_uah(to_code, on_date)
        )
