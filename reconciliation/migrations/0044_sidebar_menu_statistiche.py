from django.db import migrations


def add_statistiche(apps, schema_editor):
    """I menu salvati prima di Statistiche la vedevano solo perché veniva reinserita in lettura."""
    UserProfile = apps.get_model('reconciliation', 'UserProfile')
    for profile in UserProfile.objects.all():
        menu = list(profile.sidebar_menu or [])
        if not menu or 'statistiche' in menu:
            continue
        if 'ordini' in menu:
            menu.insert(menu.index('ordini') + 1, 'statistiche')
        else:
            menu.append('statistiche')
        profile.sidebar_menu = menu
        profile.save(update_fields=['sidebar_menu'])


class Migration(migrations.Migration):

    dependencies = [
        ('reconciliation', '0043_department_utile_pct'),
    ]

    operations = [
        migrations.RunPython(add_statistiche, migrations.RunPython.noop),
    ]
