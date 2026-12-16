"""
Payment business rules.

`Bill.amount_paid` is never added to or set by hand. It is always recalculated
from the bill's payments by `recalculate_bill_paid()`, so the same payment can
never be counted twice, whichever view, webhook or admin action saved it.
"""
from decimal import Decimal

from django.db import transaction
from django.db.models import F, Sum

from billing.models import Bill

COUNTED_STATUSES = ('completed',)


def paid_total_for_bill(bill_id):
    """Money actually kept for a bill: the owner's completed payments plus what is left of refunded ones."""
    from .models import Payment

    # Only the bill owner's own payments count. A payment someone else made on
    # this bill is held for staff review (see check_billing_data), never counted.
    payments = Payment.objects.filter(bill_id=bill_id, customer_id=F('bill__customer_id'))
    completed = payments.filter(payment_status__in=COUNTED_STATUSES).aggregate(
        total=Sum('amount'))['total'] or Decimal('0')

    kept_after_refund = Decimal('0')
    for amount, refund_amount in payments.filter(payment_status='refunded').values_list(
            'amount', 'refund_amount'):
        refunded = refund_amount if refund_amount is not None else amount
        kept_after_refund += max(Decimal('0'), amount - refunded)

    return completed + kept_after_refund


OPEN_STATUSES = ('pending', 'processing', 'pending_verification')


def complete_payment_from_proof(proof, staff, notes=''):
    """Turn a verified payment proof into one completed Payment for the bill's remaining balance.

    Reuses the bill's open payment (or the one already carrying this reference number)
    instead of creating a second record. Saving the payment recalculates the bill.
    """
    from django.utils import timezone
    from .models import Payment

    with transaction.atomic():
        bill = Bill.objects.select_for_update().get(pk=proof.bill_id)

        same_ref = Payment.objects.filter(reference_number=proof.reference_number).first()
        if same_ref and same_ref.bill_id == bill.id and same_ref.payment_status == 'completed':
            return same_ref  # already applied: verifying twice changes nothing

        payment = None
        if same_ref and same_ref.bill_id == bill.id:
            payment = same_ref
        if payment is None:
            payment = Payment.objects.filter(
                bill=bill, payment_status__in=OPEN_STATUSES).order_by('-created_at').first()
        if payment is None:
            payment = Payment(bill=bill, customer=bill.customer)

        # A reference number used on another bill can't be reused (it is unique).
        if same_ref is None or same_ref.pk == payment.pk:
            payment.reference_number = proof.reference_number
        elif not payment.reference_number or payment.reference_number == proof.reference_number:
            payment.reference_number = ''  # Payment.save() generates one

        payment.amount = max(bill.balance, Decimal('0'))
        payment.payment_method = 'gcash'
        payment.payment_status = 'completed'
        payment.verified_by = staff
        payment.verified_at = timezone.now()
        payment.notes = notes
        payment.save()
        return payment


def recalculate_bill_paid(bill_id):
    """Recalculate and save `amount_paid` for one bill. Safe to call any number of times."""
    with transaction.atomic():
        bill = Bill.objects.select_for_update().filter(pk=bill_id).first()
        if bill is None:  # bill is being deleted
            return None
        bill.amount_paid = paid_total_for_bill(bill_id)
        bill.save()  # Bill.save() recomputes balance and payment_status
        return bill
