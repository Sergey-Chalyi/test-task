"""Currency reference data and historical exchange rates.

We source rates from the National Bank of Ukraine (NBU) open API, which quotes
every currency against the Ukrainian hryvnia (UAH). We therefore store each
rate as ``rate_to_uah`` (how many UAH one unit of the currency is worth on a
given date) and derive any cross rate (e.g. USD -> EUR) from those.
"""
from __future__ import annotations

from django.db import models


class Currency(models.Model):
    """An ISO-4217 currency the service can display prices in."""

    code = models.CharField(max_length=3, primary_key=True)
    name = models.CharField(max_length=64, blank=True)
    # Number of minor-unit decimals used when rendering amounts (2 for USD/EUR/UAH).
    decimals = models.PositiveSmallIntegerField(default=2)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ("code",)
        verbose_name_plural = "currencies"

    def __str__(self) -> str:
        return self.code


class CurrencyRate(models.Model):
    """Value of one unit of ``currency`` expressed in UAH on ``date``."""

    currency = models.ForeignKey(
        Currency, on_delete=models.CASCADE, related_name="rates"
    )
    date = models.DateField()
    rate_to_uah = models.DecimalField(max_digits=20, decimal_places=6)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["currency", "date"], name="uniq_currency_rate_per_day"
            )
        ]
        indexes = [
            models.Index(fields=["currency", "-date"]),
        ]
        ordering = ("-date",)

    def __str__(self) -> str:
        return f"{self.currency_id} @ {self.date}: {self.rate_to_uah} UAH"
