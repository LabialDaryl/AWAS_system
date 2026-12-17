"""Every Django admin page must open without an error (catches upgrade breakage)."""
from django.test import TestCase
from django.contrib import admin
from django.urls import reverse
from django.contrib.auth import get_user_model

class AdminSmoke(TestCase):
    def test_every_admin_page_renders(self):
        U = get_user_model()
        boss = U.objects.create_superuser('boss', 'boss@example.com', 'pw-12345', user_type='admin')
        self.client.force_login(boss)
        bad = []
        pages = [reverse('admin:index')]
        request = self.client.request().wsgi_request
        request.user = boss
        for model, model_admin in admin.site._registry.items():
            o = model._meta
            pages.append(reverse(f'admin:{o.app_label}_{o.model_name}_changelist'))
            if model_admin.has_add_permission(request):  # audit logs can't be added by hand
                pages.append(reverse(f'admin:{o.app_label}_{o.model_name}_add'))
        pages.append(reverse('admin:accounts_user_change', args=[boss.pk]))
        for url in pages:
            r = self.client.get(url)
            if r.status_code != 200:
                bad.append((url, r.status_code))
        self.assertEqual(bad, [])
