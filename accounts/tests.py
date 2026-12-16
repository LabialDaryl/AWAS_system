from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from notifications.models import Notification

from core.sms import normalize_ph_mobile
from .models import MembershipRequest

User = get_user_model()

SIGNUP = {
    'first_name': 'Maria', 'middle_initial': 'L', 'last_name': 'Santos',
    'username': 'maria', 'email': 'maria@example.com', 'phone_number': '09171234567',
    'purok_number': '4', 'specific_address': 'Near the chapel', 'connection_type': 'residential',
    'water_meter_id': 'MTR-0042', 'password1': 'Str0ng-pass-123', 'password2': 'Str0ng-pass-123',
    'agree_terms': 'on',
}


class SignUpNeedsApprovalTest(TestCase):
    def setUp(self):
        self.staff = User.objects.create_user(
            username='staff', email='staff@example.com', password='pw-12345',
            user_type='staff', is_staff=True, phone_number='09181111111')
        self.admin = User.objects.create_user(
            username='boss', email='boss@example.com', password='pw-12345',
            user_type='admin', is_superuser=True, phone_number='0919 222 2222')

    def sign_up(self):
        with mock.patch('core.sms._send_now') as sent:
            with self.captureOnCommitCallbacks(execute=True):
                response = self.client.post(reverse('accounts:register'), SIGNUP)
        return response, sent

    def test_sign_up_creates_pending_account_and_alerts_staff(self):
        response, sent = self.sign_up()
        self.assertRedirects(response, reverse('accounts:login'))

        user = User.objects.get(username='maria')
        self.assertFalse(user.is_membership_approved)
        self.assertIsNotNone(user.privacy_consent_at)
        self.assertNotIn('_auth_user_id', self.client.session)  # not signed in

        req = MembershipRequest.objects.get(created_user=user)
        self.assertEqual(req.status, 'pending')

        # in-app notification for staff and admin
        self.assertEqual(Notification.objects.filter(verb='New member waiting for approval').count(), 2)
        # one SMS to both reviewers, without the applicant's name
        numbers, message = sent.call_args.args
        self.assertEqual(numbers, ['639181111111', '639192222222'])
        self.assertNotIn('Maria', message)
        self.assertIn('Purok 4', message)

    def test_pending_member_cannot_sign_in(self):
        self.sign_up()
        response = self.client.post(reverse('accounts:login'),
                                    {'username': 'maria', 'password': 'Str0ng-pass-123'})
        self.assertRedirects(response, reverse('accounts:login'))
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_staff_approval_lets_member_sign_in_and_sends_sms(self):
        self.sign_up()
        req = MembershipRequest.objects.get(created_user__username='maria')
        self.client.login(username='staff', password='pw-12345')
        with mock.patch('core.sms._send_now') as sent:
            with self.captureOnCommitCallbacks(execute=True):
                self.client.post(reverse('billing:approve_membership', args=[req.id]))
        self.assertEqual(sent.call_args.args[0], ['639171234567'])
        self.assertTrue(User.objects.get(username='maria').is_membership_approved)
        self.assertEqual(MembershipRequest.objects.filter(created_user__username='maria').count(), 1)

        self.client.logout()
        self.client.post(reverse('accounts:login'), {'username': 'maria', 'password': 'Str0ng-pass-123'})
        self.assertIn('_auth_user_id', self.client.session)

    def test_rejected_member_stays_locked_out(self):
        self.sign_up()
        req = MembershipRequest.objects.get(created_user__username='maria')
        self.client.login(username='boss', password='pw-12345')
        with mock.patch('core.sms._send_now') as sent:
            with self.captureOnCommitCallbacks(execute=True):
                self.client.post(reverse('billing:reject_membership', args=[req.id]), {'reason': 'Meter ID not found'})
        self.assertTrue(sent.called)
        self.assertFalse(User.objects.get(username='maria').is_active)

    def test_connection_request_alerts_staff(self):
        data = {k: SIGNUP[k] for k in ('first_name', 'last_name', 'email', 'phone_number',
                                       'purok_number', 'specific_address', 'connection_type', 'agree_terms')}
        with mock.patch('core.sms._send_now') as sent:
            with self.captureOnCommitCallbacks(execute=True):
                self.client.post(reverse('core:connection_request'), data)
        self.assertTrue(sent.called)
        req = MembershipRequest.objects.get(email='maria@example.com')
        self.assertIsNotNone(req.privacy_consent_at)


class CustomerSearchPrivacyTest(TestCase):
    def setUp(self):
        User.objects.create_user(username='cust', email='cust@example.com', password='pw-12345',
                                 user_type='customer', is_membership_approved=True)
        User.objects.create_user(username='staff', email='staff@example.com', password='pw-12345',
                                 user_type='staff', is_staff=True)

    def test_customer_cannot_search_other_customers(self):
        self.client.login(username='cust', password='pw-12345')
        self.assertEqual(self.client.get(reverse('accounts:search_users')).status_code, 403)

    def test_staff_can_search(self):
        self.client.login(username='staff', password='pw-12345')
        self.assertEqual(self.client.get(reverse('accounts:search_users')).status_code, 200)

    def test_privacy_notice_is_public(self):
        self.assertEqual(self.client.get(reverse('core:privacy')).status_code, 200)


class PhoneNumberTest(TestCase):
    def test_formats(self):
        self.assertEqual(normalize_ph_mobile('0917 123 4567'), '639171234567')
        self.assertEqual(normalize_ph_mobile('+63 917-123-4567'), '639171234567')
        self.assertEqual(normalize_ph_mobile('9171234567'), '639171234567')
        self.assertIsNone(normalize_ph_mobile('12345'))
        self.assertIsNone(normalize_ph_mobile(''))
