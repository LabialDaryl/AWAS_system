from datetime import timedelta, datetime, time
from django.utils import timezone
from django.conf import settings
from django.urls import reverse
from .models import Notification
from billing.models import Bill, WaterUpdate
from accounts.models import MembershipRequest


def notifications(request):
    """Provide the unread count and a short list of items for the navbar bell."""
    if not request.user.is_authenticated:
        return {
            'notification_count': 0,
            'notification_items': []
        }

    unread = Notification.objects.filter(recipient=request.user, unread=True)
    unread_count = unread.count()

    notification_items = [{
        'id': str(n.id),
        'text': n.description or n.verb or 'New notification',
        'url': n.url or reverse('core:notifications'),
        'icon': 'fas fa-bell',
        'unread': n.unread,
        'timestamp': n.timestamp,
        'type': 'notification',
    } for n in unread.order_by('-timestamp')[:10]]

    # Add system notifications (bills, water updates, etc.).
    # These are informational and should not affect the unread badge count.
    system_notifications = get_system_notifications(request)
    notification_items.extend(system_notifications)
    
    # Safely sort by timestamp (newest first)
    def get_sort_key(item):
        ts = item.get('timestamp')
        if ts is None:
            return timezone.now()
        if isinstance(ts, datetime):
            return ts if timezone.is_aware(ts) else timezone.make_aware(ts)
        return timezone.make_aware(datetime.combine(ts, time.min))

    notification_items.sort(key=get_sort_key, reverse=True)
    
    # Badge count reflects only stored unread notifications
    return {
        'notification_count': unread_count,
        'notification_items': notification_items[:8],  # Limit to 8 items for the dropdown
    }


def get_system_notifications(request):
    """Generate system notifications (bills, updates, etc.)"""
    if not request.user.is_authenticated:
        return []
        
    user = request.user
    now = timezone.now().date()
    days_before_due = getattr(settings, 'NOTIFICATION_DAYS_BEFORE_DUE', 5)
    items = []

    # Only generate system notifications for customers
    if getattr(user, 'is_customer', False):
        # Unpaid bills
        unpaid_qs = Bill.objects.filter(customer=user, balance__gt=0)
        for bill in unpaid_qs[:5]:
            items.append({
                'id': f"bill:{bill.id}:unpaid",
                'type': 'bill',
                'icon': 'fas fa-file-invoice-dollar',
                'text': f"Unpaid bill for {bill.billing_month.strftime('%b %Y')}",
                'url': reverse('billing:customer_bills'),
                'unread': False,
                'timestamp': bill.created_at,
            })

        # Due soon bills
        due_soon_qs = Bill.objects.filter(
            customer=user,
            payment_status__in=['unpaid', 'partially_paid'],
            due_date__gt=now,
            due_date__lte=now + timedelta(days=days_before_due)
        )
        for bill in due_soon_qs[:5]:
            days_left = (bill.due_date - now).days
            items.append({
                'id': f"bill:{bill.id}:due",
                'type': 'due_soon',
                'icon': 'fas fa-hourglass-half',
                'text': f"Bill due in {days_left} day(s) - {bill.billing_month.strftime('%b %Y')}",
                'url': reverse('billing:customer_bills'),
                'unread': False,
                'timestamp': timezone.make_aware(datetime.combine(bill.due_date, time.min)),
            })

        # Water updates
        updates_qs = WaterUpdate.objects.filter(is_active=True).order_by('-posted_at')[:10]
        user_purok = getattr(user, 'purok_number', None)
        for upd in updates_qs:
            target_ok = True
            if upd.target_puroks:
                try:
                    targets = [int(p.strip()) for p in upd.target_puroks.split(',') if p.strip().isdigit()]
                except Exception:
                    targets = []
                target_ok = bool(user_purok and user_purok in targets)
            if target_ok:
                items.append({
                    'id': f"update:{upd.id}",
                    'type': 'update',
                    'icon': 'fas fa-bullhorn',
                    'text': upd.title or f"{upd.update_type} update",
                    'url': reverse('billing:public_water_updates'),
                    'unread': False,
                    'timestamp': upd.posted_at or timezone.now(),
                })
    
    # Staff notifications
    if hasattr(user, 'is_staff_member') and user.is_staff_member:
        # Pending membership requests
        pending_count = MembershipRequest.objects.filter(status='pending').count()
        if pending_count > 0:
            items.append({
                'id': 'membership:requests',
                'type': 'membership',
                'icon': 'fas fa-user-plus',
                'text': f"{pending_count} pending membership request{'s' if pending_count > 1 else ''} to review",
                'url': reverse('billing:membership_requests'),
                'unread': False,
                'timestamp': timezone.now(),
                'priority': 1,
            })
    
    return items


def site(request):
    """Barangay and office details plus water rates, for every template."""
    from decimal import Decimal
    return {
        'site': {
            'barangay': settings.BARANGAY_NAME,
            'office_address': settings.OFFICE_ADDRESS,
            'office_hours': settings.OFFICE_HOURS,
            'office_phone': settings.OFFICE_PHONE,
            'office_email': settings.OFFICE_EMAIL,
            'seal_image': settings.SEAL_IMAGE,
            'gcash_name': settings.GCASH_ACCOUNT_NAME,
            'gcash_number': settings.GCASH_NUMBER,
            'gcash_qr': settings.GCASH_QR_IMAGE,
        },
        'rates': {
            'minimum_m3': settings.MINIMUM_CUBIC_METERS,
            'minimum_charge': Decimal(str(settings.MINIMUM_CHARGE)),
            'per_m3': Decimal(str(settings.RATE_PER_CUBIC_METER)),
        },
    }
