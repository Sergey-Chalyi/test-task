"""DRF serializers for the catalog API.

Prices are stored in USD; every serializer renders amounts in the caller's
chosen display currency. The conversion factor (list/detail, single date) or a
:class:`RateProvider` (history, many dates) is supplied via serializer context.
"""
from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

from rest_framework import serializers

from apps.currencies.models import Currency

from .models import Product, Store, WatchlistItem


def quantize_money(amount: Decimal, decimals: int) -> Decimal:
    """Round a monetary amount to the currency's minor-unit precision."""
    exponent = Decimal(1).scaleb(-decimals)
    return Decimal(amount).quantize(exponent, rounding=ROUND_HALF_UP)


class StoreSerializer(serializers.ModelSerializer):
    class Meta:
        model = Store
        fields = ("id", "code", "name", "is_active")


class ProductListItemSerializer(serializers.Serializer):
    """One row of the product-list page (built from a ``ProductDailyStat``)."""

    id = serializers.IntegerField(source="product_id")
    name = serializers.CharField(source="product.name")
    currency = serializers.SerializerMethodField()
    date = serializers.DateField()
    price_min = serializers.SerializerMethodField()
    price_max = serializers.SerializerMethodField()
    trend = serializers.CharField()
    store_count = serializers.IntegerField()

    def _convert(self, amount: Decimal) -> str:
        factor = self.context["factor"]
        decimals = self.context["decimals"]
        # Render as a string (like DRF's DecimalField) so money is represented
        # consistently and without binary-float rounding across all endpoints.
        return str(quantize_money(amount * factor, decimals))

    def get_currency(self, obj) -> str:
        return self.context["currency"]

    def get_price_min(self, obj) -> str:
        return self._convert(obj.price_min)

    def get_price_max(self, obj) -> str:
        return self._convert(obj.price_max)


class ProductDetailSerializer(serializers.Serializer):
    """Product page header: name, description, today's price range."""

    id = serializers.IntegerField()
    name = serializers.CharField()
    description = serializers.CharField()
    currency = serializers.CharField()
    date = serializers.DateField(allow_null=True)
    price_min = serializers.DecimalField(
        max_digits=14, decimal_places=2, allow_null=True
    )
    price_max = serializers.DecimalField(
        max_digits=14, decimal_places=2, allow_null=True
    )
    trend = serializers.CharField(allow_null=True)
    store_count = serializers.IntegerField()


class StorePriceSerializer(serializers.Serializer):
    """A single "store — price" pair for the "show all prices" action."""

    store_code = serializers.CharField()
    store_name = serializers.CharField()
    price = serializers.DecimalField(max_digits=14, decimal_places=2)
    external_url = serializers.CharField(allow_blank=True)


class PricePointSerializer(serializers.Serializer):
    date = serializers.DateField()
    price = serializers.DecimalField(max_digits=14, decimal_places=2)


class StoreSeriesSerializer(serializers.Serializer):
    store_code = serializers.CharField()
    store_name = serializers.CharField()
    points = PricePointSerializer(many=True)


class PriceHistorySerializer(serializers.Serializer):
    """Full payload for the price-history chart (per-store lines + average)."""

    currency = serializers.CharField()
    date_from = serializers.DateField()
    date_to = serializers.DateField()
    stores = StoreSeriesSerializer(many=True)
    average = PricePointSerializer(many=True)


class WatchlistItemSerializer(serializers.ModelSerializer):
    product_name = serializers.CharField(source="product.name", read_only=True)

    class Meta:
        model = WatchlistItem
        fields = ("id", "product", "product_name", "created_at")
        read_only_fields = ("created_at",)

    def validate_product(self, product: Product) -> Product:
        user = self.context["request"].user
        if WatchlistItem.objects.filter(user=user, product=product).exists():
            raise serializers.ValidationError("Product is already on your watchlist.")
        return product

    def create(self, validated_data):
        validated_data["user"] = self.context["request"].user
        return super().create(validated_data)


class CurrencySerializer(serializers.ModelSerializer):
    class Meta:
        model = Currency
        fields = ("code", "name", "decimals")
