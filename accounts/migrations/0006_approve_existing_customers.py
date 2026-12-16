"""
Sign-in now requires membership approval. Customers who already had accounts
before this change are treated as approved, so nobody using the system today is
locked out. Only accounts created from now on wait for staff/admin approval.
"""
from django.db import migrations


def approve_existing(apps, schema_editor):
    User = apps.get_model('accounts', 'User')
    User.objects.filter(user_type='customer', is_membership_approved=False).update(
        is_membership_approved=True)


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0005_privacy_consent'),
    ]

    operations = [
        migrations.RunPython(approve_existing, migrations.RunPython.noop),
    ]
