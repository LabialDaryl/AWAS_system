"""
Text messages (SMS).

Uses Semaphore (a Philippine SMS gateway) when SMS_PROVIDER=semaphore and
SEMAPHORE_API_KEY are set. Otherwise each message is only written to the log,
which is what happens in development and in tests.

Sending never raises: a failed SMS is logged and must not break a sign-up or an
approval. Keep personal data out of messages; they pass through the telco and
the gateway (Data Privacy Act: proportionality).
"""
import logging
import re

from django.conf import settings
from django.db import transaction

logger = logging.getLogger(__name__)

SEMAPHORE_URL = 'https://api.semaphore.co/api/v4/messages'


def normalize_ph_mobile(raw):
    """Return a PH mobile number as 639XXXXXXXXX, or None if it isn't one."""
    digits = re.sub(r'\D', '', raw or '')
    if len(digits) == 11 and digits.startswith('09'):
        return '63' + digits[1:]
    if len(digits) == 12 and digits.startswith('639'):
        return digits
    if len(digits) == 10 and digits.startswith('9'):
        return '63' + digits
    return None


def _send_now(numbers, message):
    provider = getattr(settings, 'SMS_PROVIDER', 'console')
    api_key = getattr(settings, 'SEMAPHORE_API_KEY', '')
    if provider != 'semaphore' or not api_key:
        logger.info('SMS (not sent, SMS_PROVIDER=%s) to %d number(s): %s', provider, len(numbers), message)
        return False

    import requests
    data = {'apikey': api_key, 'number': ','.join(numbers), 'message': message}
    sender = getattr(settings, 'SEMAPHORE_SENDER_NAME', '')
    if sender:
        data['sendername'] = sender
    try:
        response = requests.post(SEMAPHORE_URL, data=data, timeout=10)
        response.raise_for_status()
        return True
    except Exception as exc:  # network error, bad key, no credits...
        logger.error('SMS sending failed for %d number(s): %s', len(numbers), exc)
        return False


def send_sms(raw_numbers, message):
    """Queue one SMS to each valid number; it is sent after the database commit succeeds."""
    if isinstance(raw_numbers, str):
        raw_numbers = [raw_numbers]
    numbers = sorted({n for n in (normalize_ph_mobile(r) for r in raw_numbers) if n})
    if not numbers:
        return
    transaction.on_commit(lambda: _send_now(numbers, message))
