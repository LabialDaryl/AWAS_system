"""
Copy notifications from the old django-notifications-hq table into core.Notification.

Raw SQL is used because the old app is no longer installed. If the old table
does not exist (a fresh database), there is nothing to copy. The old table is
left in place; it can be dropped later once the copy has been checked.
"""
from django.db import migrations

OLD_TABLE = 'notifications_notification'


def copy_old(apps, schema_editor):
    connection = schema_editor.connection
    if OLD_TABLE not in connection.introspection.table_names():
        return
    Notification = apps.get_model('core', 'Notification')
    User = apps.get_model('accounts', 'User')
    user_ids = set(User.objects.values_list('pk', flat=True))

    with connection.cursor() as cursor:
        cursor.execute(
            f'SELECT recipient_id, verb, description, unread, timestamp '
            f'FROM {OLD_TABLE} WHERE deleted = %s ORDER BY id', [False])
        rows = cursor.fetchall()

    new = [Notification(recipient_id=rid, verb=verb or '', description=desc or '', unread=bool(unread))
           for rid, verb, desc, unread, ts in rows if rid in user_ids]
    created = Notification.objects.bulk_create(new)
    # keep the original times (auto_now_add sets "now" on create)
    for obj, row in zip(created, [r for r in rows if r[0] in user_ids]):
        obj.timestamp = row[4]
    Notification.objects.bulk_update(created, ['timestamp'])


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0001_notification'),
        ('accounts', '0006_approve_existing_customers'),
    ]

    operations = [
        migrations.RunPython(copy_old, migrations.RunPython.noop),
    ]
