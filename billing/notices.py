"""
The messages customers get about their bills, payments and requests.

All wording lives here so it stays plain and consistent. Every notice goes
in-app, by SMS (no names: it passes through the telco) and by email.
"""
from django.urls import reverse

from core.messaging import site_link, tell_customer


def _peso(amount):
    return f'P{amount:,.2f}'  # SMS: plain "P", the peso sign may not display on basic phones


def _month(bill):
    return bill.billing_month.strftime('%B %Y')


def _bill_url(bill):
    return reverse('billing:bill_detail', args=[bill.id])


def bill_ready(bill):
    tell_customer(
        bill.customer,
        f'Your {_month(bill)} water bill is ready',
        f'You used {bill.water_consumption:.0f} m³. Amount due: ₱{bill.total_amount:,.2f}, '
        f'due {bill.due_date:%B %d, %Y}.',
        _bill_url(bill),
        sms=(f'AWAS: Your {bill.billing_month:%b %Y} water bill is {_peso(bill.total_amount)}, '
             f'due {bill.due_date:%b %d}. Pay by GCash at {site_link("/")} or at the barangay hall.'),
    )


def bill_cancelled(bill):
    """A bill was removed by staff (e.g. a wrong reading); a corrected one will follow."""
    tell_customer(
        bill.customer,
        f'Your {_month(bill)} bill was cancelled',
        f'The water office cancelled your {_month(bill)} bill of ₱{bill.total_amount:,.2f} to correct it. '
        'You will get a corrected bill soon. Please do not pay the cancelled amount.',
        reverse('billing:customer_bills'),
        sms=(f'AWAS: Your {bill.billing_month:%b %Y} water bill was cancelled for correction. '
             'A corrected bill will follow. Please do not pay the old amount.'),
    )


def payment_accepted(bill, amount, email=True):
    tell_customer(
        bill.customer,
        'Payment accepted',
        f'Your payment of ₱{amount:,.2f} for the {_month(bill)} bill was accepted. '
        f'Balance now: ₱{bill.balance:,.2f}.',
        _bill_url(bill),
        sms=(f'AWAS: Your payment of {_peso(amount)} for the {bill.billing_month:%b %Y} bill was accepted. '
             f'Balance: {_peso(bill.balance)}. Thank you.'),
        email=email,
    )


def payment_rejected(bill, reason):
    tell_customer(
        bill.customer,
        'Payment receipt not accepted',
        f'Your GCash receipt for the {_month(bill)} bill was not accepted: {reason} '
        'Open the bill to send a new receipt.',
        _bill_url(bill),
        sms=(f'AWAS: Your GCash receipt for the {bill.billing_month:%b %Y} bill was not accepted. '
             'Please open your bill on the website to see why and send a new one.'),
    )


def request_answered(complaint):
    tell_customer(
        complaint.customer,
        'The water office replied to your request',
        f'"{complaint.subject}" is now {complaint.get_status_display().lower()}.',
        reverse('complaints:complaint_detail', args=[complaint.id]),
        sms='AWAS: The water office replied to your request. Please check it on the website.',
    )


def due_soon(bill):
    tell_customer(
        bill.customer,
        f'Your {_month(bill)} bill is due on {bill.due_date:%B %d}',
        f'Balance: ₱{bill.balance:,.2f}. Pay by GCash or at the barangay hall.',
        _bill_url(bill),
        sms=(f'AWAS reminder: your {bill.billing_month:%b %Y} water bill of {_peso(bill.balance)} '
             f'is due {bill.due_date:%b %d}. Ignore this if you already paid.'),
    )


def disconnection_warning(bill):
    tell_customer(
        bill.customer,
        f'Service may be disconnected on {bill.disconnection_date:%B %d}',
        f'Your {_month(bill)} bill of ₱{bill.balance:,.2f} is still unpaid. Pay before '
        f'{bill.disconnection_date:%B %d, %Y} to keep your water connected.',
        _bill_url(bill),
        sms=(f'AWAS: Your {bill.billing_month:%b %Y} bill of {_peso(bill.balance)} is unpaid. '
             f'Water may be disconnected on {bill.disconnection_date:%b %d}. Please pay at once.'),
    )
