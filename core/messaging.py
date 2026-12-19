"""
One way to tell a customer something: an in-app notification, plus an SMS and
an email when they have a mobile number or an email address.

SMS and email are sent after the database commit and never raise, so a failed
message cannot undo a bill or a payment. Keep names and other personal data
out of SMS text (it passes through the telco and the gateway).
"""
import logging

from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction

from .models import notify
from .sms import send_sms

logger = logging.getLogger(__name__)


def site_link(path):
    """Full address for a page, for use in SMS and email."""
    return f'{settings.SITE_URL}{path}'


def _send_email_now(address, subject, body):
    try:
        send_mail(subject, body, settings.DEFAULT_FROM_EMAIL, [address], fail_silently=False)
    except Exception as exc:  # bad SMTP login, network...
        logger.error('Email sending failed: %s', exc)


def tell_customer(user, title, text, url='', sms=None, email=True):
    """Notify one customer in the app, and by SMS and email when possible.

    title: short heading, e.g. "Your December bill is ready"
    text:  one or two sentences shown in the app and used as the email body
    url:   page path inside the site, e.g. /billing/customer/bill/12/
    sms:   SMS text (no names); None means no SMS
    """
    notify(user, title, text, url)
    if sms and getattr(user, 'phone_number', ''):
        send_sms(user.phone_number, sms)
    if email and getattr(user, 'email', ''):
        greeting = f'Hello {user.first_name},' if user.first_name else 'Hello,'
        body = f'{greeting}\n\n{text}\n\n'
        if url:
            body += f'Open it here: {site_link(url)}\n\n'
        body += 'AWAS Water Service\nThis is an automatic message. To ask a question, reply through the website or visit the water office.\n'
        address = user.email
        transaction.on_commit(lambda: _send_email_now(address, f'AWAS: {title}', body))
