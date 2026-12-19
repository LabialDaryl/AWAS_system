"""
Monthly billing from a spreadsheet.

1. build_sheet(): an Excel reading sheet, one row per customer to bill, with
   the meter number, name and last reading already filled in.
2. check_sheet(): reads the filled-in sheet and checks every row, saving the
   result as BillingBatchRow (ok / warn / error / skip) with a plain message.
3. submit_batch(): creates the bills for the ok and warn rows and tells each
   customer (in-app, SMS, email).
4. undo_batch(): removes those bills again, within 24 hours and only while
   nobody has paid.

Nothing is billed until staff have seen the check results and pressed submit.
"""
import csv
import io
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.db import transaction
from django.db.models import Avg
from django.utils import timezone

from accounts.models import User
from . import notices
from .models import Bill, BillingBatch, BillingBatchRow, water_charge_for

HEADERS = ['Meter number', 'Customer name', 'Purok', 'Last reading', "This month's reading", 'Notes']
MAX_ROWS = 2000
MAX_FILE_BYTES = 2 * 1024 * 1024

# A reading this many times the customer's usual use (and at least this many m³ more) gets a warning
HIGH_USE_FACTOR = 3
HIGH_USE_MIN_EXTRA = 10


class SheetError(Exception):
    """The file itself cannot be read (wrong type, missing columns...). The message is for staff."""


# ---------------------------------------------------------------- dates and customers

def first_of_month(day):
    return day.replace(day=1)


def default_dates(billing_month):
    """Due on the 15th of the next month; disconnection 7 days after that."""
    next_month = (billing_month.replace(day=28) + timedelta(days=4)).replace(day=1)
    due = next_month.replace(day=15)
    return due, due + timedelta(days=7)


def billable_customers(purok=None):
    qs = User.objects.filter(user_type='customer', is_active=True, is_suspended=False,
                             is_membership_approved=True)
    if purok:
        qs = qs.filter(purok_number=purok)
    return qs.order_by('purok_number', 'last_name', 'first_name')


def not_yet_billed(billing_month, purok=None):
    return billable_customers(purok).exclude(bills__billing_month=billing_month)


def last_bill_before(customer, billing_month):
    return (Bill.objects.filter(customer=customer, billing_month__lt=billing_month)
            .order_by('-billing_month').first())


def usual_use(customer, billing_month):
    """Average m³ of the customer's last 3 bills before this month (None if no bills)."""
    recent = (Bill.objects.filter(customer=customer, billing_month__lt=billing_month)
              .order_by('-billing_month').values_list('water_consumption', flat=True)[:3])
    recent = list(recent)
    return sum(recent) / len(recent) if recent else None


def charge_for(consumption):
    return water_charge_for(consumption, settings.MINIMUM_CUBIC_METERS,
                            Decimal(str(settings.RATE_PER_CUBIC_METER)), Decimal(str(settings.MINIMUM_CHARGE)))


# ---------------------------------------------------------------- 1. the reading sheet

def build_sheet(billing_month, purok=None):
    """Return the reading sheet as .xlsx bytes."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.worksheet.datavalidation import DataValidation

    wb = Workbook()
    ws = wb.active
    ws.title = 'Readings'
    ws.append(HEADERS)
    for cell in ws[1]:
        cell.font = Font(bold=True)
        cell.alignment = Alignment(wrap_text=True, vertical='top')
    fill = PatternFill('solid', fgColor='FFF2CC')  # pale yellow: the only column staff fill in
    ws['E1'].fill = fill

    for customer in not_yet_billed(billing_month, purok):
        last = last_bill_before(customer, billing_month)
        ws.append([customer.water_meter_id or '', customer.get_full_name(), customer.purok_number,
                   float(last.present_reading) if last else None, None, ''])
        ws.cell(row=ws.max_row, column=5).fill = fill

    for col, width in zip('ABCDEF', (16, 30, 8, 14, 18, 30)):
        ws.column_dimensions[col].width = width
    ws.freeze_panes = 'A2'
    # Only numbers (0 or more) can be typed in the reading column
    rule = DataValidation(type='decimal', operator='greaterThanOrEqual', formula1='0', allow_blank=True,
                          showErrorMessage=True, errorTitle='Numbers only',
                          error='Type the number shown on the meter, for example 1234.')
    ws.add_data_validation(rule)
    rule.add(f'E2:E{max(ws.max_row, 2) + 200}')

    help_ws = wb.create_sheet('How to fill in')
    where = f'Purok {purok}' if purok else 'all puroks'
    for line in [
        f'AWAS reading sheet for {billing_month:%B %Y}, {where}.',
        '',
        "1. Read each meter and type the number in the yellow column \"This month's reading\".",
        '2. Leave the reading empty for a meter you could not read. That customer is not billed this time.',
        '3. Do not change the meter numbers. You can add a note in the Notes column.',
        '4. Save the file and upload it on the "Monthly billing" page in AWAS.',
        '5. AWAS checks every row and shows you the results before any bill is created.',
        '',
        'Customers who already have a bill for this month are not in the sheet.',
    ]:
        help_ws.append([line])
    help_ws.column_dimensions['A'].width = 100

    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def sheet_filename(billing_month, purok=None):
    where = f'purok-{purok}' if purok else 'all-puroks'
    return f'awas-readings-{billing_month:%Y-%m}-{where}.xlsx'


# ---------------------------------------------------------------- 2. reading and checking

def _read_rows(uploaded):
    """Yield (row_number, list of cell values) from an .xlsx or .csv upload."""
    name = (uploaded.name or '').lower()
    if uploaded.size > MAX_FILE_BYTES:
        raise SheetError('The file is larger than 2 MB. Upload the reading sheet only.')
    if name.endswith('.xlsx'):
        from openpyxl import load_workbook
        try:
            wb = load_workbook(uploaded, read_only=True, data_only=True)
        except Exception:
            raise SheetError('This file could not be opened. Save it as an Excel workbook (.xlsx) and try again.')
        ws = wb['Readings'] if 'Readings' in wb.sheetnames else wb.worksheets[0]
        for number, row in enumerate(ws.iter_rows(values_only=True), start=1):
            yield number, list(row)
    elif name.endswith('.csv'):
        text = uploaded.read().decode('utf-8-sig', errors='replace')
        for number, row in enumerate(csv.reader(io.StringIO(text)), start=1):
            yield number, row
    else:
        raise SheetError('Upload the reading sheet as an Excel file (.xlsx) or a CSV file (.csv).')


def _find_columns(header):
    cols = {}
    for i, value in enumerate(header):
        text = str(value or '').strip().lower()
        if 'meter' in text and 'meter' not in cols:
            cols['meter'] = i
        elif 'name' in text:
            cols['name'] = i
        elif 'last' in text or 'previous' in text:
            cols['previous'] = i
        elif 'this month' in text or 'present' in text or 'new reading' in text:
            cols['present'] = i
    return cols


def _cell(row, cols, key):
    i = cols.get(key)
    return row[i] if i is not None and i < len(row) else None


def _number(value):
    """Decimal from a cell, None if blank; raises ValueError if not a number."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    try:
        number = Decimal(str(value).replace(',', '').strip())
    except InvalidOperation:
        raise ValueError
    if not number.is_finite():
        raise ValueError
    return number


def _fmt(n):
    return f'{n:,.0f}' if n == n.to_integral_value() else f'{n:,.2f}'


def check_sheet(batch, uploaded):
    """Read the upload and save one checked BillingBatchRow per sheet row."""
    rows = _read_rows(uploaded)
    cols = None
    for number, row in rows:
        found = _find_columns(row)
        if 'meter' in found and 'present' in found:
            cols = found
            break
        if number >= 5:
            break
    if cols is None:
        raise SheetError("The sheet needs the columns \"Meter number\" and \"This month's reading\". "
                         'Download a new reading sheet from this page and use that.')

    month_name = f'{batch.billing_month:%B %Y}'
    customers = {u.water_meter_id.strip().upper(): u
                 for u in User.objects.filter(user_type='customer').exclude(water_meter_id__isnull=True)
                 .exclude(water_meter_id='')}
    already_billed = set(Bill.objects.filter(billing_month=batch.billing_month)
                         .values_list('customer_id', flat=True))
    seen = {}
    checked = []

    for number, row in rows:
        if len(checked) >= MAX_ROWS:
            raise SheetError(f'The sheet has more than {MAX_ROWS} rows. Split it by purok.')
        meter = str(_cell(row, cols, 'meter') or '').strip()
        name = str(_cell(row, cols, 'name') or '').strip()
        raw_present = _cell(row, cols, 'present')
        present_text = '' if raw_present is None else str(raw_present).strip()
        if not meter and not name and not present_text:
            continue  # empty row

        r = BillingBatchRow(batch=batch, row_number=number, meter_id=meter[:50], name=name[:200],
                            present_reading_text=present_text[:50])
        checked.append(r)
        warnings = []

        def fail(message, status='error'):
            r.status, r.message = status, message

        if not meter:
            fail('No meter number in this row.')
            continue
        customer = customers.get(meter.upper())
        if customer is None:
            fail(f'No customer has meter number {meter}. Check the number.')
            continue
        r.customer = customer
        if meter.upper() in seen:
            fail(f'This meter is already on row {seen[meter.upper()]}. Keep only one row per meter.')
            continue
        seen[meter.upper()] = number
        if customer.is_suspended or not customer.is_active:
            fail('This account is suspended, so it cannot be billed.')
            continue
        if not customer.is_membership_approved:
            fail('This account is still waiting for approval.')
            continue
        if customer.id in already_billed:
            fail(f'Already has a bill for {month_name}.')
            continue

        try:
            present = _number(raw_present)
        except ValueError:
            fail(f'"{present_text}" is not a number. Type only the meter reading, for example 1234.')
            continue
        if present is None:
            fail('No reading entered. This customer will not be billed this time.', status='skip')
            continue
        if present < 0:
            fail('The reading cannot be below zero.')
            continue

        last = last_bill_before(customer, batch.billing_month)
        try:
            sheet_previous = _number(_cell(row, cols, 'previous'))
        except ValueError:
            sheet_previous = None
        if last:
            previous = last.present_reading
            if sheet_previous is not None and sheet_previous != previous:
                warnings.append(f'The sheet says the last reading was {_fmt(sheet_previous)}, but the last bill '
                                f'says {_fmt(previous)}. AWAS uses {_fmt(previous)}.')
        else:
            previous = sheet_previous if sheet_previous is not None else Decimal(0)
            warnings.append(f'First bill for this customer. Last reading used: {_fmt(previous)}.')

        r.previous_reading, r.present_reading = previous, present
        if present < previous:
            fail(f'Lower than the last reading ({_fmt(previous)}). Check the meter and the number typed.')
            continue

        used = present - previous
        r.consumption, r.amount = used, charge_for(used)
        usual = usual_use(customer, batch.billing_month)
        if used == 0:
            warnings.append('No water used since the last reading. Check that the meter works.')
        elif usual and used >= usual * HIGH_USE_FACTOR and used - usual >= HIGH_USE_MIN_EXTRA:
            warnings.append(f'About {used / usual:.0f} times the usual use ({_fmt(Decimal(usual))} m³). '
                            'Check the reading; there may be a leak.')
        if batch.purok_number and customer.purok_number != batch.purok_number:
            warnings.append(f'This customer is in Purok {customer.purok_number}, not Purok {batch.purok_number}.')

        r.status = 'warn' if warnings else 'ok'
        r.message = ' '.join(warnings)

    if not checked:
        raise SheetError('The sheet has no rows to bill. Type the readings in the yellow column and upload it again.')
    BillingBatchRow.objects.bulk_create(checked)
    return checked


# ---------------------------------------------------------------- 3. create the bills

class BatchError(Exception):
    pass


def submit_batch(batch, user):
    """Create one bill per ok/warn row. Returns the number of bills created."""
    with transaction.atomic():
        batch = BillingBatch.objects.select_for_update().get(pk=batch.pk)
        if batch.status != 'draft':
            raise BatchError('These bills were already created.')
        created = 0
        for row in batch.rows.filter(status__in=['ok', 'warn']).select_related('customer'):
            # Another staff member may have billed this customer since the check
            if Bill.objects.filter(customer=row.customer, billing_month=batch.billing_month).exists():
                row.status = 'error'
                row.message = f'Already has a bill for {batch.billing_month:%B %Y} (created after the check).'
                row.save(update_fields=['status', 'message'])
                continue
            bill = Bill.objects.create(
                customer=row.customer, billing_month=batch.billing_month, due_date=batch.due_date,
                disconnection_date=batch.disconnection_date, previous_reading=row.previous_reading,
                present_reading=row.present_reading, created_by=user, batch=batch)
            row.bill = bill
            row.save(update_fields=['bill'])
            notices.bill_ready(bill)  # SMS and email go out after the commit
            created += 1
        batch.status = 'submitted'
        batch.submitted_at = timezone.now()
        batch.save(update_fields=['status', 'submitted_at'])
    return created


# ---------------------------------------------------------------- 4. undo

def undo_batch(batch, user):
    """Remove the bills this batch created. Returns the number removed."""
    with transaction.atomic():
        batch = BillingBatch.objects.select_for_update().get(pk=batch.pk)
        reason = batch.undo_blocker()
        if reason:
            raise BatchError(reason)
        bills = list(batch.bills.select_related('customer'))
        for bill in bills:
            notices.bill_cancelled(bill)
        # Payments that were only started (never paid) go with the bill
        Bill.objects.filter(pk__in=[b.pk for b in bills]).delete()
        batch.status = 'undone'
        batch.undone_at = timezone.now()
        batch.undone_by = user
        batch.save(update_fields=['status', 'undone_at', 'undone_by'])
    return len(bills)
