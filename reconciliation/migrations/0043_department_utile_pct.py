from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('reconciliation', '0042_tabacchi_preordine_riga_non_ordinare'),
    ]

    operations = [
        migrations.AddField(
            model_name='department',
            name='utile_pct',
            field=models.DecimalField(
                decimal_places=2,
                default=0,
                help_text='Percentuale di utile sul venduto del reparto.',
                max_digits=5,
                verbose_name='% Utile',
            ),
        ),
    ]
