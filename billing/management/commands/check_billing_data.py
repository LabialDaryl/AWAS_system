"""
Check that bills, payments, statuses and payment types agree, and fix what is safe.

    python manage.py check_billing_data          # report only, changes nothing
    python manage.py check_billing_data --fix    # also repair the safe problems

Fixed with --fix:
  * bill paid amount, balance, status and overdue flag (recalculated from payments)
  * payment status that is impossible for its type (e.g. a walk-in "processing")
  * open payments left on bills that are already paid (cancelled)
  * extra open payments on one bill (older ones cancelled, newest kept)
  * open PayPal/PayMaya payments (not offered, cancelled)
Never fixed automatically, only reported:
  * a payment whose payer is not the bill owner (money must not be moved silently)

Run it daily (with --fix) so overdue statuses change on the due date.
Every payment change gets a PaymentHistory entry.
"""
from collections import defaultdict

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from billing.models import Bill
from payments.models import Payment, PaymentHistory
from payments.services import paid_total_for_bill, recalculate_bill_paid

OPEN = ('pending', 'processing', 'pending_verification')
NOT_OFFERED = ('paypal', 'paymaya')


class Command(BaseCommand):
    help = 'Check (and with --fix, repair) bills, payments, statuses and payment types.'

    def add_arguments(self, parser):
        parser.add_argument('--fix', action='store_true', help='Repair the safe problems.')

    def handle(self, *args, fix=False, **options):
        self.fix = fix
        self.found = 0
        self.fixed = 0
        today = timezone.localdate()

        with transaction.atomic():
            self.check_payment_owners()
            self.check_payment_types()
            self.check_open_payments()
            self.check_bills(today)

        verb = 'Fixed' if fix else 'Would fix (run with --fix)'
        self.stdout.write('')
        self.stdout.write(f'Problems found: {self.found}. {verb}: {self.fixed if fix else self.fixable}.')
        if self.found and not fix:
            self.stdout.write('Nothing was changed.')

    # ---------------------------------------------------------------- helpers
    fixable = 0

    def problem(self, text, can_fix=True):
        self.found += 1
        if can_fix:
            self.fixable += 1
        self.stdout.write(('  FIX  ' if can_fix else '  CHECK ') + text)

    def set_payment_status(self, payment, status, note):
        if not self.fix:
            return
        payment.payment_status = status
        payment.notes = (payment.notes + '\n' if payment.notes else '') + note
        payment.save()
        PaymentHistory.objects.create(payment=payment, status=status, notes=note, changed_by=None)
        self.fixed += 1

    # ----------------------------------------------------------------- checks
    def check_payment_owners(self):
        self.stdout.write('Payments made on another customer\'s bill:')
        for p in Payment.objects.select_related('customer', 'bill__customer').exclude(
                payment_status__in=['cancelled', 'failed']):
            if p.customer_id != p.bill.customer_id:
                self.problem(
                    f'payment #{p.pk} {p.reference_number} ({p.get_payment_method_display()}, '
                    f'{p.get_payment_status_display()}, PHP {p.amount}) was paid by "{p.customer.username}" '
                    f'but bill #{p.bill_id} belongs to "{p.bill.customer.username}". '
                    f'Decide in the admin: move it to the payer\'s own bill, or refund it.',
                    can_fix=False)

    def check_payment_types(self):
        self.stdout.write('Payment status that does not fit the payment type:')
        for method, allowed in Payment.ALLOWED_STATUSES_BY_METHOD.items():
            for p in Payment.objects.filter(payment_method=method).exclude(payment_status__in=allowed):
                new = 'pending_verification' if method == 'bank_transfer' else 'pending'
                self.problem(f'payment #{p.pk}: {p.get_payment_method_display()} cannot be '
                             f'"{p.get_payment_status_display()}" -> {new}')
                self.set_payment_status(p, new, f'Data check: status changed from {p.payment_status} '
                                                f'to {new} (not valid for {method}).')

    def check_open_payments(self):
        self.stdout.write('Open payments that should be closed:')
        handled = set()
        for p in Payment.objects.filter(payment_status__in=OPEN, payment_method__in=NOT_OFFERED):
            self.problem(f'payment #{p.pk}: {p.get_payment_method_display()} is not offered -> cancelled')
            self.set_payment_status(p, 'cancelled', 'Data check: payment type not offered, cancelled.')
            handled.add(p.pk)

        for p in Payment.objects.filter(payment_status__in=OPEN, bill__balance__lte=0).exclude(pk__in=handled):
            self.problem(f'payment #{p.pk}: still open but bill #{p.bill_id} is already paid -> cancelled')
            self.set_payment_status(p, 'cancelled', 'Data check: bill already paid, open payment cancelled.')
            handled.add(p.pk)

        by_bill = defaultdict(list)
        for p in Payment.objects.filter(payment_status__in=OPEN).exclude(pk__in=handled).order_by('-created_at'):
            by_bill[p.bill_id].append(p)
        for bill_id, payments in by_bill.items():
            for p in payments[1:]:  # keep the newest
                self.problem(f'payment #{p.pk}: duplicate open payment on bill #{bill_id} -> cancelled '
                             f'(keeping #{payments[0].pk})')
                self.set_payment_status(p, 'cancelled', 'Data check: duplicate open payment cancelled.')

    def check_bills(self, today):
        self.stdout.write('Bills whose paid amount, balance or status is wrong:')
        for bill in Bill.objects.select_related('customer').order_by('pk'):
            paid = paid_total_for_bill(bill.pk)
            balance = bill.total_amount - paid
            status = bill.expected_status(balance, paid, today)
            issues = []
            if bill.amount_paid != paid:
                issues.append(f'paid PHP {bill.amount_paid} -> {paid}')
            if bill.balance != balance:
                issues.append(f'balance PHP {bill.balance} -> {balance}')
            if bill.payment_status != status:
                issues.append(f'status {bill.payment_status} -> {status}')
            if bill.is_overdue != (status == 'overdue'):
                issues.append(f'overdue flag {bill.is_overdue} -> {status == "overdue"}')
            if issues:
                self.problem(f'bill #{bill.pk} ({bill.customer.username}, '
                             f'{bill.billing_month:%b %Y}): ' + '; '.join(issues))
                if self.fix:
                    recalculate_bill_paid(bill.pk)
                    self.fixed += 1
