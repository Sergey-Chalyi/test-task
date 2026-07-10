from __future__ import annotations

from decimal import Decimal

import pytest

from apps.catalog.models import ProductDailyStat, Trend
from apps.catalog.services.pricing import classify_trend, rebuild_daily_stats

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize(
    "today_avg, baseline, expected",
    [
        (Decimal("15"), Decimal("30"), Trend.DOWN),
        (Decimal("45"), Decimal("30"), Trend.UP),
        (Decimal("30"), Decimal("30"), Trend.SAME),
        (Decimal("15"), None, Trend.UNKNOWN),
    ],
)
def test_classify_trend(today_avg, baseline, expected):
    assert classify_trend(today_avg, baseline, 0.01) == expected


def test_compute_daily_stat_aggregates_and_trend(tracked_product, today):
    stat = ProductDailyStat.objects.get(product=tracked_product, date=today)
    assert stat.price_min == Decimal("10.00")
    assert stat.price_max == Decimal("20.00")
    assert stat.price_avg == Decimal("15.0000")
    assert stat.store_count == 2
    # today's avg (15) is below the ~30 baseline -> falling
    assert stat.trend == Trend.DOWN


def test_rebuild_daily_stats_is_idempotent(tracked_product, today):
    created = rebuild_daily_stats(today)
    assert created == 1
    # Running again updates in place rather than duplicating.
    rebuild_daily_stats(today)
    assert ProductDailyStat.objects.filter(product=tracked_product, date=today).count() == 1
