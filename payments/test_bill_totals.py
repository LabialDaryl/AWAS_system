"""
Tests for how payments change a bill's amount_paid.
Every path must count a payment exactly once.
"""
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from billing.models import Bill
from .models import Payment, PaymentProof
from .services import recalculate_bill_paid

User = get_user_model()


class BillTotalsTestBase(TestCase):
    def setUp(self):
        self.customer = User.objects.create_user(
            username='cust', email='cust@example.com', password='pw-12345', user_type='customer',
            first_name='Ana', last_name='Cruz')
        self.staff = User.objects.create_user(
            username='staff', email='staff@example.com', password='pw-12345', user_type='staff', is_staff=True)
        self.admin = User.objects.create_user(
            username='boss', email='boss@example.com', password='pw-12345', user_type='admin', is_superuser=True)
        today = timezone.now().date()
        # 20 m3 used -> 150 minimum + 10 x 15 = 300.00
        self.bill = Bill.objects.create(
            customer=self.customer, billing_month=today.replace(day=1),
            due_date=today + timezone.timedelta(days=10),
            disconnection_date=today + timezone.timedelta(days=15),
            previous_reading=Decimal('100'), present_reading=Decimal('120'))

    def refresh(self):
        self.bill.refresh_from_db()
        return self.bill

    def make_proof(self, ref='GC-0001'):
        image = SimpleUploadedFile('proof.gif', (
            b'GIF89a\x01\x00\x01\x00\x80\x00\x00\x00\x00\x00\xff\xff\xff!\xf9\x04'
            b'\x00\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01\x00;'),
            content_type='image/gif')
        return PaymentProof.objects.create(
            customer=self.customer, bill=self.bill, reference_number=ref, screenshot=image)


class BillMathTest(BillTotalsTestBase):
    def test_charge_above_minimum(self):
        self.assertEqual(self.bill.total_amount, Decimal('300.00'))
        self.assertEqual(self.bill.balance, Decimal('300.00'))
        self.assertEqual(self.bill.payment_status, 'unpaid')

    def test_charge_at_or_below_minimum(self):
        self.bill.present_reading = Decimal('105')
        self.bill.save()
        self.assertEqual(self.bill.total_amount, Decimal('150.00'))


class PaymentCountsOnceTest(BillTotalsTestBase):
    def test_pending_then_completed_counts_once(self):
        p = Payment.objects.create(bill=self.bill, customer=self.customer,
                                   amount=Decimal('300.00'), payment_method='gcash')
        self.assertEqual(self.refresh().amount_paid, Decimal('0'))
        p.payment_status = 'completed'
        p.save()
        p.save()  # saving again must not add it again
        bill = self.refresh()
        self.assertEqual(bill.amount_paid, Decimal('300.00'))
        self.assertEqual(bill.balance, Decimal('0'))
        self.assertEqual(bill.payment_status, 'paid')

    def test_partial_payments_add_up(self):
        for amount in ('100.00', '50.00'):
            Payment.objects.create(bill=self.bill, customer=self.customer, amount=Decimal(amount),
                                   payment_method='walk_in', payment_status='completed')
        bill = self.refresh()
        self.assertEqual(bill.amount_paid, Decimal('150.00'))
        self.assertEqual(bill.payment_status, 'partially_paid')

    def test_deleting_a_payment_reduces_the_total(self):
        p = Payment.objects.create(bill=self.bill, customer=self.customer, amount=Decimal('300.00'),
                                   payment_method='walk_in', payment_status='completed')
        p.delete()
        self.assertEqual(self.refresh().amount_paid, Decimal('0'))

    def test_partial_refund_keeps_the_rest(self):
        p = Payment.objects.create(bill=self.bill, customer=self.customer, amount=Decimal('300.00'),
                                   payment_method='walk_in', payment_status='completed')
        p.payment_status = 'refunded'
        p.refund_amount = Decimal('100.00')
        p.save()
        self.assertEqual(self.refresh().amount_paid, Decimal('200.00'))

    def test_recalculate_fixes_a_wrong_stored_total(self):
        Payment.objects.create(bill=self.bill, customer=self.customer, amount=Decimal('300.00'),
                               payment_method='walk_in', payment_status='completed')
        Bill.objects.filter(pk=self.bill.pk).update(amount_paid=Decimal('600.00'))
        recalculate_bill_paid(self.bill.pk)
        self.assertEqual(self.refresh().amount_paid, Decimal('300.00'))


class ProofVerificationTest(BillTotalsTestBase):
    def test_customer_flow_verify_proof_counts_once(self):
        # Opening the pay page creates a pending payment (normal customer flow)
        self.client.login(username='cust', password='pw-12345')
        self.client.get(reverse('payments:initiate_payment', args=[self.bill.id]))
        self.assertEqual(Payment.objects.filter(bill=self.bill).count(), 1)

        proof = self.make_proof()
        self.client.login(username='staff', password='pw-12345')
        response = self.client.post(
            reverse('payments:verify_payment_proof', args=[proof.id]),
            {'action': 'verified', 'reason': 'Matches GCash statement'})
        self.assertEqual(response.status_code, 302)

        bill = self.refresh()
        self.assertEqual(bill.amount_paid, Decimal('300.00'))
        self.assertEqual(bill.balance, Decimal('0'))
        self.assertEqual(bill.payment_status, 'paid')
        payments = Payment.objects.filter(bill=self.bill)
        self.assertEqual(payments.count(), 1)  # reused the pending one
        self.assertEqual(payments.get().payment_status, 'completed')

    def test_verify_after_partial_walk_in_pays_only_the_balance(self):
        Payment.objects.create(bill=self.bill, customer=self.customer, amount=Decimal('100.00'),
                               payment_method='walk_in', payment_status='completed')
        proof = self.make_proof()
        self.client.login(username='staff', password='pw-12345')
        self.client.post(reverse('payments:verify_payment_proof', args=[proof.id]),
                         {'action': 'verified', 'reason': 'ok'})
        self.assertEqual(self.refresh().amount_paid, Decimal('300.00'))

    def test_admin_override_reject_keeps_other_payments(self):
        Payment.objects.create(bill=self.bill, customer=self.customer, amount=Decimal('100.00'),
                               payment_method='walk_in', payment_status='completed')
        proof = self.make_proof()
        self.client.login(username='staff', password='pw-12345')
        self.client.post(reverse('payments:verify_payment_proof', args=[proof.id]),
                         {'action': 'verified', 'reason': 'ok'})
        self.client.login(username='boss', password='pw-12345')
        self.client.post(reverse('payments:admin_override_proof', args=[proof.id]),
                         {'action': 'rejected', 'reason': 'Reference not found'})
        bill = self.refresh()
        self.assertEqual(bill.amount_paid, Decimal('100.00'))  # walk-in still counts
        self.assertEqual(bill.payment_status, 'partially_paid')


class WalkInTest(BillTotalsTestBase):
    def test_walk_in_counts_once(self):
        self.client.login(username='staff', password='pw-12345')
        self.client.post(reverse('payments:record_walk_in_payment', args=[self.bill.id]),
                         {'amount': '300.00', 'payment_method': 'walk_in', 'notes': ''})
        self.assertEqual(self.refresh().amount_paid, Decimal('300.00'))


class RefundTest(BillTotalsTestBase):
    def setUp(self):
        super().setUp()
        self.payment = Payment.objects.create(
            bill=self.bill, customer=self.customer, amount=Decimal('300.00'),
            payment_method='walk_in', payment_status='completed',
            refund_requested=True, refund_amount=Decimal('300.00'))
        self.client.login(username='boss', password='pw-12345')

    def test_approve_refund_redirects_and_reduces_paid(self):
        response = self.client.post(reverse('payments:approve_refund', args=[self.payment.id]))
        self.assertRedirects(response, reverse('payments:admin_dashboard'))
        self.assertEqual(self.refresh().amount_paid, Decimal('0'))

    def test_reject_refund_redirects(self):
        response = self.client.post(reverse('payments:reject_refund', args=[self.payment.id]),
                                    {'reason': 'Not eligible'})
        self.assertRedirects(response, reverse('payments:admin_dashboard'))
        self.assertEqual(self.refresh().amount_paid, Decimal('300.00'))
