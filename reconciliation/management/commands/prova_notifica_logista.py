import json
import urllib.error
import urllib.request

from django.core.management.base import BaseCommand, CommandError

from reconciliation import logista_telegram
from reconciliation.logista_service import N8N_TIMEOUT, n8n_tabacchi_config
from reconciliation.models import Company, TabaUnoAgent

TESTO = '🧪 Test notifica ordine Logista'
TESTO_N8N = '🧪 Prova notifica ordine tabacchi da myTaba'


class Command(BaseCommand):
    help = (
        'Invia un messaggio di prova sul canale usato dai job Logista '
        '(n8n/ARLO se configurato, altrimenti bot Telegram myTaba) e stampa l\'esito.'
    )

    def add_arguments(self, parser):
        parser.add_argument('--company', type=int, help='ID azienda (default: quella con l\'agente TabaUno)')

    def _company(self, company_id):
        if company_id:
            company = Company.objects.filter(id=company_id).first()
            if not company:
                raise CommandError(f'Azienda {company_id} inesistente.')
            return company
        agente = TabaUnoAgent.objects.select_related('company').order_by('id').first()
        if agente:
            return agente.company
        return Company.objects.order_by('id').first()

    def _prova_n8n(self, url: str, token: str) -> None:
        self.stdout.write(f'Canale: n8n ({url})')
        richiesta = urllib.request.Request(
            url,
            data=json.dumps({'evento': 'prova', 'testo': TESTO_N8N}).encode('utf-8'),
            headers={
                'Content-Type': 'application/json',
                'x-api-key': token,
                'User-Agent': 'myTaba-Tabacchi/1.0',
            },
            method='POST',
        )
        try:
            with urllib.request.urlopen(richiesta, timeout=N8N_TIMEOUT) as response:
                response.read()
                http = getattr(response, 'status', 200)
        except urllib.error.HTTPError as exc:
            raise CommandError(f'Notifica n8n NON consegnata: HTTP {exc.code}') from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise CommandError(f'Notifica n8n NON consegnata: {type(exc).__name__}') from exc
        self.stdout.write(self.style.SUCCESS(f'Notifica n8n consegnata (HTTP {http}).'))

    def handle(self, *args, **options):
        company = self._company(options.get('company'))
        self.stdout.write(f'Azienda: {company} (id {company.id if company else "-"})')
        n8n_url, n8n_token = n8n_tabacchi_config()
        self.stdout.write(f"Webhook n8n tabacchi: {'impostato' if n8n_url else 'non impostato'}")
        if n8n_url:
            self._prova_n8n(n8n_url, n8n_token)
            return

        esito = logista_telegram.notifica(company, TESTO, etichetta='prova')
        self.stdout.write(f"Token bot: {esito['fonte_token'] or 'ASSENTE'}")
        self.stdout.write(f"Chat: {esito['chat']} ({esito['fonte_chat'] or '-'})")
        for tentativo in esito['tentativi']:
            self.stdout.write(
                f"  chat {tentativo['chat']} {tentativo['metodo']}: "
                f"{'OK' if tentativo['ok'] else 'FALLITA'} HTTP {tentativo['http'] or '-'} {tentativo['dettaglio']}"
            )
        if esito['ok']:
            self.stdout.write(self.style.SUCCESS(f"Notifica consegnata a {esito['consegnate']} chat."))
        else:
            raise CommandError(f"Notifica NON consegnata: {esito.get('motivo', 'motivo sconosciuto')}")
