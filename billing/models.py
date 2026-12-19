from django.db import models
from django.conf import settings
from django.utils import timezone
from datetime import timedelta
from decimal import Decimal


def water_charge_for(consumption, minimum_m3, rate, minimum_charge):
    """The charge for a month's water: the minimum charge covers the first
    minimum_m3 cubic meters, then each extra m³ costs `rate`."""
    consumption, minimum_m3 = Decimal(consumption), Decimal(minimum_m3)
    if consumption <= minimum_m3:
        return Decimal(minimum_charge)
    return Decimal(minimum_charge) + (consumption - minimum_m3) * Decimal(rate)


class Bill(models.Model):
    """Model for monthly water bills"""
    
    PAYMENT_STATUS_CHOICES = [
        ('unpaid', 'Unpaid'),
        ('paid', 'Paid'),
        ('overdue', 'Overdue'),
        ('partially_paid', 'Partially Paid'),
    ]
    
    customer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='bills'
    )
    
    # Billing period
    billing_month = models.DateField()
    due_date = models.DateField()
    disconnection_date = models.DateField()
    
    # Water consumption
    previous_reading = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    present_reading = models.DecimalField(max_digits=10, decimal_places=2)
    water_consumption = models.DecimalField(max_digits=10, decimal_places=2, editable=False)
    
    # Billing amounts
    minimum_cubic_meters = models.DecimalField(
        max_digits=10, 
        decimal_places=2, 
        default=settings.MINIMUM_CUBIC_METERS
    )
    rate_per_cubic_meter = models.DecimalField(
        max_digits=10, 
        decimal_places=2, 
        default=settings.RATE_PER_CUBIC_METER
    )
    minimum_charge = models.DecimalField(
        max_digits=10, 
        decimal_places=2, 
        default=settings.MINIMUM_CHARGE
    )
    
    # Calculated amounts
    water_charge = models.DecimalField(max_digits=10, decimal_places=2, editable=False)
    total_amount = models.DecimalField(max_digits=10, decimal_places=2, editable=False)
    amount_paid = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    balance = models.DecimalField(max_digits=10, decimal_places=2, editable=False)
    
    # Status
    payment_status = models.CharField(
        max_length=20, 
        choices=PAYMENT_STATUS_CHOICES, 
        default='unpaid'
    )
    is_overdue = models.BooleanField(default=False)
    
    # Metadata
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name='created_bills'
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    # Set when the bill came from a spreadsheet upload (lets staff undo the batch)
    batch = models.ForeignKey('BillingBatch', on_delete=models.SET_NULL, null=True, blank=True,
                              related_name='bills')
    # Reminders already sent, so the daily job sends each one only once
    due_reminder_sent_at = models.DateTimeField(null=True, blank=True, editable=False)
    disconnection_notice_sent_at = models.DateTimeField(null=True, blank=True, editable=False)

    class Meta:
        ordering = ['-billing_month']
        constraints = [
            models.UniqueConstraint(fields=['customer', 'billing_month'], name='bill_one_per_customer_month'),
            models.CheckConstraint(condition=models.Q(amount_paid__gte=0), name='bill_amount_paid_not_negative'),
            models.CheckConstraint(
                condition=models.Q(previous_reading__gte=0) & models.Q(present_reading__gte=models.F('previous_reading')),
                name='bill_readings_valid'),
        ]
        indexes = [models.Index(fields=['payment_status', 'due_date'], name='bill_status_due_idx')]
    
    def __str__(self):
        return f"{self.customer.get_full_name()} - {self.billing_month.strftime('%B %Y')}"
    
    def save(self, *args, **kwargs):
        # Ensure Decimal arithmetic throughout
        prev = Decimal(self.previous_reading or 0)
        pres = Decimal(self.present_reading or 0)
        min_cm = Decimal(self.minimum_cubic_meters or 0)
        rate = Decimal(self.rate_per_cubic_meter or 0)
        min_charge = Decimal(self.minimum_charge or 0)
        paid = Decimal(self.amount_paid or 0)

        # Calculate water consumption
        self.water_consumption = pres - prev
        
        # Calculate water charge
        self.water_charge = water_charge_for(self.water_consumption, min_cm, rate, min_charge)
        
        # Calculate total amount (no penalties)
        self.total_amount = Decimal(self.water_charge)
        
        # Calculate balance
        self.balance = Decimal(self.total_amount) - paid
        
        # Status always follows the balance and the due date:
        # paid > overdue (past due, money still owed, even if partly paid) > partially paid > unpaid
        self.payment_status = self.expected_status(self.balance, paid)
        self.is_overdue = self.payment_status == 'overdue'
        
        super().save(*args, **kwargs)
    
    def expected_status(self, balance, paid, today=None):
        today = today or timezone.localdate()
        if balance <= 0:
            return 'paid'
        if self.due_date and today > self.due_date:
            return 'overdue'
        if paid > 0:
            return 'partially_paid'
        return 'unpaid'

    @property
    def excess_cubic_meters(self):
        """Water used above the minimum, in m³ (0 if within the minimum)."""
        return max(Decimal(self.water_consumption or 0) - Decimal(self.minimum_cubic_meters or 0), Decimal(0))

    @property
    def excess_charge(self):
        """The part of the bill for water above the minimum."""
        return Decimal(self.water_charge or 0) - Decimal(self.minimum_charge or 0)

    @property
    def is_due_soon(self):
        """Check if bill is due within notification period"""
        days_until_due = (self.due_date - timezone.now().date()).days
        return 0 < days_until_due <= settings.NOTIFICATION_DAYS_BEFORE_DUE
    
    @property
    def is_disconnection_soon(self):
        """Check if disconnection is imminent"""
        days_until_disconnection = (self.disconnection_date - timezone.now().date()).days
        return 0 < days_until_disconnection <= settings.NOTIFICATION_DAYS_BEFORE_DISCONNECTION


class WaterUpdate(models.Model):
    """Model for water service updates and announcements"""
    
    TYPE_CHOICES = [
        ('Announcements', 'Announcements'),
        ('Emergency', 'Emergency'),
        ('Maintenance', 'Maintenance'),
    ]

    PRIORITY_CHOICES = [
        ('low', 'Low'),
        ('medium', 'Medium'),
        ('high', 'High'),
        ('urgent', 'Urgent'),
    ]
    
    # Kept for compatibility; prefer using update_type going forward
    title = models.CharField(max_length=200, blank=True)
    update_type = models.CharField(max_length=20, choices=TYPE_CHOICES, default='Announcements')
    content = models.TextField()
    priority = models.CharField(max_length=10, choices=PRIORITY_CHOICES, default='medium')
    
    # Targeting
    target_puroks = models.CharField(
        max_length=50,
        blank=True,
        help_text="Comma-separated purok numbers (e.g., 1,2,3) or leave blank for all"
    )
    
    # Metadata
    posted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='water_updates'
    )
    posted_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    is_active = models.BooleanField(default=True)
    
    class Meta:
        ordering = ['-posted_at']
    
    def __str__(self):
        return f"{self.title} - {self.get_priority_display()}"
    
    def get_target_puroks_list(self):
        """Return list of target purok numbers"""
        if not self.target_puroks:
            return list(range(1, 9))  # All puroks
        return [int(p.strip()) for p in self.target_puroks.split(',') if p.strip().isdigit()]


class BillingBatch(models.Model):
    """One spreadsheet of meter readings uploaded by staff to bill many customers at once.

    draft -> submitted (bills created) -> undone (bills removed, within UNDO_HOURS
    and only while nobody has paid). A draft can be replaced by uploading again.
    """
    UNDO_HOURS = 24

    STATUS_CHOICES = [
        ('draft', 'Checked, not yet billed'),
        ('submitted', 'Bills created'),
        ('undone', 'Undone'),
        ('discarded', 'Discarded'),
    ]

    billing_month = models.DateField(help_text='First day of the month being billed')
    due_date = models.DateField()
    disconnection_date = models.DateField()
    purok_number = models.IntegerField(null=True, blank=True, help_text='Empty means all puroks')
    file_name = models.CharField(max_length=255, blank=True)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='draft')

    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                                   related_name='billing_batches')
    created_at = models.DateTimeField(auto_now_add=True)
    submitted_at = models.DateTimeField(null=True, blank=True)
    undone_at = models.DateTimeField(null=True, blank=True)
    undone_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                                  blank=True, related_name='undone_billing_batches')

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        where = f'Purok {self.purok_number}' if self.purok_number else 'All puroks'
        return f'{self.billing_month:%B %Y} · {where} · {self.get_status_display()}'

    @property
    def undo_deadline(self):
        return self.submitted_at + timedelta(hours=self.UNDO_HOURS) if self.submitted_at else None

    def undo_blocker(self):
        """Why this batch cannot be undone, in plain words; '' if it can."""
        if self.status != 'submitted':
            return 'Only a batch whose bills were created can be undone.'
        if timezone.now() > self.undo_deadline:
            return f'Bills can only be undone within {self.UNDO_HOURS} hours of creating them.'
        paid = self.bills.filter(
            models.Q(amount_paid__gt=0)
            | models.Q(payments__payment_status__in=['pending_verification', 'completed', 'success', 'refunded'])
            | models.Q(payment_proofs__isnull=False)
        ).distinct().count()
        if paid:
            return (f'{paid} customer{"s have" if paid > 1 else " has"} already paid or sent a receipt. '
                    'Fix those bills one by one instead.')
        return ''

    def counts(self):
        rows = list(self.rows.values_list('status', flat=True))
        return {key: rows.count(key) for key, _ in BillingBatchRow.STATUS_CHOICES}


class BillingBatchRow(models.Model):
    """One line of an uploaded reading sheet, with the result of checking it."""
    STATUS_CHOICES = [
        ('ok', 'Ready'),
        ('warn', 'Check this'),
        ('error', 'Cannot bill'),
        ('skip', 'No reading'),
    ]

    batch = models.ForeignKey(BillingBatch, on_delete=models.CASCADE, related_name='rows')
    row_number = models.PositiveIntegerField(help_text='Row in the spreadsheet')
    meter_id = models.CharField(max_length=50, blank=True)
    name = models.CharField(max_length=200, blank=True, help_text='Name as written in the sheet')
    customer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                 related_name='+')
    previous_reading = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    present_reading = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    present_reading_text = models.CharField(max_length=50, blank=True, help_text='As typed in the sheet')
    consumption = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    amount = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    status = models.CharField(max_length=5, choices=STATUS_CHOICES)
    message = models.CharField(max_length=300, blank=True)
    bill = models.ForeignKey(Bill, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')

    class Meta:
        ordering = ['row_number']

    @property
    def billable(self):
        return self.status in ('ok', 'warn')
