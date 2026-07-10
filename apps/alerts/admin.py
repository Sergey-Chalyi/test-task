from django.contrib import admin

from .models import PriceAlert


@admin.register(PriceAlert)
class PriceAlertAdmin(admin.ModelAdmin):
    list_display = (
        "user",
        "product",
        "threshold_price",
        "currency",
        "is_active",
        "armed",
        "last_triggered_at",
    )
    list_filter = ("is_active", "armed", "currency")
    search_fields = ("user__email", "product__name")
    autocomplete_fields = ("user", "product")
