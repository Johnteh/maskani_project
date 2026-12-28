from rest_framework.routers import SimpleRouter

from .viewsets import PropertyChargeViewSet, PropertyViewSet, UnitViewSet

router = SimpleRouter()
router.register('properties', PropertyViewSet, basename='property')
router.register('units', UnitViewSet, basename='unit')
router.register('property_charges', PropertyChargeViewSet, basename='property-charge')

urlpatterns = router.urls
