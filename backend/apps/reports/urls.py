"""
URL configuration for the reports app.
"""
from django.urls import include, path
from rest_framework.routers import DefaultRouter

from .views import ReportViewSet

# Create a router and register our viewsets with it.
router = DefaultRouter()
router.register(r'', ReportViewSet, basename='report')

# The API URLs are now determined automatically by the router.
urlpatterns = [
    path('', include(router.urls)),
]
