from rest_framework.routers import SimpleRouter

from .viewsets import ChargeTypeViewSet

router = SimpleRouter()
router.register('charge_types', ChargeTypeViewSet, basename='charge-type')

urlpatterns = router.urls
