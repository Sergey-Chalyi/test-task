from rest_framework.routers import DefaultRouter

from .views import PriceAlertViewSet

router = DefaultRouter()
router.register("alerts", PriceAlertViewSet, basename="alert")

urlpatterns = router.urls
