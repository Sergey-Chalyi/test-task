from django.contrib import admin

from .models import Currency, CurrencyRate


@admin.register(Currency)
class CurrencyAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "decimals", "is_active")
    list_filter = ("is_active",)
    search_fields = ("code", "name")


@admin.register(CurrencyRate)
class CurrencyRateAdmin(admin.ModelAdmin):
    list_display = ("currency", "date", "rate_to_uah")
    list_filter = ("currency",)
    date_hierarchy = "date"
