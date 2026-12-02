from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('reconciliation', '0040_credenziali_portali_audit'),
    ]

    operations = [
        migrations.AddField(
            model_name='tabacchipreordineriga',
            name='settimane',
            field=models.JSONField(blank=True, default=list),
        ),
    ]
