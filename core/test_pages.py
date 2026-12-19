"""
Phase 2 web redesign: every page renders with the new layout, and the
behaviour changed along the way (sign-up question, receipt resubmission,
notices to customers) works.
"""
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.template import Context, Template
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from billing.models import Bill, WaterUpdate
from complaints.models import Complaint
from payments.models import Payment, PaymentProof
from .models import Notification

User = get_user_model()

GIF = (b'GIF89a\x01\x00\x01\x00\x80\x00\x00\x00\x00\x00\xff\xff\xff!\xf9\x04'
       b'\x00\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01\x00;')


class PageSetup(TestCase):
    def setUp(self):
        self.customer = User.objects.create_user(
            username='ana', email='ana@example.com', password='pw-12345', user_type='customer',
            first_name='Ana', last_name='Cruz', is_membership_approved=True,
            water_meter_id='MTR-1', purok_number=3)
        self.staff = User.objects.create_user(
            username='staff', email='staff@example.com', password='pw-12345',
            user_type='staff', is_staff=True)
        today = timezone.localdate()
        # 20 m3 -> 150 minimum + 10 x 15 = 300.00
        self.bill = Bill.objects.create(
            customer=self.customer, billing_month=today.replace(day=1),
            due_date=today + timezone.timedelta(days=3),
            disconnection_date=today + timezone.timedelta(days=15),
            previous_reading=Decimal('100'), present_reading=Decimal('120'))
        WaterUpdate.objects.create(title='Pipe repair on Rizal St', content='Water off 8 AM to noon.',
                                   update_type='Maintenance', posted_by=self.staff)


class PublicPagesTest(PageSetup):
    def test_public_pages_render(self):
        for name in ['core:landing', 'core:about', 'core:contact', 'core:privacy',
                     'core:connection_request', 'accounts:login', 'accounts:staff_login',
                     'accounts:register', 'accounts:password_reset', 'billing:public_water_updates']:
            with self.subTest(page=name):
                response = self.client.get(reverse(name))
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, 'css/awas.css')
                self.assertContains(response, 'Skip to main content')

    def test_landing_shows_real_advisories_and_rates(self):
        response = self.client.get(reverse('core:landing'))
        self.assertContains(response, 'Pipe repair on Rizal St')
        self.assertContains(response, '₱150.00')   # minimum charge
        self.assertContains(response, '₱15.00')    # per m3

    @override_settings(OFFICE_PHONE='0917 000 0000', BARANGAY_NAME='Barangay Test')
    def test_office_details_come_from_settings(self):
        response = self.client.get(reverse('core:contact'))
        self.assertContains(response, '0917 000 0000')
        self.assertContains(response, 'Barangay Test')

    def test_gcash_number_hidden_until_set(self):
        self.client.login(username='ana', password='pw-12345')
        url = reverse('payments:payment_instructions', args=[self.bill.id])
        with self.settings(GCASH_NUMBER='', GCASH_ACCOUNT_NAME=''):
            self.assertNotContains(self.client.get(url), 'GCash number')
        with self.settings(GCASH_NUMBER='0917 555 0000', GCASH_ACCOUNT_NAME='Barangay Water Office'):
            response = self.client.get(url)
        self.assertContains(response, '0917 555 0000')
        self.assertContains(response, 'Barangay Water Office')

    def test_login_errors_show_once_in_summary(self):
        response = self.client.post(reverse('accounts:login'), {'username': 'ana', 'password': 'wrong'})
        self.assertContains(response, 'There is a problem')
        self.assertContains(response, '<title>Error: Sign in', html=False)
        self.assertNotContains(response, 'Invalid username or password')


class SignUpQuestionTest(TestCase):
    def test_first_page_asks_about_the_meter(self):
        response = self.client.get(reverse('accounts:register'))
        self.assertContains(response, 'Do you already have a water meter?')

    def test_no_meter_goes_to_connection_request(self):
        response = self.client.get(reverse('accounts:register') + '?meter=no')
        self.assertRedirects(response, reverse('core:connection_request'))

    def test_yes_shows_the_form_in_three_steps(self):
        response = self.client.get(reverse('accounts:register') + '?meter=yes')
        self.assertContains(response, 'Step 1 of 3')
        self.assertContains(response, 'Step 3 of 3')
        self.assertContains(response, 'name="water_meter_id"')

    def test_no_answer_shows_an_error(self):
        response = self.client.get(reverse('accounts:register') + '?meter=')
        self.assertContains(response, 'Choose yes if you already have a water meter')


class CustomerPagesTest(PageSetup):
    def setUp(self):
        super().setUp()
        self.client.login(username='ana', password='pw-12345')

    def test_customer_pages_render(self):
        complaint = Complaint.objects.create(customer=self.customer, subject='Low pressure',
                                             description='Since Monday')
        pages = [
            reverse('billing:customer_dashboard'), reverse('billing:customer_bills'),
            reverse('billing:bill_detail', args=[self.bill.id]),
            reverse('payments:payment_instructions', args=[self.bill.id]),
            reverse('payments:initiate_payment', args=[self.bill.id]),
            reverse('payments:submit_payment_proof', args=[self.bill.id]),
            reverse('payments:payment_history'), reverse('complaints:complaint_list'),
            reverse('complaints:create_complaint'),
            reverse('complaints:complaint_detail', args=[complaint.id]),
            reverse('accounts:profile'), reverse('accounts:edit_profile'), reverse('core:notifications'),
        ]
        for url in pages:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)

    def test_dashboard_shows_amount_due_and_usage(self):
        response = self.client.get(reverse('billing:customer_dashboard'))
        self.assertContains(response, '₱300.00')
        self.assertContains(response, 'Due in 3 days')
        self.assertContains(response, 'Pay with GCash')
        self.assertEqual(response.context['usage_bars'][0]['pct'], 100)

    def test_bill_breakdown_does_not_count_the_minimum_twice(self):
        response = self.client.get(reverse('billing:bill_detail', args=[self.bill.id]))
        self.assertContains(response, '10 m³ more × ₱15.00')
        self.assertContains(response, '₱150.00')  # the part above the minimum: 10 x 15

    def test_header_marks_current_page(self):
        response = self.client.get(reverse('billing:customer_bills'))
        self.assertContains(response, f'href="{reverse("billing:customer_bills")}" aria-current="page"')

    def test_history_hides_unstarted_payments(self):
        Payment.objects.create(bill=self.bill, customer=self.customer, amount=Decimal('300'),
                               payment_status='pending', payment_method='gcash')
        response = self.client.get(reverse('payments:payment_history'))
        self.assertEqual(len(response.context['page_obj']), 0)

    def test_mark_all_read_form_returns_to_page(self):
        response = self.client.post(reverse('core:mark_all_notifications_read'),
                                    {'csrfmiddlewaretoken': 'x'})
        self.assertRedirects(response, reverse('core:notifications'))


class ReceiptReviewTest(PageSetup):
    def make_proof(self, status='pending'):
        return PaymentProof.objects.create(
            customer=self.customer, bill=self.bill, reference_number=f'GC-{status}', status=status,
            screenshot=SimpleUploadedFile('p.gif', GIF, content_type='image/gif'))

    def test_customer_can_send_a_new_receipt_after_rejection(self):
        self.make_proof(status='rejected')
        self.client.login(username='ana', password='pw-12345')
        response = self.client.get(reverse('payments:submit_payment_proof', args=[self.bill.id]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Your last receipt was not accepted')

    def test_waits_while_a_receipt_is_being_checked(self):
        self.make_proof(status='pending')
        self.client.login(username='ana', password='pw-12345')
        response = self.client.get(reverse('payments:submit_payment_proof', args=[self.bill.id]))
        self.assertRedirects(response, reverse('billing:bill_detail', args=[self.bill.id]))

    def test_customer_is_told_when_receipt_is_rejected_or_accepted(self):
        proof = self.make_proof()
        self.client.login(username='staff', password='pw-12345')
        self.client.post(reverse('payments:verify_payment_proof', args=[proof.id]),
                         {'action': 'rejected', 'reason': 'The amount cannot be read.'})
        note = Notification.objects.get(recipient=self.customer)
        self.assertEqual(note.verb, 'Payment receipt not accepted')
        self.assertIn('The amount cannot be read.', note.description)

        proof2 = self.make_proof()
        self.client.post(reverse('payments:verify_payment_proof', args=[proof2.id]),
                         {'action': 'verified', 'reason': 'Matches GCash.'})
        self.assertTrue(Notification.objects.filter(recipient=self.customer, verb='Payment accepted').exists())

    def test_customer_is_told_when_staff_reply(self):
        complaint = Complaint.objects.create(customer=self.customer, subject='Leak', description='Near gate')
        self.client.login(username='staff', password='pw-12345')
        self.client.post(reverse('complaints:respond_to_complaint', args=[complaint.id]),
                         {'status': 'in_progress', 'priority': 'high', 'response': 'A plumber is coming.'})
        self.assertTrue(Notification.objects.filter(
            recipient=self.customer, verb='The water office replied to your request').exists())


class TemplateHelpersTest(PageSetup):
    def render(self, text, **context):
        return Template('{% load awas %}' + text).render(Context(context))

    def test_peso(self):
        self.assertEqual(self.render('{{ v|peso }}', v=Decimal('1234.5')), '₱1,234.50')

    def test_bill_status_words(self):
        self.assertIn('Due in 3 days', self.render('{% bill_status b %}', b=self.bill))
        self.bill.amount_paid = self.bill.total_amount
        self.bill.save()
        self.assertIn('Paid', self.render('{% bill_status b %}', b=self.bill))

    def test_current_only_matches_its_section(self):
        request = RequestFactory().get('/billing/customer/bills/')
        self.assertEqual(self.render("{% current '/billing/customer/bill' %}", request=request),
                         'aria-current="page"')
        self.assertEqual(self.render("{% current '/payments/' %}", request=request), '')


class StaffPagesTest(PageSetup):
    def test_proof_pages_render(self):
        """These pages use django.contrib.humanize, which was missing from settings."""
        proof = PaymentProof.objects.create(
            customer=self.customer, bill=self.bill, reference_number='GC-1',
            screenshot=SimpleUploadedFile('p.gif', GIF, content_type='image/gif'))
        self.client.login(username='staff', password='pw-12345')
        for url in [reverse('payments:pending_payment_proofs'), reverse('payments:payment_proof_audit_logs'),
                    reverse('payments:view_payment_proof', args=[proof.id]),
                    reverse('payments:verify_payment_proof', args=[proof.id]),
                    reverse('billing:staff_dashboard')]:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)
