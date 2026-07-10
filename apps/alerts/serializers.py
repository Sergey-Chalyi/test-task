from __future__ import annotations

from decimal import Decimal

from rest_framework import serializers

from apps.currencies.models import Currency

from .models import PriceAlert


class PriceAlertSerializer(serializers.ModelSerializer):
    currency = serializers.SlugRelatedField(
        slug_field="code", queryset=Currency.objects.filter(is_active=True)
    )

    class Meta:
        model = PriceAlert
        fields = (
            "id",
            "product",
            "threshold_price",
            "currency",
            "is_active",
            "armed",
            "last_triggered_at",
            "created_at",
        )
        read_only_fields = ("armed", "last_triggered_at", "created_at")

    def validate_threshold_price(self, value: Decimal) -> Decimal:
        if value <= 0:
            raise serializers.ValidationError("Threshold price must be positive.")
        return value

    def create(self, validated_data):
        validated_data["user"] = self.context["request"].user
        return super().create(validated_data)
