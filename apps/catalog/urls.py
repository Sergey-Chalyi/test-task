from rest_framework.routers import DefaultRouter

from .views import (
    CurrencyViewSet,
    ProductViewSet,
    StoreViewSet,
    WatchlistViewSet,
)

router = DefaultRouter()
router.register("products", ProductViewSet, basename="product")
router.register("watchlist", WatchlistViewSet, basename="watchlist")
router.register("stores", StoreViewSet, basename="store")
router.register("currencies", CurrencyViewSet, basename="currency")

urlpatterns = router.urls
