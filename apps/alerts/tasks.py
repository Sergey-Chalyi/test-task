"""Celery task that evaluates price alerts (runs after the daily stats rebuild)."""
from __future__ import annotations

from celery import shared_task

from .services import evaluate_alerts


@shared_task
def evaluate_price_alerts(on_date=None) -> int:
    return evaluate_alerts(on_date)
