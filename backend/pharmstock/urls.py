"""
Main URL configuration for the pharmstock project.

This module routes URLs to the appropriate apps and sets up the
OpenAPI 3 schema and documentation endpoints using drf-spectacular.
"""
from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.db import connection
from django.urls import include, path
from drf_spectacular.utils import extend_schema
from drf_spectacular.views import (
    SpectacularAPIView,
    SpectacularRedocView,
    SpectacularSwaggerView,
)
from rest_framework.decorators import (
    api_view,
    authentication_classes,
    permission_classes,
    throttle_classes,
)
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from utils.permissions import IsDebugOrAdminRole
from utils.schema import HEALTH_SCHEMA


@extend_schema(**HEALTH_SCHEMA)
@api_view(['GET'])
@authentication_classes([])
@permission_classes([AllowAny])
@throttle_classes([])
def health_check(request):
    try:
        with connection.cursor() as cursor:
            cursor.execute('SELECT 1')
        return Response({'status': 'ok'}, status=200)
    except Exception:
        return Response({'status': 'unavailable'}, status=503)

# Main URL patterns for the project
urlpatterns = [
    path('health/', health_check, name='health_check'),
    path('admin/', admin.site.urls),

    # API endpoints version 1
    path('api/v1/', include([
        path('auth/', include('apps.authentication.urls')),
        path('inventory/', include('apps.inventory.urls')),
        path('reports/', include('apps.reports.urls')),
        path('suppliers/', include('apps.suppliers.urls')),
    ])),

    # OpenAPI 3 schema and documentation endpoints
    path(
        'api/schema/',
        SpectacularAPIView.as_view(permission_classes=[IsDebugOrAdminRole]),
        name='schema',
    ),
    path(
        'swagger/',
        SpectacularSwaggerView.as_view(
            url_name='schema', permission_classes=[IsDebugOrAdminRole]
        ),
        name='schema-swagger-ui',
    ),
    path(
        'redoc/',
        SpectacularRedocView.as_view(
            url_name='schema', permission_classes=[IsDebugOrAdminRole]
        ),
        name='schema-redoc',
    ),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)