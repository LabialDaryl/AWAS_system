"""
Membership (new account) workflow.

Every new customer waits for staff or admin approval:
- Self-registration creates the account as *not approved* plus a pending
  MembershipRequest linked to it. The person cannot sign in yet.
- A connection request from the landing page creates only the request; the
  account is made when it is approved.
Staff and admins are told about each new request in the app and by SMS.
The applicant is told by SMS when the request is approved or rejected.
"""
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.crypto import get_random_string

from core.sms import send_sms
from .models import MembershipRequest, User

try:
    from notifications.signals import notify
except Exception:  # pragma: no cover - package missing
    notify = None


def reviewers():
    """Active staff and admins who can approve new members."""
    return User.objects.filter(is_active=True).filter(
        Q(user_type__in=['staff', 'admin']) | Q(is_staff=True) | Q(is_superuser=True))


def notify_reviewers_of_request(membership_request):
    people = list(reviewers())
    if notify and people:
        notify.send(
            membership_request,
            recipient=people,
            verb='New member waiting for approval',
            description=(f'{membership_request.full_name} (Purok {membership_request.purok_number}) '
                         f'signed up. Review it under Membership Requests.'),
        )
    # No names in the SMS: it travels through third parties.
    send_sms(
        [p.phone_number for p in people],
        f'AWAS: A new member from Purok {membership_request.purok_number} is waiting for approval. '
        f'Please sign in to AWAS to review it.',
    )


@transaction.atomic
def register_customer(form):
    """Save a self-registration form as a pending account and request."""
    user = form.save()
    request = MembershipRequest.objects.create(
        first_name=user.first_name,
        last_name=user.last_name,
        email=user.email,
        phone_number=user.phone_number,
        purok_number=user.purok_number,
        specific_address=user.specific_address,
        connection_type=user.connection_type,
        privacy_consent_at=user.privacy_consent_at,
        created_user=user,
        notes=f'Self-registered online. Water meter ID: {user.water_meter_id}',
    )
    notify_reviewers_of_request(request)
    return user, request


@transaction.atomic
def submit_connection_request(form):
    request = form.save(commit=False)
    request.privacy_consent_at = timezone.now()
    request.save()
    notify_reviewers_of_request(request)
    return request


def _unique_username(first, last):
    base = f'{first}{last}'.lower().replace(' ', '') or 'customer'
    username, counter = base, 1
    while User.objects.filter(username=username).exists():
        username = f'{base}{counter}'
        counter += 1
    return username


@transaction.atomic
def approve_request(membership_request, approver):
    """Approve a pending request. Returns (user, created_new_account)."""
    req = MembershipRequest.objects.select_for_update().get(pk=membership_request.pk)
    if req.status != 'pending':
        raise ValueError('This request has already been processed.')

    user = req.created_user
    created = user is None
    if created:  # connection request: make the account now
        user = User.objects.create_user(
            username=_unique_username(req.first_name, req.last_name),
            email=req.email,
            first_name=req.first_name,
            last_name=req.last_name,
            password=get_random_string(16),
            user_type='customer',
            phone_number=req.phone_number,
            purok_number=req.purok_number,
            specific_address=req.specific_address,
            connection_type=req.connection_type,
            is_membership_approved=True,
            membership_request_date=req.request_date,
            privacy_consent_at=req.privacy_consent_at,
        )
        req.created_user = user
    else:
        user.is_membership_approved = True
        user.is_active = True
        user.save(update_fields=['is_membership_approved', 'is_active'])

    req.status = 'approved'
    req.processed_by = approver
    req.processed_date = timezone.now()
    req.save()

    if created:
        message = (f'AWAS: Your water account is approved. Username: {user.username}. '
                   f'Open AWAS and tap "Forgot password" to set your password.')
    else:
        message = 'AWAS: Your account is approved. You can now sign in to AWAS.'
    send_sms(req.phone_number, message)
    if notify:
        notify.send(approver, recipient=user, verb='Your account was approved',
                    description='Welcome to AWAS. You can now view your bills and pay online.')
    return user, created


@transaction.atomic
def reject_request(membership_request, approver, reason=''):
    req = MembershipRequest.objects.select_for_update().get(pk=membership_request.pk)
    if req.status != 'pending':
        raise ValueError('This request has already been processed.')
    req.status = 'rejected'
    req.processed_by = approver
    req.processed_date = timezone.now()
    if reason:
        req.notes = (req.notes + '\n' if req.notes else '') + f'Rejected: {reason}'
    req.save()

    if req.created_user_id:  # self-registered account: keep it from signing in
        User.objects.filter(pk=req.created_user_id).update(is_active=False)

    send_sms(req.phone_number,
             'AWAS: Your sign-up could not be approved. Please visit or call the barangay water office.')
    return req
