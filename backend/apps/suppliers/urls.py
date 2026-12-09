"""
URL configuration for the suppliers app.
"""
from django.urls import include, path
from rest_framework.routers import DefaultRouter

from .views import SupplierViewSet

# Create a router and register our viewsets with it.
router = DefaultRouter()
router.register(r'', SupplierViewSet, basename='supplier')

# The API URLs are now determined automatically by the router.
urlpatterns = [
    path('', include(router.urls)),
]
