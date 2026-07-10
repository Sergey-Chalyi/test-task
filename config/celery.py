"""Celery application bootstrap."""
import os

from celery import Celery

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

app = Celery("pricetracker")
# Read config from Django settings, namespaced with CELERY_.
app.config_from_object("django.conf:settings", namespace="CELERY")
# Auto-discover tasks.py modules in every installed app.
app.autodiscover_tasks()
