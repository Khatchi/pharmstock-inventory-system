"""Synchronous CSV report generation service."""
import csv
import io
import logging
import time
from datetime import timedelta

from django.core.files.base import ContentFile
from django.db.models import F

from apps.inventory.models import BatchInfo, InventoryItem, StockTransaction

logger = logging.getLogger(__name__)


class UnsupportedReportError(ValueError):
    """Raised when a requested report type or format is not supported."""


CSV_FORMULA_PREFIXES = ('=', '+', '-', '@')


def _sanitize_csv_cell(value):
    """Prefix string values that could trigger spreadsheet formula execution."""
    if isinstance(value, str) and value.startswith(CSV_FORMULA_PREFIXES):
        return f"'{value}"
    return value


def _build_inventory_level_rows():
    yield [
        'Medication', 'Drug Code', 'Current Stock', 'Minimum Threshold',
        'Reorder Point', 'Maximum Capacity', 'Stock Status', 'Shelf Location',
    ]
    items = InventoryItem.objects.select_related('medication').order_by('medication__name')
    for item in items:
        yield [
            item.medication.name,
            item.medication.drug_code,
            item.current_stock,
            item.minimum_threshold,
            item.reorder_point,
            item.maximum_capacity,
            item.stock_status,
            item.shelf_location,
        ]


def _build_low_stock_rows():
    yield [
        'Medication', 'Drug Code', 'Current Stock', 'Reorder Point',
        'Reorder Quantity', 'Stock Status', 'Shelf Location',
    ]
    items = (
        InventoryItem.objects.select_related('medication')
        .filter(current_stock__lte=F('reorder_point'))
        .order_by('current_stock', 'medication__name')
    )
    for item in items:
        yield [
            item.medication.name,
            item.medication.drug_code,
            item.current_stock,
            item.reorder_point,
            item.reorder_quantity,
            item.stock_status,
            item.shelf_location,
        ]


def _build_expiration_rows(report):
    yield [
        'Batch Number', 'Medication', 'Expiry Date',
        'Current Quantity', 'Is Expired', 'Supplier',
    ]
    batches = (
        BatchInfo.objects.select_related('inventory_item__medication', 'supplier')
        .filter(current_quantity__gt=0, expiry_date__lte=report.end_date)
        .order_by('expiry_date')
    )
    for batch in batches:
        yield [
            batch.batch_number,
            batch.inventory_item.medication.name,
            batch.expiry_date.isoformat(),
            batch.current_quantity,
            batch.is_expired,
            batch.supplier.name,
        ]


def _build_transaction_history_rows(report):
    yield [
        'Created At', 'Transaction Type', 'Medication',
        'Batch Number', 'Quantity', 'Reference Number', 'Created By',
    ]
    txs = (
        StockTransaction.objects.select_related(
            'inventory_item__medication', 'batch_info', 'created_by'
        )
        .filter(created_at__date__range=(report.start_date, report.end_date))
        .order_by('created_at')
    )
    for tx in txs:
        yield [
            tx.created_at.isoformat(),
            tx.transaction_type,
            tx.inventory_item.medication.name,
            tx.batch_info.batch_number if tx.batch_info else '',
            tx.quantity,
            tx.reference_number,
            tx.created_by.email,
        ]


REPORT_BUILDERS = {
    'INVENTORY_LEVEL': lambda report: _build_inventory_level_rows(),
    'LOW_STOCK': lambda report: _build_low_stock_rows(),
    'EXPIRATION': _build_expiration_rows,
    'TRANSACTION_HISTORY': _build_transaction_history_rows,
}


def generate_report(report):
    """
    Generate a CSV report synchronously, transitioning status from PENDING
    to PROCESSING -> COMPLETED, or FAILED on error.
    """
    start_time = time.monotonic()
    report.status = 'PROCESSING'
    report.save(update_fields=['status'])

    try:
        if report.file_format != 'CSV':
            raise UnsupportedReportError('Only CSV format is currently supported.')
        builder = REPORT_BUILDERS.get(report.report_type)
        if builder is None:
            raise UnsupportedReportError(f'Report type {report.report_type} is not supported.')

        buffer = io.StringIO()
        writer = csv.writer(buffer)
        for row in builder(report):
            writer.writerow([_sanitize_csv_cell(cell) for cell in row])

        csv_bytes = buffer.getvalue().encode('utf-8')
        filename = f'{report.report_type.lower()}_{report.report_id}.csv'
        report.report_file.save(filename, ContentFile(csv_bytes), save=False)
        report.file_size = len(csv_bytes)
        report.execution_time = timedelta(seconds=time.monotonic() - start_time)
        report.status = 'COMPLETED'
        report.error_message = ''
        report.save()
        return report

    except UnsupportedReportError as exc:
        report.status = 'FAILED'
        report.execution_time = timedelta(seconds=time.monotonic() - start_time)
        report.error_message = str(exc)
        report.save(update_fields=['status', 'execution_time', 'error_message'])
        return report

    except Exception:
        logger.exception('Report generation failed for report_id=%s', report.report_id)
        report.status = 'FAILED'
        report.execution_time = timedelta(seconds=time.monotonic() - start_time)
        report.error_message = 'Report generation failed.'
        report.save(update_fields=['status', 'execution_time', 'error_message'])
        return report
