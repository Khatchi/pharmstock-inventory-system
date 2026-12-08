"""Management command to sync BatchInfo.is_expired for past-expiry batches."""
from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.inventory.models import BatchInfo


class Command(BaseCommand):
    help = 'Mark batches whose expiry_date has passed as is_expired=True.'

    def handle(self, *args, **options):
        today = timezone.now().date()
        updated = BatchInfo.objects.filter(
            expiry_date__lt=today,
            is_expired=False,
        ).update(is_expired=True)
        self.stdout.write(self.style.SUCCESS(f'Marked {updated} batch(es) as expired.'))
