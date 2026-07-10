"""Price-drop email alerts.

A user asks to be emailed when a product's price falls below a threshold they
specify (in a currency they choose). To avoid re-sending on every run while the
price stays low, an alert is "armed" only while the current price is above the
threshold; it fires once on the downward crossing and re-arms when the price
recovers.
"""
from __future__ import annotations

from django.conf import settings
from django.db import models


class PriceAlert(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="price_alerts"
    )
    product = models.ForeignKey(
        "catalog.Product", on_delete=models.CASCADE, related_name="price_alerts"
    )
    threshold_price = models.DecimalField(max_digits=12, decimal_places=2)
    currency = models.ForeignKey(
        "currencies.Currency", on_delete=models.PROTECT, related_name="+"
    )
    is_active = models.BooleanField(default=True)
    # True while the price is above the threshold (i.e. ready to fire on a drop).
    armed = models.BooleanField(default=True)
    last_triggered_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=["is_active", "product"])]
        ordering = ("-created_at",)

    def __str__(self) -> str:
        return f"{self.user_id}: {self.product_id} < {self.threshold_price} {self.currency_id}"
