from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import MembershipRequest
from .models import Bill, WaterUpdate

User = get_user_model()


class StateChangingActionsArePostOnlyTest(TestCase):
    """Links (GET) must never change data; only form submissions (POST) may."""

    def setUp(self):
        self.staff = User.objects.create_user(
            username='staff', email='staff@example.com', password='pw-12345', user_type='staff', is_staff=True)
        self.admin = User.objects.create_user(
            username='boss', email='boss@example.com', password='pw-12345', user_type='admin', is_superuser=True)
        self.customer = User.objects.create_user(
            username='cust', email='cust@example.com', password='pw-12345', user_type='customer')
        self.update = WaterUpdate.objects.create(content='Maintenance', posted_by=self.staff)

    def test_suspend_requires_post(self):
        self.client.login(username='staff', password='pw-12345')
        url = reverse('billing:suspend_customer', args=[self.customer.id])
        self.assertEqual(self.client.get(url).status_code, 405)
        self.customer.refresh_from_db()
        self.assertFalse(self.customer.is_suspended)

        self.client.post(url)
        self.customer.refresh_from_db()
        self.assertTrue(self.customer.is_suspended)

        self.client.post(reverse('billing:reinstate_customer', args=[self.customer.id]))
        self.customer.refresh_from_db()
        self.assertFalse(self.customer.is_suspended)

    def test_delete_water_update_requires_post(self):
        self.client.login(username='staff', password='pw-12345')
        url = reverse('billing:delete_water_update', args=[self.update.id])
        self.assertEqual(self.client.get(url).status_code, 405)
        self.assertTrue(WaterUpdate.objects.filter(pk=self.update.pk).exists())
        self.client.post(url)
        self.assertFalse(WaterUpdate.objects.filter(pk=self.update.pk).exists())

    def test_approve_membership_requires_post_and_creates_account(self):
        req = MembershipRequest.objects.create(
            first_name='Lito', last_name='Reyes', email='lito@example.com',
            phone_number='09000000000', purok_number=3, specific_address='Zone 3',
            connection_type='residential')
        self.client.login(username='boss', password='pw-12345')
        url = reverse('billing:approve_membership', args=[req.id])
        self.assertEqual(self.client.get(url).status_code, 405)
        self.client.post(url)
        req.refresh_from_db()
        self.assertEqual(req.status, 'approved')
        self.assertTrue(req.created_user.is_membership_approved)


class StaffPagesTest(TestCase):
    def setUp(self):
        User.objects.create_user(username='staff', email='staff@example.com', password='pw-12345', user_type='staff', is_staff=True)
        self.client.login(username='staff', password='pw-12345')

    def test_activities_page_has_a_route(self):
        self.assertEqual(self.client.get(reverse('billing:staff_activities')).status_code, 200)


class UnpaidTotalsTest(TestCase):
    def test_customer_dashboard_counts_overdue_and_partial(self):
        customer = User.objects.create_user(username='cust', email='cust@example.com', password='pw-12345', user_type='customer')
        today = timezone.now().date()
        common = dict(customer=customer, previous_reading=Decimal('0'), present_reading=Decimal('10'),
                      disconnection_date=today)
        # overdue (150.00) and partially paid (150 - 50 = 100.00)
        Bill.objects.create(billing_month=today.replace(day=1) - timezone.timedelta(days=40),
                            due_date=today - timezone.timedelta(days=5), **common)
        Bill.objects.create(billing_month=today.replace(day=1), due_date=today + timezone.timedelta(days=5),
                            amount_paid=Decimal('50'), **common)
        self.client.login(username='cust', password='pw-12345')
        response = self.client.get(reverse('billing:customer_dashboard'))
        self.assertEqual(response.context['total_unpaid'], Decimal('250.00'))


class BillStatusRulesTest(TestCase):
    def setUp(self):
        self.customer = User.objects.create_user(
            username='cust', email='cust@example.com', password='pw-12345', user_type='customer')
        self.other = User.objects.create_user(
            username='other', email='other@example.com', password='pw-12345', user_type='customer')
        today = timezone.localdate()
        self.bill = Bill.objects.create(
            customer=self.customer, billing_month=today.replace(day=1),
            due_date=today - timezone.timedelta(days=1), disconnection_date=today,
            previous_reading=Decimal('0'), present_reading=Decimal('10'))  # 150.00, past due

    def test_past_due_partial_is_overdue_and_paid_clears_flag(self):
        from payments.models import Payment
        self.assertEqual(self.bill.payment_status, 'overdue')
        self.assertTrue(self.bill.is_overdue)
        Payment.objects.create(bill=self.bill, customer=self.customer, amount=Decimal('50'),
                               payment_method='walk_in', payment_status='completed')
        self.bill.refresh_from_db()
        self.assertEqual(self.bill.payment_status, 'overdue')
        Payment.objects.create(bill=self.bill, customer=self.customer, amount=Decimal('100'),
                               payment_method='walk_in', payment_status='completed')
        self.bill.refresh_from_db()
        self.assertEqual(self.bill.payment_status, 'paid')
        self.assertFalse(self.bill.is_overdue)

    def test_walk_in_cannot_be_processing(self):
        from payments.models import Payment
        p = Payment.objects.create(bill=self.bill, customer=self.customer, amount=Decimal('150'),
                                   payment_method='walk_in', payment_status='processing')
        self.assertEqual(p.payment_status, 'pending')

    def test_payment_by_someone_else_is_refused_and_not_counted(self):
        from payments.models import Payment
        with self.assertRaises(ValueError):
            Payment.objects.create(bill=self.bill, customer=self.other, amount=Decimal('150'),
                                   payment_method='gcash', payment_status='completed')
        # an old mismatched record (made before this rule) still does not count
        Payment.objects.bulk_create([Payment(bill=self.bill, customer=self.other, amount=Decimal('150'),
                                             payment_method='gcash', payment_status='completed',
                                             reference_number='OLD-1')])
        from payments.services import recalculate_bill_paid
        self.assertEqual(recalculate_bill_paid(self.bill.pk).amount_paid, Decimal('0'))

    def test_check_command_reports_then_fixes(self):
        from io import StringIO
        from django.core.management import call_command
        Bill.objects.filter(pk=self.bill.pk).update(is_overdue=False, payment_status='unpaid')
        out = StringIO()
        call_command('check_billing_data', stdout=out)
        self.assertIn('Nothing was changed', out.getvalue())
        call_command('check_billing_data', '--fix', stdout=StringIO())
        self.bill.refresh_from_db()
        self.assertEqual(self.bill.payment_status, 'overdue')
        self.assertTrue(self.bill.is_overdue)
