from __future__ import annotations

import datetime as dt
from decimal import Decimal

import pytest

from apps.currencies.services import (
    RateProvider,
    RateUnavailable,
    conversion_factor,
    convert,
    get_rate_to_uah,
)

pytestmark = pytest.mark.django_db


def test_uah_rate_is_one(currencies, today):
    assert get_rate_to_uah("UAH", today) == Decimal(1)


def test_usd_to_uah_uses_nbu_rate(rates, today):
    # 1 USD = 40 UAH
    assert conversion_factor(today, "UAH") == Decimal("40")
    assert convert(Decimal("10"), today, "UAH") == Decimal("400")


def test_usd_to_eur_cross_rate(rates, today):
    # USD/EUR = rate_usd / rate_eur = 40 / 44
    factor = conversion_factor(today, "EUR")
    assert factor == Decimal("40") / Decimal("44")


def test_same_currency_factor_is_identity(rates, today):
    assert conversion_factor(today, "USD") == Decimal(1)


def test_missing_rate_raises(currencies, today):
    with pytest.raises(RateUnavailable):
        get_rate_to_uah("USD", today)  # no rate rows created


def test_rate_provider_falls_back_to_prior_day(currencies):
    from apps.currencies.models import CurrencyRate

    monday = dt.date(2026, 7, 6)
    saturday = dt.date(2026, 7, 11)  # no rate published
    CurrencyRate.objects.create(currency_id="USD", date=monday, rate_to_uah=Decimal("41"))

    provider = RateProvider(["USD"], monday, saturday)
    assert provider.rate_to_uah("USD", saturday) == Decimal("41")
    assert provider.convert(Decimal("2"), saturday, "UAH") == Decimal("82")
