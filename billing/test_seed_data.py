from io import StringIO

from django.core.management import call_command
from django.test import TestCase

from billing.models import Bill


class SeedDataTest(TestCase):
    """seed_data must work on an empty database and leave consistent data."""

    def test_seed_on_empty_database(self):
        call_command('seed_data', stdout=StringIO())
        self.assertGreater(Bill.objects.count(), 0)
        out = StringIO()
        call_command('check_billing_data', stdout=out)
        self.assertIn('Problems found: 0.', out.getvalue())
