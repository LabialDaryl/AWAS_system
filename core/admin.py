from django.contrib import admin

from .models import Notification


@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin):
    list_display = ['recipient', 'verb', 'unread', 'timestamp']
    list_filter = ['unread', 'timestamp']
    search_fields = ['recipient__username', 'verb', 'description']
