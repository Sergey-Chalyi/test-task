from __future__ import annotations

from rest_framework import viewsets

from .models import PriceAlert
from .serializers import PriceAlertSerializer


class PriceAlertViewSet(viewsets.ModelViewSet):
    """CRUD for a user's price-drop alerts.

    Backs the product page's "notify me when the price drops below X" option;
    the client POSTs ``{product, threshold_price, currency}``.
    """

    serializer_class = PriceAlertSerializer

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):  # OpenAPI schema generation
            return PriceAlert.objects.none()
        return PriceAlert.objects.filter(user=self.request.user).select_related(
            "product", "currency"
        )
