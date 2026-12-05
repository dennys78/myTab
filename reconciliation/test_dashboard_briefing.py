from datetime import date
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase

from reconciliation.dashboard_briefing import (
    build_briefing,
    classify_andamento,
    item_incassato,
    period_windows,
    _is_excluded_dept,
)
from reconciliation.models import CashClosure, CashClosureItem, Company


class DashboardBriefingUnitTests(TestCase):
    def test_classify_andamento(self):
        self.assertEqual(classify_andamento(5), 'in_crescita')
        self.assertEqual(classify_andamento(-5), 'in_calo')
        self.assertEqual(classify_andamento(1), 'stabile')
        self.assertEqual(classify_andamento(None), 'stabile')

    def test_servizi_esclusi_da_andamento(self):
        self.assertTrue(_is_excluded_dept('Mooney'))
        self.assertTrue(_is_excluded_dept('LIS'))
        self.assertTrue(_is_excluded_dept('Pagamento Fornitori'))
        self.assertTrue(_is_excluded_dept('PAG FORNITORI'))
        self.assertFalse(_is_excluded_dept('TABACCHI'))
        self.assertFalse(_is_excluded_dept('LOTTOMATICA'))

        closures = [
            {
                'date': '2026-02-05',
                'items': [
                    {'descrizione': 'TABACCHI', 'entrate': 100, 'saldo': 100},
                    {'descrizione': 'MOONEY', 'entrate': 5000, 'saldo': 5000},
                    {'descrizione': 'LIS', 'entrate': 2000, 'saldo': 2000},
                    {'descrizione': 'Pagamento Fornitori', 'entrate': 800, 'saldo': 800},
                ],
            },
            {
                'date': '2026-03-05',
                'items': [
                    {'descrizione': 'TABACCHI', 'entrate': 130, 'saldo': 130},
                    {'descrizione': 'MOONEY', 'entrate': 100, 'saldo': 100},
                    {'descrizione': 'LIS', 'entrate': 50, 'saldo': 50},
                    {'descrizione': 'Pagamento Fornitori', 'entrate': 10, 'saldo': 10},
                ],
            },
        ]
        briefing = build_briefing(closures, 'month', today=date(2026, 3, 10))
        labels = [c['label'].upper() for c in briefing['categorie']]
        self.assertIn('TABACCHI', labels)
        self.assertNotIn('MOONEY', labels)
        self.assertNotIn('LIS', labels)
        self.assertTrue(all('FORNITOR' not in l for l in labels))
        # Senza i servizi il ritmo TABACCHI è in crescita (+30%)
        self.assertEqual(briefing['andamento'], 'in_crescita')
        self.assertEqual(briefing['totale'], 130.0)

    def test_item_incassato_preferisce_entrate(self):
        self.assertEqual(item_incassato({'entrate': 10, 'saldo': 3}), Decimal('10'))
        self.assertEqual(item_incassato({'entrate': 0, 'saldo': 7}), Decimal('7'))
        self.assertEqual(item_incassato({'entrate': 0, 'saldo': -2}), Decimal('0'))

    def test_period_windows_month(self):
        today = date(2026, 3, 15)
        curr_start, curr_end, prev_start, prev_end = period_windows('month', today)
        self.assertEqual(curr_start, date(2026, 3, 1))
        self.assertEqual(curr_end, today)
        self.assertEqual(prev_start, date(2026, 2, 1))
        self.assertEqual(prev_end, date(2026, 2, 15))

    def test_build_briefing_crescita_e_reparti(self):
        closures = [
            {
                'date': '2026-02-10',
                'items': [
                    {'descrizione': 'TABACCHI', 'entrate': 100, 'saldo': 100},
                    {'descrizione': 'GRATTA E VINCI', 'entrate': 80, 'saldo': 80},
                ],
            },
            {
                'date': '2026-03-05',
                'items': [
                    {'descrizione': 'TABACCHI', 'entrate': 150, 'saldo': 150},
                    {'descrizione': 'GRATTA E VINCI', 'entrate': 40, 'saldo': 40},
                ],
            },
            {
                'date': '2026-03-06',
                'items': [
                    {'descrizione': 'TABACCHI', 'entrate': 150, 'saldo': 150},
                    {'descrizione': 'GRATTA E VINCI', 'entrate': 40, 'saldo': 40},
                ],
            },
        ]
        briefing = build_briefing(closures, 'month', today=date(2026, 3, 15))
        self.assertEqual(briefing['andamento'], 'in_crescita')
        self.assertTrue(briefing['categorie'])
        self.assertIn('TABACCHI', briefing['categorie'][0]['label'].upper())
        self.assertTrue(briefing['analisi'])
        self.assertIn('TABACCHI', briefing['analisi'].upper())

    def test_micro_reparto_non_domina(self):
        closures = [
            {
                'date': '2026-02-10',
                'items': [
                    {'descrizione': 'TABACCHI', 'entrate': 10000, 'saldo': 10000},
                    {'descrizione': 'ALCOLICI', 'entrate': 10, 'saldo': 10},
                ],
            },
            {
                'date': '2026-03-05',
                'items': [
                    {'descrizione': 'TABACCHI', 'entrate': 11000, 'saldo': 11000},
                    {'descrizione': 'ALCOLICI', 'entrate': 50, 'saldo': 50},
                ],
            },
        ]
        briefing = build_briefing(closures, 'month', today=date(2026, 3, 15))
        labels = [c['label'].upper() for c in briefing['categorie']]
        self.assertIn('TABACCHI', labels)
        self.assertNotIn('ALCOLICI', labels)
        self.assertNotIn('totale €', briefing['headline'].lower())

    def test_mese_incompleto_confronto_e_proiezione(self):
        """Confronta 1..N con mesi prec. e proietta la chiusura del mese."""
        closures = [
            # Gennaio: stessi giorni 1-10, media bassa
            {
                'date': '2026-01-05',
                'items': [{'descrizione': 'TABACCHI', 'entrate': 100, 'saldo': 100}],
            },
            {
                'date': '2026-01-08',
                'items': [{'descrizione': 'TABACCHI', 'entrate': 100, 'saldo': 100}],
            },
            # Febbraio: stessi giorni, media media
            {
                'date': '2026-02-04',
                'items': [{'descrizione': 'TABACCHI', 'entrate': 120, 'saldo': 120}],
            },
            {
                'date': '2026-02-09',
                'items': [{'descrizione': 'TABACCHI', 'entrate': 120, 'saldo': 120}],
            },
            # Marzo corrente (oggi = 10): ritmo più alto → crescita + proiezione
            {
                'date': '2026-03-03',
                'items': [{'descrizione': 'TABACCHI', 'entrate': 200, 'saldo': 200}],
            },
            {
                'date': '2026-03-07',
                'items': [{'descrizione': 'TABACCHI', 'entrate': 200, 'saldo': 200}],
            },
            # Fuori intervallo (dopo il giorno 10 di feb): non deve entrare nel confronto MTD
            {
                'date': '2026-02-20',
                'items': [{'descrizione': 'TABACCHI', 'entrate': 9999, 'saldo': 9999}],
            },
        ]
        today = date(2026, 3, 10)
        briefing = build_briefing(closures, 'month', today=today)
        mese = briefing['mese']
        self.assertIsNotNone(mese)
        self.assertTrue(mese['incompleto'])
        self.assertEqual(mese['giorni_trascorsi'], 10)
        self.assertEqual(mese['giorni_mese'], 31)
        self.assertEqual(mese['giorni_rimanenti'], 21)
        # 11–31 marzo 2026: 21 giorni calendario, 3 domeniche (15/22/29) → 18 aperti
        self.assertEqual(mese['giorni_aperti_rimanenti'], 18)
        # 2 chiusure × 200 = 400; media 200; proiezione 400 + 200*18 = 4000
        self.assertEqual(mese['totale_parziale'], 400.0)
        self.assertEqual(mese['media_giorno'], 200.0)
        self.assertEqual(mese['proiezione_fine_mese'], 4000.0)
        self.assertEqual(briefing['andamento'], 'in_crescita')
        self.assertGreaterEqual(len(mese['confronti']), 2)
        labels = [c['label'] for c in mese['confronti']]
        self.assertTrue(any('febbraio' in l for l in labels))
        self.assertTrue(any('gennaio' in l for l in labels))
        # Il giorno 20 febbraio non deve gonfiare il totale MTD di febbraio
        feb = next(c for c in mese['confronti'] if 'febbraio' in c['label'])
        self.assertEqual(feb['totale_parziale'], 240.0)
        self.assertIn('chiusura stimata', briefing['headline'].lower())
        self.assertIn('domeniche', briefing['analisi'].lower())
        tab = next(c for c in briefing['categorie'] if 'TABACCHI' in c['label'].upper())
        self.assertEqual(tab['proiezione_fine_mese'], 4000.0)


class DashboardBriefingApiTests(TestCase):
    def setUp(self):
        self.company = Company.objects.create(denominazione='Brief Co')
        self.user = User.objects.create_user('admin-brief', password='secret', is_staff=True)
        self.client.login(username='admin-brief', password='secret')
        session = self.client.session
        session['active_company_id'] = self.company.id
        session.save()

        feb = CashClosure.objects.create(
            company=self.company,
            date=date(2026, 2, 10),
            operator='op',
            submitted_by='op',
        )
        CashClosureItem.objects.create(
            closure=feb, department_name='TABACCHI', incomes=200, expenses=0, balance=200,
        )
        mar = CashClosure.objects.create(
            company=self.company,
            date=date(2026, 3, 5),
            operator='op',
            submitted_by='op',
        )
        CashClosureItem.objects.create(
            closure=mar, department_name='TABACCHI', incomes=300, expenses=0, balance=300,
        )

    def test_api_senza_ia(self):
        with patch('reconciliation.dashboard_views._sintesi_ia', return_value=(None, 'off')):
            response = self.client.post(
                '/api/dashboard/briefing/',
                data='{"period":"month","use_ai":false}',
                content_type='application/json',
            )
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body['status'], 'success')
        self.assertIn(body['briefing']['andamento'], ('in_crescita', 'stabile', 'in_calo'))
        self.assertTrue(body['briefing']['categorie'] or body['briefing']['analisi'])
        self.assertIsNone(body['briefing'].get('sintesi'))
        self.assertFalse(body['briefing']['ai_used'])

    def test_api_con_sintesi_ia(self):
        with patch(
            'reconciliation.dashboard_views._sintesi_ia',
            return_value=('Spingi TABACCHI in banco.', None),
        ):
            response = self.client.post(
                '/api/dashboard/briefing/',
                data='{"period":"month"}',
                content_type='application/json',
            )
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body['briefing']['sintesi'], 'Spingi TABACCHI in banco.')
        self.assertEqual(body['briefing']['analisi'], 'Spingi TABACCHI in banco.')
        self.assertTrue(body['briefing']['ai_used'])
