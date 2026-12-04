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
)
from reconciliation.models import CashClosure, CashClosureItem, Company


class DashboardBriefingUnitTests(TestCase):
    def test_classify_andamento(self):
        self.assertEqual(classify_andamento(5), 'in_crescita')
        self.assertEqual(classify_andamento(-5), 'in_calo')
        self.assertEqual(classify_andamento(1), 'stabile')
        self.assertEqual(classify_andamento(None), 'stabile')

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
        self.assertEqual(prev_end, date(2026, 2, 28))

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
        self.assertEqual(briefing['totale'], 380.0)
        self.assertEqual(briefing['totale_precedente'], 180.0)
        self.assertEqual(briefing['media_giorno'], 190.0)
        self.assertTrue(1 <= len(briefing['bullets']) <= 3)
        joined = ' '.join(briefing['bullets']).upper()
        self.assertIn('MEDIA GIORNALIERA', joined)
        self.assertIn('TABACCHI', joined)
        self.assertNotIn('ALCOLICI', joined)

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
        joined = ' '.join(briefing['bullets']).upper()
        self.assertIn('TABACCHI', joined)
        self.assertNotIn('ALCOLICI', joined)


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
        with patch('reconciliation.dashboard_views._sintesi_ia', return_value=None):
            response = self.client.post(
                '/api/dashboard/briefing/',
                data='{"period":"month","use_ai":false}',
                content_type='application/json',
            )
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body['status'], 'success')
        self.assertIn(body['briefing']['andamento'], ('in_crescita', 'stabile', 'in_calo'))
        self.assertTrue(body['briefing']['bullets'])
        self.assertIsNone(body['briefing'].get('sintesi'))
        self.assertFalse(body['briefing']['ai_used'])

    def test_api_con_sintesi_ia(self):
        with patch('reconciliation.dashboard_views._sintesi_ia', return_value='Tabacchi in spinta.'):
            response = self.client.post(
                '/api/dashboard/briefing/',
                data='{"period":"month"}',
                content_type='application/json',
            )
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body['briefing']['sintesi'], 'Tabacchi in spinta.')
        self.assertTrue(body['briefing']['ai_used'])
