"""
Views for the inventory app.

This module provides viewsets for all inventory-related models,
implementing DRF best practices for a scalable and efficient API.
Key features include:
- Query optimization with `select_related` and `prefetch_related`.
- Advanced filtering, searching, and ordering capabilities.
- Custom actions for specific business logic (e.g., resolving alerts).
- Automated field population (e.g., `created_by` user).
"""
from django.utils import timezone
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import filters, mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from utils.permissions import IsAdminOrManagerWrite, IsPharmacyStaffWrite

from .models import (
    BatchInfo,
    Category,
    InventoryCount,
    InventoryItem,
    Medication,
    StockAlert,
    StockTransaction,
    StockTransfer,
)
from .serializers import (
    BatchInfoSerializer,
    CategorySerializer,
    InventoryCountSerializer,
    InventoryItemSerializer,
    MedicationSerializer,
    StockAlertSerializer,
    StockTransactionSerializer,
    StockTransferSerializer,
)
from .services import complete_transfer, reconcile_count, record_transaction


class CategoryViewSet(viewsets.ModelViewSet):
    """API endpoint for managing drug categories."""
    queryset = Category.objects.all().select_related('parent_category')
    serializer_class = CategorySerializer
    permission_classes = [IsAdminOrManagerWrite]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ['level', 'requires_special_handling']
    search_fields = ['name', 'code', 'description']
    ordering_fields = ['name', 'code', 'level']


class MedicationViewSet(viewsets.ModelViewSet):
    """API endpoint for managing medications."""
    queryset = Medication.objects.all().select_related('category')
    serializer_class = MedicationSerializer
    permission_classes = [IsAdminOrManagerWrite]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ['category', 'dosage_form', 'requires_prescription', 'is_active']
    search_fields = ['name', 'generic_name', 'brand_name', 'drug_code']
    ordering_fields = ['name', 'generic_name', 'created_at']


class InventoryItemViewSet(viewsets.ModelViewSet):
    """API endpoint for managing inventory items."""
    queryset = InventoryItem.objects.all().select_related('medication__category')
    serializer_class = InventoryItemSerializer
    permission_classes = [IsAdminOrManagerWrite]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ['status', 'storage_temp', 'medication__category']
    search_fields = ['medication__name', 'shelf_location']
    ordering_fields = ['medication__name', 'current_stock', 'last_counted']


class BatchInfoViewSet(viewsets.ModelViewSet):
    """API endpoint for managing medication batches."""
    queryset = BatchInfo.objects.all().select_related('inventory_item__medication', 'supplier')
    serializer_class = BatchInfoSerializer
    permission_classes = [IsPharmacyStaffWrite]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ['inventory_item', 'supplier', 'is_expired', 'is_recalled']
    search_fields = ['batch_number', 'lot_number', 'purchase_order']
    ordering_fields = ['expiry_date', 'received_date']


class StockTransactionViewSet(mixins.CreateModelMixin,
                              mixins.RetrieveModelMixin,
                              mixins.ListModelMixin,
                              viewsets.GenericViewSet):
    """API endpoint for recording and auditing stock transactions (append-only)."""
    queryset = StockTransaction.objects.all().select_related(
        'inventory_item__medication', 'batch_info', 'created_by'
    )
    serializer_class = StockTransactionSerializer
    permission_classes = [IsPharmacyStaffWrite]
    filter_backends = [DjangoFilterBackend, filters.OrderingFilter]
    filterset_fields = ['transaction_type', 'inventory_item', 'created_by']
    ordering_fields = ['created_at']
    ordering = ['-created_at']

    def perform_create(self, serializer):
        """Record a stock transaction and update stock levels atomically."""
        data = serializer.validated_data
        serializer.instance = record_transaction(
            inventory_item=data['inventory_item'],
            batch_info=data.get('batch_info'),
            transaction_type=data['transaction_type'],
            quantity=data['quantity'],
            reference_number=data.get('reference_number', ''),
            notes=data.get('notes', ''),
            created_by=self.request.user,
        )


class StockAlertViewSet(viewsets.ModelViewSet):
    """API endpoint for managing stock alerts."""
    queryset = StockAlert.objects.all().select_related(
        'inventory_item__medication', 'batch_info', 'resolved_by'
    )
    serializer_class = StockAlertSerializer
    permission_classes = [IsPharmacyStaffWrite]
    filter_backends = [DjangoFilterBackend, filters.OrderingFilter]
    filterset_fields = ['alert_type', 'priority', 'is_active', 'is_resolved']
    ordering_fields = ['created_at', 'priority']
    ordering = ['-created_at']

    @action(detail=True, methods=['post'])
    def resolve(self, request, pk=None):
        """Mark an alert as resolved."""
        alert = self.get_object()
        if alert.is_resolved:
            return Response({'status': 'Alert already resolved'}, status=status.HTTP_400_BAD_REQUEST)
        
        alert.is_resolved = True
        alert.is_active = False
        alert.resolved_by = request.user
        alert.resolved_at = timezone.now()
        alert.resolution_notes = request.data.get('notes', 'Resolved via API.')
        alert.save()
        
        serializer = self.get_serializer(alert)
        return Response(serializer.data)


class StockTransferViewSet(viewsets.ModelViewSet):
    """API endpoint for managing stock transfers."""
    queryset = StockTransfer.objects.all().select_related('inventory_item__medication', 'batch_info')
    serializer_class = StockTransferSerializer
    permission_classes = [IsPharmacyStaffWrite]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ['status', 'from_location', 'to_location']
    search_fields = ['inventory_item__medication__name', 'notes']
    ordering_fields = ['transfer_date']
    ordering = ['-transfer_date']

    @action(detail=True, methods=['post'])
    def complete(self, request, pk=None):
        """Mark a stock transfer as completed and log a TRANSFER transaction."""
        transfer = complete_transfer(transfer=self.get_object(), completed_by=request.user)
        return Response(self.get_serializer(transfer).data)


class InventoryCountViewSet(viewsets.ModelViewSet):
    """API endpoint for managing physical inventory counts."""
    queryset = InventoryCount.objects.all().select_related('inventory_item__medication', 'counted_by')
    serializer_class = InventoryCountSerializer
    permission_classes = [IsPharmacyStaffWrite]
    filter_backends = [DjangoFilterBackend, filters.OrderingFilter]
    filterset_fields = ['status', 'inventory_item']
    ordering_fields = ['count_date']
    ordering = ['-count_date']

    def perform_create(self, serializer):
        """Record a physical inventory count and reconcile any discrepancy."""
        data = serializer.validated_data
        serializer.instance = reconcile_count(
            inventory_item=data['inventory_item'],
            actual_quantity=data['actual_quantity'],
            counted_by=self.request.user,
            notes=data.get('notes', ''),
        )
