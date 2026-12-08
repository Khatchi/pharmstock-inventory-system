"""Transactional inventory service layer for stock movements, transfers, and counts."""
from django.db import transaction
from django.db.models import F
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from .models import BatchInfo, InventoryCount, InventoryItem, StockTransaction, StockTransfer

ADDITIVE_TYPES = ('IN', 'RETURN')
SUBTRACTIVE_TYPES = ('OUT', 'EXPIRED', 'DAMAGED')
COMPLETABLE_TRANSFER_STATUSES = ('PENDING', 'IN_TRANSIT')


def _validate_batch_for_outbound(batch):
    """Reject outbound dispensing from expired or recalled batches."""
    if batch.is_expired or batch.expiry_date < timezone.now().date():
        raise ValidationError({'batch_info': 'Cannot dispense from an expired batch.'})
    if batch.is_recalled:
        raise ValidationError({'batch_info': 'Cannot dispense from a recalled batch.'})


def _lock_item_and_batch(inventory_item, batch_info=None):
    """Lock InventoryItem and optional BatchInfo rows inside an active atomic block."""
    item = InventoryItem.objects.select_for_update().get(pk=inventory_item.pk)
    batch = None
    if batch_info is not None:
        batch = BatchInfo.objects.select_for_update().get(pk=batch_info.pk)
        if batch.inventory_item_id != item.pk:
            raise ValidationError({'batch_info': 'Batch does not belong to this inventory item.'})
    return item, batch


def record_transaction(
    *,
    inventory_item,
    transaction_type,
    quantity,
    created_by,
    batch_info=None,
    reference_number='',
    notes='',
):
    """
    Atomically validate and record a StockTransaction while updating
    InventoryItem.current_stock and BatchInfo.current_quantity.
    """
    if quantity is None:
        raise ValidationError({'quantity': 'Quantity is required.'})
    if transaction_type == 'ADJUST':
        if quantity < 0:
            raise ValidationError({'quantity': 'Adjusted stock quantity cannot be negative.'})
    elif quantity <= 0:
        raise ValidationError({'quantity': 'Quantity must be positive.'})

    with transaction.atomic():
        item, batch = _lock_item_and_batch(inventory_item, batch_info)

        if transaction_type in ADDITIVE_TYPES:
            item.current_stock = F('current_stock') + quantity
            item.save(update_fields=['current_stock'])
            item.refresh_from_db(fields=['current_stock'])
            if batch is not None:
                batch.current_quantity = F('current_quantity') + quantity
                batch.save(update_fields=['current_quantity'])
                batch.refresh_from_db(fields=['current_quantity'])
            recorded_qty = quantity

        elif transaction_type in SUBTRACTIVE_TYPES:
            if transaction_type == 'OUT' and batch is not None:
                _validate_batch_for_outbound(batch)
            if item.current_stock < quantity:
                raise ValidationError({'quantity': 'Insufficient inventory stock for this operation.'})
            if batch is not None and batch.current_quantity < quantity:
                raise ValidationError({'quantity': 'Insufficient batch quantity for this operation.'})

            item.current_stock = F('current_stock') - quantity
            item.save(update_fields=['current_stock'])
            item.refresh_from_db(fields=['current_stock'])
            if batch is not None:
                batch.current_quantity = F('current_quantity') - quantity
                batch.save(update_fields=['current_quantity'])
                batch.refresh_from_db(fields=['current_quantity'])
            recorded_qty = quantity

        elif transaction_type == 'ADJUST':
            if batch is not None:
                diff = quantity - batch.current_quantity
                if diff == 0:
                    raise ValidationError({'quantity': 'Adjustment quantity matches current batch quantity.'})
                if item.current_stock + diff < 0:
                    raise ValidationError({'quantity': 'Adjustment would result in negative inventory stock.'})
                batch.current_quantity = quantity
                batch.save(update_fields=['current_quantity'])
                item.current_stock = F('current_stock') + diff
                item.save(update_fields=['current_stock'])
                item.refresh_from_db(fields=['current_stock'])
            else:
                diff = quantity - item.current_stock
                if diff == 0:
                    raise ValidationError({'quantity': 'Adjustment quantity matches current stock.'})
                item.current_stock = quantity
                item.save(update_fields=['current_stock'])
            recorded_qty = abs(diff)

        elif transaction_type == 'TRANSFER':
            if item.current_stock < quantity:
                raise ValidationError({'quantity': 'Insufficient inventory stock for transfer.'})
            if batch is not None:
                _validate_batch_for_outbound(batch)
                if batch.current_quantity < quantity:
                    raise ValidationError({'quantity': 'Insufficient batch quantity for transfer.'})
            recorded_qty = quantity

        else:
            raise ValidationError({'transaction_type': f'Unsupported transaction type: {transaction_type}'})

        return StockTransaction.objects.create(
            inventory_item=item,
            batch_info=batch,
            transaction_type=transaction_type,
            quantity=recorded_qty,
            reference_number=reference_number,
            notes=notes,
            created_by=created_by,
        )


def complete_transfer(*, transfer, completed_by):
    """
    Atomically complete a PENDING or IN_TRANSIT StockTransfer and log a
    matching TRANSFER StockTransaction.
    """
    with transaction.atomic():
        locked_transfer = StockTransfer.objects.select_for_update().get(pk=transfer.pk)
        if locked_transfer.status not in COMPLETABLE_TRANSFER_STATUSES:
            raise ValidationError(
                {'status': f'Cannot complete a transfer with status {locked_transfer.status}.'}
            )

        item, batch = _lock_item_and_batch(
            locked_transfer.inventory_item, locked_transfer.batch_info
        )
        if item.current_stock < locked_transfer.quantity:
            raise ValidationError({'quantity': 'Insufficient inventory stock to complete transfer.'})
        if batch is not None:
            _validate_batch_for_outbound(batch)
            if batch.current_quantity < locked_transfer.quantity:
                raise ValidationError({'quantity': 'Insufficient batch quantity to complete transfer.'})

        locked_transfer.status = 'COMPLETED'
        locked_transfer.completed_date = timezone.now()
        locked_transfer.save(update_fields=['status', 'completed_date'])

        StockTransaction.objects.create(
            inventory_item=item,
            batch_info=batch,
            transaction_type='TRANSFER',
            quantity=locked_transfer.quantity,
            reference_number=str(locked_transfer.transfer_id),
            notes=f'Transfer from {locked_transfer.from_location} to {locked_transfer.to_location}',
            created_by=completed_by,
        )
        return locked_transfer


def reconcile_count(*, inventory_item, actual_quantity, counted_by, notes=''):
    """
    Atomically record an InventoryCount, update InventoryItem.last_counted,
    and adjust stock via an ADJUST StockTransaction if a discrepancy exists.
    """
    if actual_quantity is None or actual_quantity < 0:
        raise ValidationError({'actual_quantity': 'Actual quantity cannot be negative.'})

    with transaction.atomic():
        item = InventoryItem.objects.select_for_update().get(pk=inventory_item.pk)
        expected = item.current_stock
        diff = actual_quantity - expected
        count_status = 'COMPLETED' if diff == 0 else 'DISCREPANCY'

        count = InventoryCount.objects.create(
            inventory_item=item,
            counted_by=counted_by,
            expected_quantity=expected,
            actual_quantity=actual_quantity,
            status=count_status,
            notes=notes,
        )

        item.last_counted = timezone.now()
        if diff != 0:
            item.current_stock = actual_quantity
            item.save(update_fields=['current_stock', 'last_counted'])
            StockTransaction.objects.create(
                inventory_item=item,
                transaction_type='ADJUST',
                quantity=abs(diff),
                reference_number=str(count.count_id),
                notes=notes or 'Physical inventory count reconciliation',
                created_by=counted_by,
            )
        else:
            item.save(update_fields=['last_counted'])

        return count
