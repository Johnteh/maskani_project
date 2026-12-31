from rest_framework.routers import SimpleRouter

from .viewsets import OrganisationViewSet

router = SimpleRouter()
router.register('organisations', OrganisationViewSet, basename='organisation')

# mounted at the API root (not under auth/), so these are /api/v1/organisations/...
urlpatterns = router.urls
