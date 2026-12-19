from django import forms
from .models import Bill, WaterUpdate
from accounts.models import User


def check_bill_dates(form, billing_month, due_date, disconnection_date):
    """Due date must not be before the billing month; disconnection not before the due date."""
    if billing_month and due_date and due_date < billing_month:
        form.add_error('due_date', 'The due date cannot be before the billing month.')
    if due_date and disconnection_date and disconnection_date < due_date:
        form.add_error('disconnection_date', 'The disconnection date cannot be before the due date.')


class BillCreateForm(forms.ModelForm):
    """Form for staff to create monthly bills"""
    
    class Meta:
        model = Bill
        fields = ['customer', 'billing_month', 'due_date', 'disconnection_date',
                  'previous_reading', 'present_reading']
        widgets = {
            'billing_month': forms.DateInput(attrs={'type': 'date'}),
            'due_date': forms.DateInput(attrs={'type': 'date'}),
            'disconnection_date': forms.DateInput(attrs={'type': 'date'}),
        }
    
    def __init__(self, *args, **kwargs):
        purok = kwargs.pop('purok', None)
        without_bill_this_month = kwargs.pop('without_bill_this_month', False)
        super().__init__(*args, **kwargs)
        # Only show active customers (and optionally filter by purok)
        qs = User.objects.filter(
            user_type='customer',
            is_active=True,
            is_suspended=False,
            is_membership_approved=True,  # members waiting for approval can't be billed yet
        )
        if purok:
            qs = qs.filter(purok_number=purok)
        if without_bill_this_month:
            from django.utils import timezone
            from datetime import timedelta
            current_month = timezone.now().date().replace(day=1)
            next_month = (current_month + timedelta(days=32)).replace(day=1)
            qs = qs.exclude(
                bills__billing_month__gte=current_month,
                bills__billing_month__lt=next_month
            )
        self.fields['customer'].queryset = qs.order_by('last_name', 'first_name')

    def clean(self):
        cleaned_data = super().clean()
        prev = cleaned_data.get('previous_reading')
        pres = cleaned_data.get('present_reading')
        if prev is not None and pres is not None and pres < prev:
            self.add_error('present_reading', 'Present reading cannot be less than previous reading.')
        check_bill_dates(self, cleaned_data.get('billing_month'), cleaned_data.get('due_date'),
                         cleaned_data.get('disconnection_date'))
        return cleaned_data


class BillUpdateForm(forms.ModelForm):
    """Form for staff to update bills"""
    
    class Meta:
        model = Bill
        fields = ['present_reading', 'due_date', 'disconnection_date']
        widgets = {
            'due_date': forms.DateInput(attrs={'type': 'date'}),
            'disconnection_date': forms.DateInput(attrs={'type': 'date'}),
        }

    def clean(self):
        cleaned_data = super().clean()
        pres = cleaned_data.get('present_reading')
        if pres is not None and getattr(self, 'instance', None) and self.instance.previous_reading is not None:
            if pres < self.instance.previous_reading:
                self.add_error('present_reading', f'Present reading cannot be less than previous reading ({self.instance.previous_reading}).')
        check_bill_dates(self, self.instance.billing_month, cleaned_data.get('due_date'),
                         cleaned_data.get('disconnection_date'))
        return cleaned_data


class BillFilterForm(forms.Form):
    """Form for filtering bills"""
    
    payment_status = forms.ChoiceField(
        required=False,
        choices=[('', 'All Status')] + Bill.PAYMENT_STATUS_CHOICES,
        widget=forms.Select(attrs={'class': 'form-control'})
    )
    
    purok = forms.ChoiceField(
        required=False,
        widget=forms.Select(attrs={'class': 'form-control'})
    )
    
    month = forms.DateField(
        required=False,
        widget=forms.DateInput(attrs={'type': 'month', 'class': 'form-control'})
    )
    
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from django.conf import settings
        self.fields['purok'].choices = [('', 'All Puroks')] + list(settings.PUROK_CHOICES)


class WaterUpdateForm(forms.ModelForm):
    """Form for staff to post water updates"""
    send_to_all = forms.BooleanField(
        required=False,
        initial=True,
        label='Send to all puroks'
    )

    class Meta:
        model = WaterUpdate
        fields = ['update_type', 'content', 'priority', 'target_puroks', 'is_active']
        widgets = {
            'content': forms.Textarea(attrs={'rows': 5}),
            'target_puroks': forms.TextInput(attrs={
                'placeholder': 'e.g., 1,2,3 or leave blank for all puroks'
            }),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Replace the free-text title with a type selector
        base_choices = [
            ('Announcements', 'Announcements'),
            ('Emergency', 'Emergency'),
            ('Maintenance', 'Maintenance'),
        ]

        # Ensure existing non-standard titles remain selectable on edit by mapping to update_type
        instance_type = getattr(getattr(self, 'instance', None), 'update_type', None)
        choices = list(base_choices)
        if instance_type and instance_type not in dict(base_choices):
            choices.append((instance_type, instance_type))

        self.fields['update_type'] = forms.ChoiceField(
            choices=choices,
            label='Type',
            widget=forms.Select(attrs={'class': 'form-select'})
        )

        # Initialize send_to_all based on existing target_puroks
        if getattr(self.instance, 'pk', None):
            self.fields['send_to_all'].initial = not bool(getattr(self.instance, 'target_puroks', '').strip())

    def clean(self):
        cleaned = super().clean()
        send_all = cleaned.get('send_to_all')
        target = (cleaned.get('target_puroks') or '').strip()

        if send_all:
            # Clear target_puroks to mean all
            cleaned['target_puroks'] = ''
        else:
            # Validate specific puroks list
            if not target:
                self.add_error('target_puroks', 'Specify at least one purok or choose "Send to all puroks".')
            else:
                # Ensure values are comma-separated digits 1..8 (but do not enforce range strictly here)
                parts = [p.strip() for p in target.split(',') if p.strip()]
                if not all(part.isdigit() for part in parts):
                    self.add_error('target_puroks', 'Puroks must be numbers separated by commas, e.g., 1,2,3.')
                cleaned['target_puroks'] = ','.join(parts)
        return cleaned


class BillingBatchForm(forms.Form):
    """Month, purok and dates for a reading sheet; optionally the filled-in file."""
    billing_month = forms.CharField(
        label='Month to bill', widget=forms.TextInput(attrs={'type': 'month'}),
        help_text='The month the meters were read for.')
    purok = forms.TypedChoiceField(
        label='Purok', coerce=int, empty_value=None, required=False,
        help_text='Choose one purok to work through the barangay one area at a time.')
    due_date = forms.DateField(
        label='Due date', required=False, widget=forms.DateInput(attrs={'type': 'date'}),
        help_text='Leave empty to use the 15th of the next month.')
    disconnection_date = forms.DateField(
        label='Disconnection date', required=False, widget=forms.DateInput(attrs={'type': 'date'}),
        help_text='Leave empty to use 7 days after the due date.')
    sheet = forms.FileField(
        label='Filled-in reading sheet',
        help_text='The Excel file (.xlsx) with this month\'s readings typed in.')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from django.conf import settings
        self.fields['purok'].choices = [('', 'All puroks')] + list(settings.PUROK_CHOICES)

    def clean_billing_month(self):
        from datetime import date
        value = self.cleaned_data['billing_month'].strip()
        try:
            year, month = (int(part) for part in value.split('-')[:2])
            return date(year, month, 1)
        except (ValueError, TypeError):
            raise forms.ValidationError('Choose the month, for example December 2026.')

    def clean(self):
        from .batches import default_dates
        cleaned = super().clean()
        month = cleaned.get('billing_month')
        if month:
            due, disconnect = default_dates(month)
            cleaned['due_date'] = cleaned.get('due_date') or due
            if not cleaned.get('disconnection_date'):
                cleaned['disconnection_date'] = cleaned['due_date'] + (disconnect - due)
            check_bill_dates(self, month, cleaned['due_date'], cleaned['disconnection_date'])
        return cleaned
