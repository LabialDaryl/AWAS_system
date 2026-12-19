"""Monthly billing from a spreadsheet: start, download the sheet, upload, review, create, undo."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import Sum
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import batches
from .forms import BillingBatchForm
from .models import BillingBatch

XLSX = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'


def _staff_only(request):
    if not request.user.is_staff_member:
        raise PermissionDenied


@login_required
def monthly_billing(request):
    """Start page: choose the month and purok, download the sheet, upload it filled in."""
    _staff_only(request)
    if request.method == 'POST':
        form = BillingBatchForm(request.POST, request.FILES)
        form.fields['sheet'].error_messages['required'] = 'Choose the filled-in reading sheet to upload.'
        if form.is_valid():
            data = form.cleaned_data
            batch = BillingBatch.objects.create(
                billing_month=data['billing_month'], purok_number=data['purok'],
                due_date=data['due_date'], disconnection_date=data['disconnection_date'],
                file_name=data['sheet'].name[:255], created_by=request.user)
            try:
                batches.check_sheet(batch, data['sheet'])
            except batches.SheetError as exc:
                batch.delete()
                form.add_error('sheet', str(exc))
            else:
                # An older unchecked draft for the same month and purok is replaced by this one
                BillingBatch.objects.filter(
                    status='draft', billing_month=batch.billing_month, purok_number=batch.purok_number,
                ).exclude(pk=batch.pk).update(status='discarded')
                return redirect('billing:billing_batch', batch_id=batch.id)
    else:
        today = timezone.localdate()
        form = BillingBatchForm(initial={'billing_month': f'{today:%Y-%m}', 'purok': request.GET.get('purok')})

    month = batches.first_of_month(timezone.localdate())
    return render(request, 'staff/billing/start.html', {
        'form': form,
        'recent_batches': BillingBatch.objects.exclude(status='discarded').select_related('created_by')[:10],
        'to_bill_count': batches.not_yet_billed(month).count(),
        'this_month': month,
    })


@login_required
def download_reading_sheet(request):
    """The Excel reading sheet for the month and purok chosen on the start page."""
    _staff_only(request)
    form = BillingBatchForm(request.GET)
    form.fields['sheet'].required = False
    if not form.is_valid():
        messages.error(request, 'Choose the month before downloading the reading sheet.')
        return redirect('billing:monthly_billing')
    month, purok = form.cleaned_data['billing_month'], form.cleaned_data['purok']
    response = HttpResponse(batches.build_sheet(month, purok), content_type=XLSX)
    response['Content-Disposition'] = f'attachment; filename="{batches.sheet_filename(month, purok)}"'
    return response


@login_required
def billing_batch(request, batch_id):
    """Check results before billing, and the record afterwards."""
    _staff_only(request)
    batch = get_object_or_404(BillingBatch.objects.select_related('created_by', 'undone_by'), pk=batch_id)
    rows = list(batch.rows.select_related('customer', 'bill'))
    counts = batch.counts()
    billable = [r for r in rows if r.billable]
    missing = []
    if batch.status == 'draft':
        # Problems first, so they are seen before pressing "Create bills"
        order = {'error': 0, 'warn': 1, 'skip': 2, 'ok': 3}
        rows.sort(key=lambda r: (order[r.status], r.row_number))
        in_sheet = {r.customer_id for r in rows if r.customer_id}
        missing = [c for c in batches.not_yet_billed(batch.billing_month, batch.purok_number)
                   if c.id not in in_sheet]
    return render(request, 'staff/billing/batch.html', {
        'batch': batch,
        'rows': rows,
        'counts': counts,
        'billable_count': len(billable),
        'billable_total': sum((r.amount or 0) for r in billable),
        'billed_total': batch.bills.aggregate(t=Sum('total_amount'))['t'] or 0,
        'missing': missing,
        'undo_blocker': batch.undo_blocker() if batch.status == 'submitted' else '',
    })


@login_required
@require_POST
def submit_billing_batch(request, batch_id):
    _staff_only(request)
    batch = get_object_or_404(BillingBatch, pk=batch_id)
    if batch.counts()['warn'] and not request.POST.get('checked_warnings'):
        messages.error(request, 'Tick the box to confirm you checked the rows marked "Check this".')
        return redirect('billing:billing_batch', batch_id=batch.id)
    try:
        created = batches.submit_batch(batch, request.user)
    except batches.BatchError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, f'{created} bill{"s" if created != 1 else ""} created. '
                                  'Customers are being told by text message and email. '
                                  f'You can undo this within {BillingBatch.UNDO_HOURS} hours.')
    return redirect('billing:billing_batch', batch_id=batch.id)


@login_required
@require_POST
def discard_billing_batch(request, batch_id):
    _staff_only(request)
    batch = get_object_or_404(BillingBatch, pk=batch_id, status='draft')
    batch.status = 'discarded'
    batch.save(update_fields=['status'])
    messages.success(request, 'The checked sheet was set aside. No bills were created.')
    return redirect('billing:monthly_billing')


@login_required
@require_POST
def undo_billing_batch(request, batch_id):
    _staff_only(request)
    batch = get_object_or_404(BillingBatch, pk=batch_id)
    try:
        removed = batches.undo_batch(batch, request.user)
    except batches.BatchError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, f'{removed} bill{"s" if removed != 1 else ""} removed. '
                                  'Customers were told the bill was cancelled. Upload a corrected sheet '
                                  'to bill them again.')
    return redirect('billing:billing_batch', batch_id=batch.id)
