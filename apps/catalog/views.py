"""Catalog API: product list/detail plus the "all prices" and "history" views.

Every price-returning endpoint accepts ``?currency=<CODE>`` and renders amounts
in that currency (default USD). Because a single-day conversion is a constant
factor, the list endpoint sorts and paginates on stored USD columns in the DB
and converts only the current page.
"""
from __future__ import annotations

import datetime as dt

from django.conf import settings
from django.db.models import Case, IntegerField, Max, When
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.dateparse import parse_date
from drf_spectacular.utils import OpenApiParameter, OpenApiTypes, extend_schema
from rest_framework import mixins, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.pagination import LimitOffsetPagination
from rest_framework.response import Response

from apps.currencies.models import Currency
from apps.currencies.services import (
    RateProvider,
    RateUnavailable,
    conversion_factor,
)

from .models import PriceRecord, Product, ProductDailyStat, Store, Trend, WatchlistItem
from .selectors import price_history, today_prices
from .serializers import (
    CurrencySerializer,
    PriceHistorySerializer,
    ProductDetailSerializer,
    ProductListItemSerializer,
    StorePriceSerializer,
    StoreSerializer,
    WatchlistItemSerializer,
    quantize_money,
)

DEFAULT_HISTORY_DAYS = 30

_CURRENCY_PARAM = OpenApiParameter(
    "currency",
    OpenApiTypes.STR,
    description="ISO-4217 display currency (default USD).",
)

# Ordinal used to sort by trend: rising first when descending.
_TREND_RANK = Case(
    When(trend=Trend.UP, then=3),
    When(trend=Trend.SAME, then=2),
    When(trend=Trend.DOWN, then=1),
    default=0,
    output_field=IntegerField(),
)
_ORDERING = {
    "name": ("product__name",),
    "-name": ("-product__name",),
    "price": ("price_min", "product__name"),
    "-price": ("-price_min", "product__name"),
    "trend": ("trend_rank", "product__name"),
    "-trend": ("-trend_rank", "product__name"),
}


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def resolve_currency(request) -> Currency:
    code = request.query_params.get("currency", settings.BASE_CURRENCY).upper()
    currency = Currency.objects.filter(code=code, is_active=True).first()
    if currency is None:
        raise ValidationError({"currency": f"Unknown or inactive currency '{code}'."})
    return currency


def factor_or_400(on_date: dt.date, to_code: str):
    try:
        return conversion_factor(on_date, to_code)
    except RateUnavailable as exc:
        raise ValidationError({"currency": str(exc)}) from exc


def latest_price_date(product_id: int) -> dt.date | None:
    return PriceRecord.objects.filter(offer__product_id=product_id).aggregate(
        d=Max("date")
    )["d"]


def parse_date_param(request, key: str, default: dt.date) -> dt.date:
    raw = request.query_params.get(key)
    if not raw:
        return default
    value = parse_date(raw)
    if value is None:
        raise ValidationError({key: "Expected a date in YYYY-MM-DD format."})
    return value


# --------------------------------------------------------------------------- #
# Products
# --------------------------------------------------------------------------- #
class ProductViewSet(viewsets.ViewSet):
    """The user's tracked products and their price information."""

    def _watchlist_product_ids(self):
        return WatchlistItem.objects.filter(user=self.request.user).values_list(
            "product_id", flat=True
        )

    @extend_schema(
        parameters=[
            _CURRENCY_PARAM,
            OpenApiParameter(
                "ordering",
                OpenApiTypes.STR,
                enum=list(_ORDERING),
                description="Sort key: price / trend / name (prefix '-' to reverse).",
            ),
        ],
        responses=ProductListItemSerializer(many=True),
    )
    def list(self, request):
        """Product-list page: name, today's price range, and 30-day trend."""
        currency = resolve_currency(request)
        product_ids = list(self._watchlist_product_ids())

        reference_date = (
            ProductDailyStat.objects.filter(product_id__in=product_ids).aggregate(
                d=Max("date")
            )["d"]
            or timezone.localdate()
        )
        factor = factor_or_400(reference_date, currency.code)

        ordering = request.query_params.get("ordering", "name")
        order_fields = _ORDERING.get(ordering, _ORDERING["name"])
        queryset = ProductDailyStat.objects.filter(
            product_id__in=product_ids, date=reference_date
        ).select_related("product")
        if "trend_rank" in order_fields[0]:
            queryset = queryset.annotate(trend_rank=_TREND_RANK)
        queryset = queryset.order_by(*order_fields)

        paginator = LimitOffsetPagination()
        page = paginator.paginate_queryset(queryset, request, view=self)
        context = {
            "currency": currency.code,
            "decimals": currency.decimals,
            "factor": factor,
        }
        serializer = ProductListItemSerializer(page, many=True, context=context)
        return paginator.get_paginated_response(serializer.data)

    @extend_schema(parameters=[_CURRENCY_PARAM], responses=ProductDetailSerializer)
    def retrieve(self, request, pk=None):
        """Product page header: name, description, today's price range."""
        product = get_object_or_404(Product, pk=pk)
        currency = resolve_currency(request)
        stat = (
            ProductDailyStat.objects.filter(product=product).order_by("-date").first()
        )
        if stat is None:
            data = {
                "id": product.id,
                "name": product.name,
                "description": product.description,
                "currency": currency.code,
                "date": None,
                "price_min": None,
                "price_max": None,
                "trend": None,
                "store_count": 0,
            }
        else:
            factor = factor_or_400(stat.date, currency.code)
            data = {
                "id": product.id,
                "name": product.name,
                "description": product.description,
                "currency": currency.code,
                "date": stat.date,
                "price_min": quantize_money(stat.price_min * factor, currency.decimals),
                "price_max": quantize_money(stat.price_max * factor, currency.decimals),
                "trend": stat.trend,
                "store_count": stat.store_count,
            }
        return Response(ProductDetailSerializer(data).data)

    @extend_schema(
        parameters=[_CURRENCY_PARAM],
        responses=StorePriceSerializer(many=True),
    )
    @action(detail=True, methods=["get"])
    def prices(self, request, pk=None):
        """"Show all prices": today's store -> price pairs."""
        product = get_object_or_404(Product, pk=pk)
        currency = resolve_currency(request)
        reference_date = latest_price_date(product.id)
        if reference_date is None:
            return Response({"currency": currency.code, "date": None, "prices": []})

        factor = factor_or_400(reference_date, currency.code)
        rows = today_prices(product.id, reference_date)
        prices = [
            {
                "store_code": row["store_code"],
                "store_name": row["store_name"],
                "price": quantize_money(row["price"] * factor, currency.decimals),
                "external_url": row["external_url"],
            }
            for row in rows
        ]
        return Response(
            {
                "currency": currency.code,
                "date": reference_date,
                "prices": StorePriceSerializer(prices, many=True).data,
            }
        )

    @extend_schema(
        parameters=[
            _CURRENCY_PARAM,
            OpenApiParameter("from", OpenApiTypes.DATE, description="Start date (inclusive)."),
            OpenApiParameter("to", OpenApiTypes.DATE, description="End date (inclusive)."),
        ],
        responses=PriceHistorySerializer,
    )
    @action(detail=True, methods=["get"])
    def history(self, request, pk=None):
        """"Show price history": per-store lines plus the average line."""
        product = get_object_or_404(Product, pk=pk)
        currency = resolve_currency(request)

        default_to = latest_price_date(product.id) or timezone.localdate()
        date_to = parse_date_param(request, "to", default_to)
        date_from = parse_date_param(
            request, "from", date_to - dt.timedelta(days=DEFAULT_HISTORY_DAYS)
        )
        if date_from > date_to:
            raise ValidationError({"from": "'from' must be on or before 'to'."})

        history = price_history(product.id, date_from, date_to)
        provider = RateProvider([currency.code], date_from, date_to)
        decimals = currency.decimals

        def convert_points(points):
            return [
                {
                    "date": point.date,
                    "price": quantize_money(
                        provider.convert(point.price, point.date, currency.code),
                        decimals,
                    ),
                }
                for point in points
            ]

        payload = {
            "currency": currency.code,
            "date_from": date_from,
            "date_to": date_to,
            "stores": [
                {
                    "store_code": series.store_code,
                    "store_name": series.store_name,
                    "points": convert_points(series.points),
                }
                for series in history.stores
            ],
            "average": convert_points(history.average),
        }
        return Response(PriceHistorySerializer(payload).data)


# --------------------------------------------------------------------------- #
# Watchlist / reference data
# --------------------------------------------------------------------------- #
class WatchlistViewSet(
    mixins.ListModelMixin,
    mixins.CreateModelMixin,
    mixins.DestroyModelMixin,
    viewsets.GenericViewSet,
):
    """Manage the set of products a user tracks."""

    serializer_class = WatchlistItemSerializer

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):  # OpenAPI schema generation
            return WatchlistItem.objects.none()
        return WatchlistItem.objects.filter(user=self.request.user).select_related(
            "product"
        )


class StoreViewSet(mixins.ListModelMixin, viewsets.GenericViewSet):
    queryset = Store.objects.filter(is_active=True)
    serializer_class = StoreSerializer


class CurrencyViewSet(mixins.ListModelMixin, viewsets.GenericViewSet):
    queryset = Currency.objects.filter(is_active=True)
    serializer_class = CurrencySerializer
