from django.contrib import admin

from .models import (
    PriceRecord,
    Product,
    ProductDailyStat,
    ProductOffer,
    Store,
    WatchlistItem,
)


class ProductOfferInline(admin.TabularInline):
    model = ProductOffer
    extra = 0
    autocomplete_fields = ("store",)


@admin.register(Store)
class StoreAdmin(admin.ModelAdmin):
    list_display = ("name", "code", "adapter_key", "is_active")
    list_filter = ("is_active", "adapter_key")
    search_fields = ("name", "code")


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = ("name", "created_at")
    search_fields = ("name",)
    inlines = (ProductOfferInline,)


@admin.register(ProductOffer)
class ProductOfferAdmin(admin.ModelAdmin):
    list_display = ("product", "store", "external_id", "is_active")
    list_filter = ("store", "is_active")
    search_fields = ("product__name", "external_id")
    autocomplete_fields = ("product", "store")


@admin.register(PriceRecord)
class PriceRecordAdmin(admin.ModelAdmin):
    list_display = ("offer", "date", "price")
    list_filter = ("offer__store",)
    date_hierarchy = "date"


@admin.register(ProductDailyStat)
class ProductDailyStatAdmin(admin.ModelAdmin):
    list_display = ("product", "date", "price_min", "price_max", "trend", "store_count")
    list_filter = ("trend",)
    date_hierarchy = "date"
    search_fields = ("product__name",)


@admin.register(WatchlistItem)
class WatchlistItemAdmin(admin.ModelAdmin):
    list_display = ("user", "product", "created_at")
    search_fields = ("user__email", "product__name")
