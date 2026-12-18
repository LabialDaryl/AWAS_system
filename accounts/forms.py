from django import forms
from django.utils import timezone
from django.contrib.auth.forms import UserCreationForm, AuthenticationForm
from .models import User, MembershipRequest


def _plain_inputs(form, autocomplete):
    """Labels say what to type, so drop placeholder text; help browsers autofill."""
    for name, value in autocomplete.items():
        if name in form.fields:
            attrs = form.fields[name].widget.attrs
            attrs.pop('placeholder', None)
            attrs['autocomplete'] = value
    for name in ('email', 'phone_number'):
        if name in form.fields:
            form.fields[name].widget.input_type = 'email' if name == 'email' else 'tel'


class MembershipRequestForm(forms.ModelForm):
    """Form for water connection membership requests"""
    
    agree_terms = forms.BooleanField(
        required=True,
        label="I have read the Privacy Notice and agree that AWAS may use my personal data for water billing and service"
    )
    
    class Meta:
        model = MembershipRequest
        fields = ['first_name', 'last_name', 'email', 'phone_number', 
                  'purok_number', 'specific_address', 'connection_type']
        widgets = {
            'specific_address': forms.Textarea(attrs={'rows': 3}),
        }
    
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from django.conf import settings
        
        # Apply Bootstrap styling to all fields
        for field_name, field in self.fields.items():
            if field_name == 'agree_terms':
                field.widget.attrs.update({
                    'class': 'form-check-input',
                    'id': f'membership-{field_name}'
                })
            elif field_name == 'specific_address':
                field.widget.attrs.update({
                    'class': 'form-control',
                    'placeholder': 'Enter your complete address',
                    'id': f'membership-{field_name}',
                    'rows': 3
                })
            elif field_name in ['purok_number', 'connection_type']:
                field.widget.attrs.update({
                    'class': 'form-select',
                    'id': f'membership-{field_name}'
                })
            else:
                field.widget.attrs.update({
                    'class': 'form-control',
                    'id': f'membership-{field_name}'
                })
        
        # Specific placeholders and attributes
        _plain_inputs(self, {
            'first_name': 'given-name', 'last_name': 'family-name', 'email': 'email',
            'phone_number': 'tel', 'specific_address': 'street-address',
        })
        self.fields['phone_number'].label = 'Mobile number'
        self.fields['phone_number'].help_text = 'We text you when your request is approved. For example, 0917 123 4567'
        self.fields['purok_number'].label = 'Purok'
        self.fields['specific_address'].label = 'House number and street, or landmark'

        # Set choices for select fields
        self.fields['purok_number'].choices = [('', 'Select Purok')] + list(settings.PUROK_CHOICES)
        self.fields['connection_type'].choices = [('', 'Select Connection Type')] + list(settings.CONNECTION_TYPE_CHOICES)


class UserRegistrationForm(UserCreationForm):
    """Form for staff to create customer accounts"""
    
    class Meta:
        model = User
        fields = ['username', 'first_name', 'last_name', 'email', 'phone_number',
                  'purok_number', 'specific_address', 'connection_type', 'password1', 'password2']
        widgets = {
            'specific_address': forms.Textarea(attrs={'rows': 3}),
        }


class CustomerSelfRegistrationForm(UserCreationForm):
    """Public self-registration form capturing required info and terms agreement"""

    middle_initial = forms.CharField(max_length=1, required=False, label='Middle Initial')
    phone_number = forms.CharField(max_length=15, required=True, label='Contact Number')
    specific_address = forms.CharField(widget=forms.Textarea(attrs={'rows': 2}), required=True)
    connection_type = forms.ChoiceField(choices=(), required=True)
    water_meter_id = forms.CharField(max_length=50, required=True, label='Water Meter ID Number')
    agree_terms = forms.BooleanField(required=True, label='I have read the Privacy Notice and agree that AWAS may use my personal data for water billing and service')

    class Meta:
        model = User
        fields = [
            'first_name', 'middle_initial', 'last_name',
            'username', 'email', 'phone_number',
            'purok_number', 'specific_address', 'connection_type',
            'water_meter_id', 'password1', 'password2'
        ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from django.conf import settings
        # populate choices
        self.fields['purok_number'] = forms.ChoiceField(choices=settings.PUROK_CHOICES, required=True)
        self.fields['connection_type'].choices = settings.CONNECTION_TYPE_CHOICES
        
        # Apply Bootstrap styling to all fields
        for field_name, field in self.fields.items():
            if field_name == 'agree_terms':
                field.widget.attrs.update({
                    'class': 'form-check-input',
                    'id': f'signup-{field_name}'
                })
            elif field_name == 'specific_address':
                field.widget.attrs.update({
                    'class': 'form-control',
                    'placeholder': 'Enter your complete address',
                    'id': f'signup-{field_name}',
                    'rows': 3
                })
            elif field_name in ['purok_number', 'connection_type']:
                field.widget.attrs.update({
                    'class': 'form-select',
                    'id': f'signup-{field_name}'
                })
            else:
                field.widget.attrs.update({
                    'class': 'form-control',
                    'id': f'signup-{field_name}'
                })
        
        # Specific placeholders and attributes
        _plain_inputs(self, {
            'first_name': 'given-name', 'last_name': 'family-name', 'username': 'username',
            'email': 'email', 'phone_number': 'tel', 'specific_address': 'street-address',
            'password1': 'new-password', 'password2': 'new-password', 'middle_initial': 'off',
            'water_meter_id': 'off',
        })
        self.fields['middle_initial'].widget.attrs['maxlength'] = '1'
        self.fields['middle_initial'].label = 'Middle initial'
        self.fields['phone_number'].label = 'Mobile number'
        self.fields['phone_number'].help_text = 'For bill reminders and account notices. For example, 0917 123 4567'
        self.fields['water_meter_id'].label = 'Water meter number'
        self.fields['water_meter_id'].help_text = 'Printed on the meter and on your last bill.'
        self.fields['purok_number'].label = 'Purok'
        self.fields['specific_address'].label = 'House number and street, or landmark'
        self.fields['username'].help_text = 'You use this to sign in. Letters, numbers and @ . + - _ only.'
        self.fields['password2'].label = 'Type the password again'
        self.fields['password2'].help_text = ''

    def clean_water_meter_id(self):
        wm = self.cleaned_data['water_meter_id']
        if User.objects.filter(water_meter_id=wm).exists():
            raise forms.ValidationError('This water meter ID is already registered.')
        return wm

    def save(self, commit=True):
        user = super().save(commit=False)
        user.user_type = 'customer'
        user.is_active = True
        # New members wait for staff/admin approval before they can sign in
        user.is_membership_approved = False
        user.membership_request_date = timezone.now()
        user.privacy_consent_at = timezone.now()
        # cast purok_number to int (ChoiceField returns str)
        try:
            user.purok_number = int(self.cleaned_data.get('purok_number'))
        except Exception:
            pass
        user.specific_address = self.cleaned_data.get('specific_address')
        user.connection_type = self.cleaned_data.get('connection_type')
        user.middle_initial = self.cleaned_data.get('middle_initial') or ''
        user.water_meter_id = self.cleaned_data.get('water_meter_id')
        if commit:
            user.save()
        return user


class UserLoginForm(AuthenticationForm):
    """Custom login form with Bootstrap styling"""
    username = forms.CharField(
        widget=forms.TextInput(attrs={
            'class': 'form-control form-control-lg',
            'id': 'login-username',
            'autocomplete': 'username'
        })
    )
    password = forms.CharField(
        widget=forms.PasswordInput(attrs={
            'class': 'form-control form-control-lg',
            'id': 'login-password',
            'autocomplete': 'current-password'
        })
    )
    
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['username'].widget.attrs.update({
            'class': 'form-control form-control-lg',
            'id': 'login-username',
            'autocomplete': 'username'
        })
        self.fields['password'].widget.attrs.update({
            'class': 'form-control form-control-lg',
            'id': 'login-password',
            'autocomplete': 'current-password'
        })


class UserProfileForm(forms.ModelForm):
    """Form for users to update their profile"""
    
    class Meta:
        model = User
        fields = ['first_name', 'last_name', 'email', 'phone_number', 
                  'specific_address', 'profile_picture']
        widgets = {
            'specific_address': forms.Textarea(attrs={'rows': 3}),
        }


class UserSearchForm(forms.Form):
    """Form for searching registered users"""
    search_query = forms.CharField(
        max_length=100,
        required=False,
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'placeholder': 'Search by name or username...'
        })
    )
    purok_filter = forms.ChoiceField(
        required=False,
        widget=forms.Select(attrs={'class': 'form-control'})
    )
    
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from django.conf import settings
        self.fields['purok_filter'].choices = [('', 'All Puroks')] + list(settings.PUROK_CHOICES)
