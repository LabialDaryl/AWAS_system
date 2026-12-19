"""
Daily job: run once a day (for example 7 AM) by the server's scheduler.

1. Marks bills overdue once their due date has passed.
2. Reminds customers a few days before a bill is due (NOTIFICATION_DAYS_BEFORE_DUE).
3. Warns customers before the disconnection date (NOTIFICATION_DAYS_BEFORE_DISCONNECTION).

Each reminder is sent once per bill. Safe to run more than once a day.
    python manage.py daily_tasks            # do it
    python manage.py daily_tasks --dry-run  # only report what would happen
"""
from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from billing import notices
from billing.models import Bill


class Command(BaseCommand):
    help = 'Mark overdue bills and send due-soon and disconnection reminders.'

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true', help='Report only; change and send nothing.')

    def handle(self, *args, dry_run=False, **options):
        today = timezone.localdate()
        now = timezone.now()
        owing = Bill.objects.filter(balance__gt=0, customer__is_active=True).select_related('customer')

        # 1. Overdue: saving a bill recomputes its status from the due date and balance.
        late = list(owing.filter(due_date__lt=today).exclude(payment_status='overdue'))
        if not dry_run:
            for bill in late:
                bill.save()
        self.stdout.write(f'Bills marked overdue: {len(late)}')

        # 2. Due soon
        due_days = settings.NOTIFICATION_DAYS_BEFORE_DUE
        due_soon = list(owing.filter(due_date__gte=today, due_date__lte=today + timedelta(days=due_days),
                                     due_reminder_sent_at__isnull=True))
        for bill in due_soon:
            if not dry_run:
                with transaction.atomic():
                    notices.due_soon(bill)
                    Bill.objects.filter(pk=bill.pk).update(due_reminder_sent_at=now)
        self.stdout.write(f'Due-soon reminders sent: {len(due_soon)}')

        # 3. Disconnection warnings
        cut_days = settings.NOTIFICATION_DAYS_BEFORE_DISCONNECTION
        cut = list(owing.filter(disconnection_date__gte=today,
                                disconnection_date__lte=today + timedelta(days=cut_days),
                                disconnection_notice_sent_at__isnull=True))
        for bill in cut:
            if not dry_run:
                with transaction.atomic():
                    notices.disconnection_warning(bill)
                    Bill.objects.filter(pk=bill.pk).update(disconnection_notice_sent_at=now)
        self.stdout.write(f'Disconnection warnings sent: {len(cut)}')

        if dry_run:
            self.stdout.write(self.style.WARNING('Dry run: nothing was changed or sent.'))
