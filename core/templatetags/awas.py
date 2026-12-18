"""Template helpers for the AWAS design system."""
from decimal import Decimal, InvalidOperation

from django import template
from django.utils.safestring import mark_safe

register = template.Library()


@register.simple_tag(takes_context=True)
def current(context, *prefixes):
    """'aria-current="page"' when the request path starts with any prefix (for menus)."""
    path = context['request'].path
    for prefix in prefixes:
        if prefix == '/' and path != '/':
            continue
        if path.startswith(prefix):
            return mark_safe('aria-current="page"')
    return ''


@register.filter
def peso(value):
    """Format money as ₱1,234.50."""
    try:
        return f'₱{Decimal(value):,.2f}'
    except (InvalidOperation, TypeError, ValueError):
        return value


@register.inclusion_tag('components/bill_status.html')
def bill_status(bill):
    """The status tag for a bill, in plain words: Paid, Overdue, Partly paid, Due in 3 days."""
    from django.utils import timezone
    status = bill.payment_status
    if status == 'paid':
        return {'label': 'Paid', 'kind': 'paid'}
    if status == 'overdue':
        return {'label': 'Overdue', 'kind': 'overdue'}
    days = (bill.due_date - timezone.localdate()).days
    if status == 'partially_paid':
        return {'label': 'Partly paid', 'kind': 'due'}
    if days <= 0:
        return {'label': 'Due today', 'kind': 'due'}
    if days == 1:
        return {'label': 'Due tomorrow', 'kind': 'due'}
    if days <= 7:
        return {'label': f'Due in {days} days', 'kind': 'due'}
    return {'label': 'Not yet due', 'kind': 'info'}
