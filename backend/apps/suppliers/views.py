"""
Views for the suppliers app.

This module provides the viewset for the Supplier model, with support
for filtering, searching, and ordering to allow for efficient querying
of supplier data.
"""
from django_filters.rest_framework import DjangoFilterBackend
from drf_spectacular.utils import extend_schema_view
from rest_framework import filters, viewsets
from utils.permissions import IsAdminOrManagerWrite
from utils.schema import SUPPLIER_SCHEMA

from .models import Supplier
from .serializers import SupplierSerializer


@extend_schema_view(**SUPPLIER_SCHEMA)
class SupplierViewSet(viewsets.ModelViewSet):
    queryset = Supplier.objects.all()
    serializer_class = SupplierSerializer
    permission_classes = [IsAdminOrManagerWrite]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ['supplier_type', 'is_active']
    search_fields = ['name', 'contact_name', 'email', 'phone', 'address']
    ordering_fields = ['name', 'created_at']
