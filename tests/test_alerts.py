from __future__ import annotations

from decimal import Decimal

import pytest
from django.core import mail

from apps.alerts.models import PriceAlert
from apps.alerts.services import evaluate_alerts

pytestmark = pytest.mark.django_db


def _make_alert(user, product, currencies, threshold):
    return PriceAlert.objects.create(
        user=user,
        product=product,
        threshold_price=Decimal(threshold),
        currency=currencies["USD"],
    )


def test_alert_fires_once_when_below_threshold(user, rates, tracked_product, currencies):
    # min price today is 10 USD; threshold 15 -> should fire.
    alert = _make_alert(user, tracked_product, currencies, "15.00")

    sent = evaluate_alerts()
    assert sent == 1
    assert len(mail.outbox) == 1
    assert user.email in mail.outbox[0].to

    alert.refresh_from_db()
    assert alert.armed is False
    assert alert.last_triggered_at is not None

    # Running again does not re-send while still below and disarmed.
    assert evaluate_alerts() == 0
    assert len(mail.outbox) == 1


def test_alert_not_fired_when_above_threshold(user, rates, tracked_product, currencies):
    # min price 10 USD; threshold 5 -> stays armed, no email.
    _make_alert(user, tracked_product, currencies, "5.00")
    assert evaluate_alerts() == 0
    assert len(mail.outbox) == 0


def test_alert_rearms_after_recovery(user, rates, tracked_product, currencies):
    alert = _make_alert(user, tracked_product, currencies, "5.00")
    alert.armed = False
    alert.save(update_fields=["armed"])

    # Price (10) is above threshold (5) -> re-arm, no email.
    evaluate_alerts()
    alert.refresh_from_db()
    assert alert.armed is True
    assert len(mail.outbox) == 0


def test_alert_create_via_api(api_client, currencies, tracked_product):
    resp = api_client.post(
        "/api/alerts/",
        {"product": tracked_product.id, "threshold_price": "12.00", "currency": "USD"},
    )
    assert resp.status_code == 201
    assert resp.data["armed"] is True
    assert PriceAlert.objects.filter(product=tracked_product).count() == 1
