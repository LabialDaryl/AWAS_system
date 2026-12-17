from decimal import Decimal

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from billing.forms import BillUpdateForm
from billing.models import Bill
from payments.models import Payment
from .models import Notification, notify

User = get_user_model()


class HealthCheckTest(TestCase):
    def test_healthz(self):
        response = self.client.get(reverse('core:healthz'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, b'ok')


class NotificationTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='u', email='u@example.com', password='pw-12345',
                                             user_type='customer', is_membership_approved=True)
        self.other = User.objects.create_user(username='o', email='o@example.com', password='pw-12345',
                                              user_type='customer', is_membership_approved=True)
        self.client.login(username='u', password='pw-12345')

    def test_bell_list_and_mark_read(self):
        notify(self.user, 'Bill ready', 'Your December bill is ready.', url='/billing/customer/bills/')
        notify(self.other, 'Not yours')
        response = self.client.get(reverse('core:notifications'))
        self.assertContains(response, 'Bill ready')
        self.assertNotContains(response, 'Not yours')
        self.assertEqual(response.context['notification_count'], 1)

        n = Notification.objects.get(recipient=self.user)
        self.client.post(f"{reverse('core:mark_notification_read')}?id={n.id}")
        n.refresh_from_db()
        self.assertFalse(n.unread)

    def test_cannot_mark_someone_elses(self):
        notify(self.other, 'Not yours')
        n = Notification.objects.get(recipient=self.other)
        response = self.client.post(f"{reverse('core:mark_notification_read')}?id={n.id}")
        self.assertEqual(response.status_code, 404)

    def test_generated_reminder_ids_do_not_error(self):
        response = self.client.post(f"{reverse('core:mark_notification_read')}?id=bill:3:due")
        self.assertEqual(response.status_code, 200)


class DatabaseRulesTest(TestCase):
    def setUp(self):
        self.customer = User.objects.create_user(username='c', email='c@example.com', password='pw-12345',
                                                 user_type='customer')
        today = timezone.localdate()
        self.bill = Bill.objects.create(customer=self.customer, billing_month=today.replace(day=1),
                                        due_date=today, disconnection_date=today,
                                        previous_reading=Decimal('10'), present_reading=Decimal('20'))

    def assert_rejected(self, fn):
        with self.assertRaises(IntegrityError), transaction.atomic():
            fn()

    def test_bill_rules(self):
        self.assert_rejected(lambda: Bill.objects.filter(pk=self.bill.pk).update(amount_paid=Decimal('-1')))
        self.assert_rejected(lambda: Bill.objects.filter(pk=self.bill.pk).update(present_reading=Decimal('5')))
        self.assert_rejected(lambda: Bill.objects.create(
            customer=self.customer, billing_month=self.bill.billing_month, due_date=self.bill.due_date,
            disconnection_date=self.bill.due_date, present_reading=Decimal('30')))

    def test_payment_rules(self):
        p = Payment.objects.create(bill=self.bill, customer=self.customer, amount=Decimal('100'),
                                   payment_method='walk_in')
        self.assert_rejected(lambda: Payment.objects.filter(pk=p.pk).update(amount=Decimal('-5')))
        self.assert_rejected(lambda: Payment.objects.filter(pk=p.pk).update(refund_amount=Decimal('150')))


class BillDateValidationTest(TestCase):
    def test_disconnection_before_due_is_refused(self):
        customer = User.objects.create_user(username='c', email='c@example.com', password='pw-12345',
                                            user_type='customer')
        today = timezone.localdate()
        bill = Bill.objects.create(customer=customer, billing_month=today.replace(day=1), due_date=today,
                                   disconnection_date=today, present_reading=Decimal('10'))
        form = BillUpdateForm({'present_reading': '12', 'due_date': today,
                               'disconnection_date': today - timezone.timedelta(days=1)}, instance=bill)
        self.assertFalse(form.is_valid())
        self.assertIn('disconnection_date', form.errors)
