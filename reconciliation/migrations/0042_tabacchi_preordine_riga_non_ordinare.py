from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('reconciliation', '0041_tabacchi_preordine_riga_settimane'),
    ]

    operations = [
        migrations.AddField(
            model_name='tabacchipreordineriga',
            name='non_ordinare',
            field=models.BooleanField(
                default=False,
                help_text="Se attivo, la proposta automatica resta a 0; l'operatore ordina solo a mano.",
            ),
        ),
    ]
