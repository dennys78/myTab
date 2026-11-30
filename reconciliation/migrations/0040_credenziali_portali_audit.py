from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ('reconciliation', '0039_portale_giornata'),
    ]

    operations = [
        migrations.CreateModel(
            name='CredenzialiPortaliAudit',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('portale', models.CharField(choices=[('logista', 'Logista'), ('lotterie', 'Portale lotterie')], max_length=16)),
                ('esito', models.CharField(choices=[
                    ('ok', 'Accesso riuscito'),
                    ('login_fallito', 'Accesso portale fallito'),
                    ('password_mytaba_errata', 'Password myTaba errata'),
                    ('servizio_errore', 'Errore servizio'),
                    ('rate_limit', 'Rate limit'),
                    ('validazione', 'Validazione'),
                ], max_length=32)),
                ('creato_il', models.DateTimeField(auto_now_add=True)),
                ('user', models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name='credenziali_portali_audit',
                    to=settings.AUTH_USER_MODEL,
                )),
            ],
            options={
                'verbose_name': 'Audit credenziali portali',
                'verbose_name_plural': 'Audit credenziali portali',
                'ordering': ['-creato_il', '-id'],
            },
        ),
        migrations.AddIndex(
            model_name='credenzialiportaliaudit',
            index=models.Index(fields=['user', 'creato_il'], name='reconciliat_user_id_credpor_idx'),
        ),
    ]
