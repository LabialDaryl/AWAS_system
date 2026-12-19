"""Phase 3: monthly billing from a spreadsheet, the daily job, and customer notices."""
import io
from datetime import date, timedelta
from decimal import Decimal
from unittest import mock

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from openpyxl import Workbook, load_workbook

from core.models import Notification
from payments.models import Payment, PaymentProof
from . import batches
from .models import Bill, BillingBatch

User = get_user_model()
MONTH = date(2026, 12, 1)
XLSX = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'


def make_customer(username, meter, purok=1, **extra):
    return User.objects.create_user(
        username=username, email=f'{username}@example.com', password='pw-12345', user_type='customer',
        first_name=username.title(), last_name='Reyes', water_meter_id=meter, purok_number=purok,
        phone_number='09171234567', is_membership_approved=True, **extra)


def sheet_file(rows, name='readings.xlsx'):
    """An .xlsx upload with the standard headers and the given rows."""
    wb = Workbook()
    ws = wb.active
    ws.title = 'Readings'
    ws.append(batches.HEADERS)
    for row in rows:
        ws.append(row)
    out = io.BytesIO()
    wb.save(out)
    return SimpleUploadedFile(name, out.getvalue(), content_type=XLSX)


class BatchTestBase(TestCase):
    def setUp(self):
        self.staff = User.objects.create_user(username='staff', email='staff@example.com', password='pw-12345',
                                              user_type='staff', is_staff=True)
        self.ana = make_customer('ana', 'M-001')
        self.ben = make_customer('ben', 'M-002')
        self.cora = make_customer('cora', 'M-003', purok=2)
        # Ana has three earlier bills of 10 m³ each, last reading 130
        for i, month in enumerate([date(2026, 9, 1), date(2026, 10, 1), date(2026, 11, 1)]):
            Bill.objects.create(customer=self.ana, billing_month=month, due_date=month + timedelta(days=40),
                                disconnection_date=month + timedelta(days=47),
                                previous_reading=Decimal(100 + 10 * i), present_reading=Decimal(110 + 10 * i))

    def new_batch(self, purok=None):
        due, cut = batches.default_dates(MONTH)
        return BillingBatch.objects.create(billing_month=MONTH, due_date=due, disconnection_date=cut,
                                           purok_number=purok, created_by=self.staff)


class SheetTest(BatchTestBase):
    def test_sheet_lists_customers_to_bill_with_last_reading(self):
        suspended = make_customer('dan', 'M-004', is_suspended=True)
        wb = load_workbook(io.BytesIO(batches.build_sheet(MONTH)))
        rows = list(wb['Readings'].iter_rows(values_only=True))
        self.assertEqual(rows[0][:5], tuple(batches.HEADERS[:5]))
        meters = {r[0]: r for r in rows[1:]}
        self.assertEqual(set(meters), {'M-001', 'M-002', 'M-003'})   # not the suspended one
        self.assertNotIn(suspended.water_meter_id, meters)
        self.assertEqual(meters['M-001'][3], 130)                      # last reading
        self.assertIsNone(meters['M-001'][4])                          # to be filled in
        self.assertIn('How to fill in', wb.sheetnames)

    def test_sheet_for_one_purok_skips_already_billed(self):
        Bill.objects.create(customer=self.ben, billing_month=MONTH, due_date=MONTH + timedelta(days=40),
                            disconnection_date=MONTH + timedelta(days=47), present_reading=Decimal(5))
        wb = load_workbook(io.BytesIO(batches.build_sheet(MONTH, purok=1)))
        meters = [r[0] for r in wb['Readings'].iter_rows(min_row=2, values_only=True)]
        self.assertEqual(meters, ['M-001'])

    def test_default_dates(self):
        self.assertEqual(batches.default_dates(date(2026, 12, 1)), (date(2027, 1, 15), date(2027, 1, 22)))


class CheckSheetTest(BatchTestBase):
    def check(self, rows):
        batch = self.new_batch()
        batches.check_sheet(batch, sheet_file(rows))
        return {r.row_number: r for r in batch.rows.all()}

    def test_every_kind_of_row(self):
        Bill.objects.create(customer=self.cora, billing_month=MONTH, due_date=MONTH + timedelta(days=40),
                            disconnection_date=MONTH + timedelta(days=47), present_reading=Decimal(5))
        make_customer('eve', 'M-005')
        make_customer('fay', 'M-006')
        rows = self.check([
            ['M-001', 'Ana', 1, 130, 142, ''],      # 2: 12 m³, ok
            ['M-002', 'Ben', 1, None, 25, ''],      # 3: first bill: warn
            ['M-999', 'Who', 1, 0, 10, ''],         # 4: unknown meter
            ['M-001', 'Ana again', 1, 130, 150, ''],  # 5: duplicate
            ['M-003', 'Cora', 2, 0, 9, ''],         # 6: already billed this month
            ['M-005', 'Eve', 1, 0, None, ''],       # 7: no reading -> skip
            ['M-006', 'Fay', 1, 0, 'abc', ''],      # 8: not a number
            [None, None, None, None, None, None],   # empty row: ignored
        ])
        self.assertEqual(rows[2].status, 'ok')
        self.assertEqual(rows[2].consumption, Decimal(12))
        self.assertEqual(rows[2].amount, Decimal('180.00'))   # 150 + 2 x 15
        self.assertEqual(rows[3].status, 'warn')
        self.assertIn('First bill', rows[3].message)
        self.assertEqual(rows[4].status, 'error')
        self.assertIn('No customer has meter number M-999', rows[4].message)
        self.assertEqual(rows[5].status, 'error')
        self.assertIn('already on row 2', rows[5].message)
        self.assertEqual(rows[6].status, 'error')
        self.assertIn('Already has a bill for December 2026', rows[6].message)
        self.assertEqual(rows[7].status, 'skip')
        self.assertEqual(rows[8].status, 'error')
        self.assertIn('"abc" is not a number', rows[8].message)
        self.assertEqual(len(rows), 7)

    def test_lower_reading_is_an_error_and_high_use_a_warning(self):
        rows = self.check([['M-001', 'Ana', 1, 130, 120, '']])
        self.assertEqual(rows[2].status, 'error')
        self.assertIn('Lower than the last reading (130)', rows[2].message)
        rows = self.check([['M-001', 'Ana', 1, 130, 175, '']])   # 45 m³ vs usual 10
        self.assertEqual(rows[2].status, 'warn')
        self.assertIn('times the usual use', rows[2].message)

    def test_last_bill_reading_wins_over_the_sheet(self):
        rows = self.check([['M-001', 'Ana', 1, 125, 140, '']])
        self.assertEqual(rows[2].previous_reading, Decimal(130))
        self.assertEqual(rows[2].status, 'warn')
        self.assertIn('AWAS uses 130', rows[2].message)

    def test_csv_works_too(self):
        batch = self.new_batch()
        csv_file = SimpleUploadedFile('r.csv', "Meter number,Customer name,Purok,Last reading,This month's reading\n"
                                               "M-001,Ana,1,130,141\n".encode())
        batches.check_sheet(batch, csv_file)
        self.assertEqual(batch.rows.get().consumption, Decimal(11))

    def test_unreadable_files_are_explained(self):
        for upload, words in [
            (SimpleUploadedFile('r.pdf', b'%PDF'), 'Excel file (.xlsx) or a CSV'),
            (SimpleUploadedFile('r.xlsx', b'not a workbook'), 'could not be opened'),
            (SimpleUploadedFile('r.csv', b'Name,Amount\nAna,5\n'), 'needs the columns'),
        ]:
            with self.subTest(file=upload.name), self.assertRaisesMessage(batches.SheetError, words):
                batches.check_sheet(self.new_batch(), upload)


class BatchFlowTest(BatchTestBase):
    def setUp(self):
        super().setUp()
        self.client.login(username='staff', password='pw-12345')

    def upload(self, rows, **extra):
        data = {'billing_month': '2026-12', 'purok': '', 'sheet': sheet_file(rows), **extra}
        return self.client.post(reverse('billing:monthly_billing'), data)

    def test_pages_and_sheet_download(self):
        self.assertEqual(self.client.get(reverse('billing:monthly_billing')).status_code, 200)
        response = self.client.get(reverse('billing:download_reading_sheet'), {'billing_month': '2026-12', 'purok': '1'})
        self.assertEqual(response['Content-Type'], XLSX)
        self.assertIn('awas-readings-2026-12-purok-1.xlsx', response['Content-Disposition'])

    def test_customers_cannot_use_it(self):
        self.client.login(username='ana', password='pw-12345')
        self.assertEqual(self.client.get(reverse('billing:monthly_billing')).status_code, 403)

    def test_upload_review_create(self):
        response = self.upload([['M-001', 'Ana', 1, 130, 142, ''], ['M-002', 'Ben', 1, 0, 20, ''],
                                ['M-404', 'Nobody', 1, 0, 3, '']])
        batch = BillingBatch.objects.get()
        self.assertRedirects(response, reverse('billing:billing_batch', args=[batch.id]))
        self.assertEqual(Bill.objects.filter(billing_month=MONTH).count(), 0)   # nothing billed yet

        page = self.client.get(reverse('billing:billing_batch', args=[batch.id]))
        self.assertContains(page, 'Create 2 bills')
        self.assertContains(page, 'No customer has meter number M-404')
        self.assertContains(page, 'Cora Reyes')  # Cora (purok 2) is not in the sheet

        # Ben's row is a warning, so the box must be ticked
        self.client.post(reverse('billing:submit_billing_batch', args=[batch.id]))
        self.assertEqual(Bill.objects.filter(billing_month=MONTH).count(), 0)

        with mock.patch('core.sms._send_now') as sms, self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse('billing:submit_billing_batch', args=[batch.id]), {'checked_warnings': '1'})
        bills = Bill.objects.filter(billing_month=MONTH)
        self.assertEqual(bills.count(), 2)
        ana_bill = bills.get(customer=self.ana)
        self.assertEqual((ana_bill.previous_reading, ana_bill.total_amount, ana_bill.batch), (Decimal(130), Decimal('180.00'), batch))
        self.assertEqual(ana_bill.due_date, date(2027, 1, 15))
        batch.refresh_from_db()
        self.assertEqual(batch.status, 'submitted')

        # each customer told in the app, by SMS (no name) and by email
        self.assertEqual(Notification.objects.filter(verb='Your December 2026 water bill is ready').count(), 2)
        self.assertEqual(sms.call_count, 2)
        numbers, text = sms.call_args.args
        self.assertIn('P180.00', sms.call_args_list[0].args[1] + text)
        self.assertNotIn('Ana', sms.call_args_list[0].args[1])
        self.assertEqual(len(mail.outbox), 2)
        self.assertIn('AWAS: Your December 2026 water bill is ready', mail.outbox[0].subject)

        # submitting twice creates nothing more
        self.client.post(reverse('billing:submit_billing_batch', args=[batch.id]), {'checked_warnings': '1'})
        self.assertEqual(Bill.objects.filter(billing_month=MONTH).count(), 2)

    def test_bad_file_stays_on_the_page(self):
        response = self.client.post(reverse('billing:monthly_billing'), {
            'billing_month': '2026-12', 'sheet': SimpleUploadedFile('x.pdf', b'%PDF')})
        self.assertContains(response, 'Excel file (.xlsx) or a CSV')
        self.assertFalse(BillingBatch.objects.exists())

    def test_new_upload_replaces_the_old_draft(self):
        self.upload([['M-001', 'Ana', 1, 130, 142, '']])
        self.upload([['M-001', 'Ana', 1, 130, 141, '']])
        self.assertEqual(list(BillingBatch.objects.values_list('status', flat=True).order_by('id')),
                         ['discarded', 'draft'])


class UndoTest(BatchTestBase):
    def setUp(self):
        super().setUp()
        self.batch = self.new_batch()
        batches.check_sheet(self.batch, sheet_file([['M-001', 'Ana', 1, 130, 142, ''], ['M-002', 'Ben', 1, 0, 9, '']]))
        batches.submit_batch(self.batch, self.staff)
        self.batch.refresh_from_db()
        self.client.login(username='staff', password='pw-12345')

    def test_undo_removes_the_bills_and_tells_customers(self):
        # A payment page that was only opened does not block undo
        bill = Bill.objects.get(customer=self.ana, billing_month=MONTH)
        Payment.objects.create(bill=bill, customer=self.ana, amount=bill.total_amount,
                               payment_status='pending', payment_method='gcash')
        with mock.patch('core.sms._send_now'), self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse('billing:undo_billing_batch', args=[self.batch.id]))
        self.assertFalse(Bill.objects.filter(billing_month=MONTH).exists())
        self.batch.refresh_from_db()
        self.assertEqual(self.batch.status, 'undone')
        self.assertEqual(Notification.objects.filter(verb='Your December 2026 bill was cancelled').count(), 2)
        # The month can be billed again
        self.assertEqual(batches.not_yet_billed(MONTH, 1).count(), 2)

    def test_no_undo_once_someone_paid(self):
        bill = Bill.objects.get(customer=self.ana, billing_month=MONTH)
        Payment.objects.create(bill=bill, customer=self.ana, amount=Decimal('50'),
                               payment_status='completed', payment_method='walk_in')
        self.assertIn('already paid', self.batch.undo_blocker())
        self.client.post(reverse('billing:undo_billing_batch', args=[self.batch.id]))
        self.assertEqual(Bill.objects.filter(billing_month=MONTH).count(), 2)

    def test_no_undo_after_24_hours(self):
        BillingBatch.objects.filter(pk=self.batch.pk).update(submitted_at=timezone.now() - timedelta(hours=25))
        self.batch.refresh_from_db()
        self.assertIn('within 24 hours', self.batch.undo_blocker())


class DailyTasksTest(TestCase):
    def setUp(self):
        self.customer = make_customer('gia', 'M-100')
        today = timezone.localdate()
        def bill(month, due_in, cut_in):
            return Bill.objects.create(customer=self.customer, billing_month=month,
                                       due_date=today + timedelta(days=due_in),
                                       disconnection_date=today + timedelta(days=cut_in),
                                       present_reading=Decimal(5))
        self.late = bill(date(2025, 1, 1), -1, 6)        # past due
        self.soon = bill(date(2025, 2, 1), 3, 10)         # due in 3 days
        self.cut = bill(date(2025, 3, 1), -10, 1)         # disconnection tomorrow
        self.paid_soon = bill(date(2025, 4, 1), 2, 9)
        Bill.objects.filter(pk=self.late.pk).update(payment_status='unpaid', is_overdue=False)
        self.paid_soon.amount_paid = self.paid_soon.total_amount
        self.paid_soon.save()

    def run_job(self, *args):
        out = io.StringIO()
        with mock.patch('core.sms._send_now'), self.captureOnCommitCallbacks(execute=True):
            call_command('daily_tasks', *args, stdout=out)
        return out.getvalue()

    def test_marks_overdue_and_reminds_once(self):
        output = self.run_job()
        self.late.refresh_from_db()
        self.assertEqual(self.late.payment_status, 'overdue')
        self.assertIn('Bills marked overdue: 1', output)
        self.assertIn('Due-soon reminders sent: 1', output)        # not the paid one
        self.assertIn('Disconnection warnings sent: 1', output)
        self.assertTrue(Notification.objects.filter(recipient=self.customer, verb__startswith='Service may be disconnected').exists())
        # Second run the same day sends nothing again
        output = self.run_job()
        self.assertIn('Due-soon reminders sent: 0', output)
        self.assertIn('Disconnection warnings sent: 0', output)
        self.assertEqual(Notification.objects.filter(recipient=self.customer).count(), 2)

    def test_dry_run_changes_nothing(self):
        output = self.run_job('--dry-run')
        self.assertIn('Dry run', output)
        self.late.refresh_from_db()
        self.assertEqual(self.late.payment_status, 'unpaid')
        self.assertFalse(Notification.objects.exists())


class StaffPagesTest(BatchTestBase):
    def setUp(self):
        super().setUp()
        self.client.login(username='staff', password='pw-12345')

    def test_staff_home_lists_todays_work(self):
        bill = Bill.objects.filter(customer=self.ana).first()
        PaymentProof.objects.create(customer=self.ana, bill=bill, reference_number='1234567890123',
                                    screenshot=SimpleUploadedFile('p.gif', b'GIF89a', content_type='image/gif'))
        response = self.client.get(reverse('billing:staff_dashboard'))
        self.assertContains(response, "Today's work")
        self.assertContains(response, 'GCash receipts to check')
        labels = [t['label'] for t in response.context['waiting']]
        self.assertIn('GCash receipts to check', labels)
        self.assertEqual(response.context['totals']['customers'], 3)

    def test_guide_renders(self):
        self.assertContains(self.client.get(reverse('billing:staff_guide')), 'Bill a purok for the month')

    def test_receipt_check_warns_about_reused_reference(self):
        bills = list(Bill.objects.filter(customer=self.ana))
        gif = lambda: SimpleUploadedFile('p.gif', b'GIF89a', content_type='image/gif')
        PaymentProof.objects.create(customer=self.ana, bill=bills[0], reference_number='555', screenshot=gif(), status='verified')
        proof = PaymentProof.objects.create(customer=self.ana, bill=bills[1], reference_number='555', screenshot=gif())
        response = self.client.get(reverse('payments:verify_payment_proof', args=[proof.id]))
        self.assertContains(response, 'This reference number was used before')
        self.assertNotContains(response, 'checked required')   # no decision is pre-selected
