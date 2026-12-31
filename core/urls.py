from django.contrib import admin
from django.urls import include, path

from .views import health_check

# Every API route lives here, so the version prefix is written once. A new app adds one line.
# Each app is namespaced, so a route is reversed as e.g. reverse('v1:properties:unit-list').
api_v1 = [
    path('auth/', include(('identity.urls', 'identity'), namespace='identity')),
    path('', include(('identity.organisation_urls', 'organisations'), namespace='organisations')),
    path('', include(('properties.urls', 'properties'), namespace='properties')),
    path('', include(('catalogue.urls', 'catalogue'), namespace='catalogue')),
]

urlpatterns = [
    path('admin/', admin.site.urls),
    path('health/', health_check, name='health-check'),
    path('api/v1/', include((api_v1, 'v1'), namespace='v1')),
]
