from django.conf import settings
from django.db import models


class Notification(models.Model):
    """An in-app message for one user (shown in the bell menu).

    Replaces django-notifications-hq, which does not support Django 5.1+.
    """
    recipient = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                                  related_name='app_notifications')
    verb = models.CharField(max_length=255)
    description = models.TextField(blank=True)
    url = models.CharField(max_length=500, blank=True)
    unread = models.BooleanField(default=True)
    timestamp = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ['-timestamp']
        indexes = [models.Index(fields=['recipient', 'unread'], name='core_notif_recipient_unread')]

    def __str__(self):
        return f'{self.recipient} - {self.verb}'

    def mark_as_read(self):
        if self.unread:
            self.unread = False
            self.save(update_fields=['unread'])


def notify(recipients, verb, description='', url=''):
    """Create one unread notification for each recipient (a user, list or queryset)."""
    if hasattr(recipients, 'pk'):
        recipients = [recipients]
    Notification.objects.bulk_create([
        Notification(recipient=user, verb=verb, description=description, url=url)
        for user in recipients
    ])
