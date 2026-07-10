"""Evaluate price alerts and send notification emails."""
from __future__ import annotations

import datetime as dt
import logging
from decimal import Decimal

from django.conf import settings
from django.core.mail import send_mail
from django.db.models import Max
from django.template.loader import render_to_string
from django.utils import timezone

from apps.catalog.models import ProductDailyStat
from apps.currencies.services import conversion_factor
from apps.currencies.services import RateUnavailable

from .models import PriceAlert

logger = logging.getLogger("apps.alerts")


def _latest_stats(product_ids, on_date: dt.date) -> dict[int, ProductDailyStat]:
    """Most recent daily stat (on or before ``on_date``) per product."""
    latest_dates = (
        ProductDailyStat.objects.filter(product_id__in=product_ids, date__lte=on_date)
        .values("product_id")
        .annotate(d=Max("date"))
    )
    wanted = {(row["product_id"], row["d"]) for row in latest_dates}
    stats = ProductDailyStat.objects.filter(
        product_id__in=[pid for pid, _ in wanted],
        date__in=[d for _, d in wanted],
    )
    return {s.product_id: s for s in stats if (s.product_id, s.date) in wanted}


def evaluate_alerts(on_date: dt.date | None = None) -> int:
    """Check every active alert and email users whose product dropped below target.

    Returns the number of notifications sent. Comparison is done in USD: the
    user's threshold is converted to USD once per currency, and compared to the
    product's lowest price (``price_min``).
    """
    on_date = on_date or timezone.localdate()
    alerts = list(
        PriceAlert.objects.filter(is_active=True).select_related("product", "currency")
    )
    if not alerts:
        return 0

    stats = _latest_stats({a.product_id for a in alerts}, on_date)

    # Convert each threshold currency to USD once (rate is shared across alerts).
    usd_factor: dict[str, Decimal] = {}

    def threshold_in_usd(alert: PriceAlert) -> Decimal | None:
        code = alert.currency_id
        if code not in usd_factor:
            try:
                usd_factor[code] = conversion_factor(
                    on_date, settings.BASE_CURRENCY, from_code=code
                )
            except RateUnavailable:
                usd_factor[code] = None  # type: ignore[assignment]
        factor = usd_factor[code]
        return None if factor is None else alert.threshold_price * factor

    sent = 0
    for alert in alerts:
        stat = stats.get(alert.product_id)
        if stat is None:
            continue
        threshold_usd = threshold_in_usd(alert)
        if threshold_usd is None:
            logger.warning("Skipping alert %s: no rate for %s", alert.pk, alert.currency_id)
            continue

        below = stat.price_min <= threshold_usd
        if below and alert.armed:
            _send_alert_email(alert, stat)
            alert.armed = False
            alert.last_triggered_at = timezone.now()
            alert.save(update_fields=["armed", "last_triggered_at"])
            sent += 1
        elif not below and not alert.armed:
            # Price recovered above threshold: re-arm for the next drop.
            alert.armed = True
            alert.save(update_fields=["armed"])

    logger.info("Evaluated %s alerts, sent %s emails", len(alerts), sent)
    return sent


def _send_alert_email(alert: PriceAlert, stat: ProductDailyStat) -> None:
    """Email the user that their product is now below the target price."""
    decimals = alert.currency.decimals
    # Show the current lowest price back in the user's chosen currency.
    try:
        to_currency_factor = conversion_factor(
            stat.date, alert.currency_id, from_code=settings.BASE_CURRENCY
        )
        current_price = (stat.price_min * to_currency_factor).quantize(
            Decimal(1).scaleb(-decimals)
        )
    except RateUnavailable:
        current_price = stat.price_min

    context = {
        "product_name": alert.product.name,
        "current_price": current_price,
        "threshold_price": alert.threshold_price,
        "currency": alert.currency_id,
        "date": stat.date,
    }
    subject = f"Price drop: {alert.product.name}"
    body = render_to_string("alerts/price_drop_email.txt", context)
    send_mail(
        subject=subject,
        message=body,
        from_email=settings.DEFAULT_FROM_EMAIL,
        recipient_list=[alert.user.email],
        fail_silently=False,
    )
