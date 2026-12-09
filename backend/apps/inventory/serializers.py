"""
Serializers for the inventory app.

This module defines serializers for the inventory models, following DRF best
practices for handling nested and relational data. It provides both detailed
and minimal serializers to optimize data representation for read and write
operations, preventing issues like circular dependencies and oversized payloads.
"""
from rest_framework import serializers

from apps.suppliers.models import Supplier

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

# --- Minimal Serializers for Nested Representations ---

class MedicationMinimalSerializer(serializers.ModelSerializer):
    """Minimal serializer for nested Medication representation."""
    class Meta:
        model = Medication
        fields = ('medication_id', 'name', 'strength', 'drug_code')


class InventoryItemMinimalSerializer(serializers.ModelSerializer):
    """Minimal serializer for nested InventoryItem representation."""
    medication = MedicationMinimalSerializer(read_only=True)

    class Meta:
        model = InventoryItem
        fields = ('inventory_item_id', 'medication', 'shelf_location', 'current_stock')


class BatchInfoMinimalSerializer(serializers.ModelSerializer):
    """Minimal serializer for nested BatchInfo representation."""
    class Meta:
        model = BatchInfo
        fields = ('id', 'batch_number', 'lot_number', 'expiry_date')


# --- Main Serializers ---

class CategorySerializer(serializers.ModelSerializer):
    """Serializer for the Category model."""

    class Meta:
        """Meta options for the CategorySerializer."""
        model = Category
        fields = (
            'category_id', 'name', 'code', 'description', 'parent_category',
            'level', 'requires_special_handling', 'storage_requirements'
        )
        read_only_fields = ('category_id', 'level')

    def validate(self, attrs):
        """Reject self-parenting and cycles in category hierarchy."""
        parent = attrs.get('parent_category', getattr(self.instance, 'parent_category', None))
        if self.instance and parent is not None:
            if parent.pk == self.instance.pk:
                raise serializers.ValidationError({'parent_category': 'A category cannot be its own parent.'})
            visited = {self.instance.pk}
            cursor = parent
            while cursor is not None:
                if cursor.pk in visited:
                    raise serializers.ValidationError(
                        {'parent_category': 'Category hierarchy cannot contain cycles.'}
                    )
                visited.add(cursor.pk)
                cursor = cursor.parent_category
        return attrs


class MedicationSerializer(serializers.ModelSerializer):
    """Serializer for creating and retrieving Medication instances."""
    category = CategorySerializer(read_only=True)
    category_id = serializers.PrimaryKeyRelatedField(
        queryset=Category.objects.all(), source='category', write_only=True
    )

    class Meta:
        """Meta options for the MedicationSerializer."""
        model = Medication
        fields = (
            'medication_id', 'name', 'generic_name', 'brand_name', 'dosage_form',
            'strength', 'active_ingredient', 'drug_code', 'category', 'category_id',
            'requires_prescription', 'controlled_substance', 'is_active',
            'created_at', 'updated_at'
        )
        read_only_fields = ('medication_id', 'created_at', 'updated_at')


class InventoryItemSerializer(serializers.ModelSerializer):
    """Serializer for creating and retrieving InventoryItem instances."""
    medication = MedicationMinimalSerializer(read_only=True)
    medication_id = serializers.PrimaryKeyRelatedField(
        queryset=Medication.objects.all(), source='medication', write_only=True
    )
    stock_status = serializers.CharField(read_only=True)

    class Meta:
        """Meta options for the InventoryItemSerializer."""
        model = InventoryItem
        fields = (
            'inventory_item_id', 'medication', 'medication_id',
            'current_stock', 'minimum_threshold', 'maximum_capacity',
            'reorder_point', 'reorder_quantity', 'shelf_location',
            'storage_temp', 'status', 'last_counted',
            'unit_cost', 'selling_price', 'stock_status',
        )
        read_only_fields = (
            'inventory_item_id', 'current_stock', 'last_counted', 'stock_status',
        )

    def validate(self, attrs):
        """Mirror InventoryItem DB CheckConstraints for thresholds, capacity, and pricing."""
        min_threshold = attrs.get(
            'minimum_threshold', getattr(self.instance, 'minimum_threshold', None)
        )
        reorder_point = attrs.get(
            'reorder_point', getattr(self.instance, 'reorder_point', None)
        )
        max_capacity = attrs.get(
            'maximum_capacity', getattr(self.instance, 'maximum_capacity', None)
        )
        reorder_qty = attrs.get(
            'reorder_quantity', getattr(self.instance, 'reorder_quantity', None)
        )
        unit_cost = attrs.get(
            'unit_cost', getattr(self.instance, 'unit_cost', None)
        )
        selling_price = attrs.get(
            'selling_price', getattr(self.instance, 'selling_price', None)
        )

        errors = {}
        if max_capacity is not None and max_capacity < 1:
            errors['maximum_capacity'] = 'Maximum capacity must be at least 1.'
        if reorder_qty is not None and reorder_qty < 1:
            errors['reorder_quantity'] = 'Reorder quantity must be at least 1.'
        if unit_cost is not None and unit_cost < 0:
            errors['unit_cost'] = 'Unit cost cannot be negative.'
        if selling_price is not None and selling_price < 0:
            errors['selling_price'] = 'Selling price cannot be negative.'
        if min_threshold is not None and max_capacity is not None and min_threshold > max_capacity:
            errors['minimum_threshold'] = 'Minimum threshold cannot exceed maximum capacity.'
        if reorder_point is not None:
            if min_threshold is not None and reorder_point < min_threshold:
                errors['reorder_point'] = 'Reorder point must be greater than or equal to minimum threshold.'
            elif max_capacity is not None and reorder_point > max_capacity:
                errors['reorder_point'] = 'Reorder point cannot exceed maximum capacity.'

        if errors:
            raise serializers.ValidationError(errors)
        return attrs


class BatchInfoSerializer(serializers.ModelSerializer):
    """Serializer for creating and retrieving BatchInfo instances."""
    inventory_item = InventoryItemMinimalSerializer(read_only=True)
    inventory_item_id = serializers.PrimaryKeyRelatedField(
        queryset=InventoryItem.objects.all(), source='inventory_item', write_only=True
    )
    supplier_id = serializers.PrimaryKeyRelatedField(
        queryset=Supplier.objects.all(), source='supplier', write_only=True
    )
    supplier_name = serializers.CharField(source='supplier.name', read_only=True)

    class Meta:
        """Meta options for the BatchInfoSerializer."""
        model = BatchInfo
        fields = (
            'id', 'inventory_item', 'inventory_item_id', 'batch_number', 'lot_number',
            'manufacture_date', 'expiry_date', 'received_date', 'received_quantity',
            'current_quantity', 'supplier_id', 'supplier_name', 'purchase_order',
            'is_expired', 'is_recalled', 'recall_reason'
        )
        read_only_fields = ('id', 'received_date', 'current_quantity', 'is_expired')

    def validate(self, attrs):
        """Validate batch expiry_date > manufacture_date and current_quantity <= received_quantity."""
        manufacture_date = attrs.get(
            'manufacture_date', getattr(self.instance, 'manufacture_date', None)
        )
        expiry_date = attrs.get(
            'expiry_date', getattr(self.instance, 'expiry_date', None)
        )
        received_quantity = attrs.get(
            'received_quantity', getattr(self.instance, 'received_quantity', None)
        )
        current_quantity = attrs.get(
            'current_quantity', getattr(self.instance, 'current_quantity', 0)
        )

        errors = {}
        if manufacture_date and expiry_date and expiry_date <= manufacture_date:
            errors['expiry_date'] = 'Expiry date must be after manufacture date.'
        if (
            received_quantity is not None
            and current_quantity is not None
            and current_quantity > received_quantity
        ):
            errors['current_quantity'] = 'Current quantity cannot exceed received quantity.'
        if errors:
            raise serializers.ValidationError(errors)
        return attrs

    def create(self, validated_data):
        """Initialize new batches with zero current_quantity; stock enters via IN transactions."""
        validated_data['current_quantity'] = 0
        return super().create(validated_data)


class StockTransactionSerializer(serializers.ModelSerializer):
    """Serializer for the StockTransaction model."""
    inventory_item = InventoryItemMinimalSerializer(read_only=True)
    inventory_item_id = serializers.PrimaryKeyRelatedField(
        queryset=InventoryItem.objects.all(), source='inventory_item', write_only=True
    )
    batch_info = BatchInfoMinimalSerializer(read_only=True, required=False)
    batch_info_id = serializers.PrimaryKeyRelatedField(
        queryset=BatchInfo.objects.all(), source='batch_info',
        write_only=True, required=False, allow_null=True
    )
    created_by = serializers.StringRelatedField(read_only=True)

    class Meta:
        """Meta options for the StockTransactionSerializer."""
        model = StockTransaction
        fields = (
            'id', 'inventory_item', 'inventory_item_id',
            'batch_info', 'batch_info_id', 'transaction_type',
            'quantity', 'reference_number', 'notes',
            'created_by', 'created_at',
        )
        read_only_fields = ('id', 'created_at', 'created_by')


class StockAlertSerializer(serializers.ModelSerializer):
    """Serializer for the StockAlert model."""
    inventory_item = InventoryItemMinimalSerializer(read_only=True)
    inventory_item_id = serializers.PrimaryKeyRelatedField(
        queryset=InventoryItem.objects.all(), source='inventory_item', write_only=True
    )
    batch_info = BatchInfoMinimalSerializer(read_only=True, required=False)
    batch_info_id = serializers.PrimaryKeyRelatedField(
        queryset=BatchInfo.objects.all(), source='batch_info',
        write_only=True, required=False, allow_null=True
    )
    resolved_by = serializers.StringRelatedField(read_only=True)

    class Meta:
        """Meta options for the StockAlertSerializer."""
        model = StockAlert
        fields = '__all__'
        read_only_fields = ('id', 'created_at', 'resolved_at', 'resolved_by')


class StockTransferSerializer(serializers.ModelSerializer):
    """Serializer for the StockTransfer model."""
    inventory_item = InventoryItemMinimalSerializer(read_only=True)
    inventory_item_id = serializers.PrimaryKeyRelatedField(
        queryset=InventoryItem.objects.all(), source='inventory_item', write_only=True
    )
    batch_info = BatchInfoMinimalSerializer(read_only=True, required=False)
    batch_info_id = serializers.PrimaryKeyRelatedField(
        queryset=BatchInfo.objects.all(), source='batch_info',
        write_only=True, required=False, allow_null=True
    )

    class Meta:
        """Meta options for the StockTransferSerializer."""
        model = StockTransfer
        fields = (
            'transfer_id', 'from_location', 'to_location',
            'inventory_item', 'inventory_item_id',
            'batch_info', 'batch_info_id', 'quantity',
            'status', 'transfer_date', 'completed_date', 'notes',
        )
        read_only_fields = ('transfer_id', 'status', 'transfer_date', 'completed_date')


class InventoryCountSerializer(serializers.ModelSerializer):
    """Serializer for the InventoryCount model."""
    inventory_item = InventoryItemMinimalSerializer(read_only=True)
    inventory_item_id = serializers.PrimaryKeyRelatedField(
        queryset=InventoryItem.objects.all(), source='inventory_item', write_only=True
    )
    counted_by = serializers.StringRelatedField(read_only=True)
    discrepancy = serializers.IntegerField(read_only=True)

    class Meta:
        """Meta options for the InventoryCountSerializer."""
        model = InventoryCount
        fields = (
            'count_id', 'inventory_item', 'inventory_item_id', 'counted_by',
            'expected_quantity', 'actual_quantity', 'discrepancy',
            'count_date', 'status', 'notes',
        )
        read_only_fields = (
            'count_id', 'count_date', 'expected_quantity',
            'status', 'discrepancy', 'counted_by',
        )