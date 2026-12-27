from datetime import date

from django.contrib.auth.models import User
from django.test import Client, TestCase

from reconciliation.company_scope import set_user_company
from reconciliation.models import CashClosure, Company, UserProfile


class ClosuresViewPermissionTests(TestCase):
    def setUp(self):
        self.company = Company.objects.create(denominazione='Tabaccheria Chiusure')
        self.closure = CashClosure.objects.create(
            company=self.company,
            date=date(2026, 4, 16),
            operator='cassa',
            contanti=10,
        )
        self.user = User.objects.create_user('diletta', password='x')
        set_user_company(self.user, self.company)
        self.client = Client()
        self.client.force_login(self.user)

    def _set_menu(self, menu):
        UserProfile.objects.update_or_create(
            user=self.user,
            defaults={'sidebar_menu': menu},
        )

    def test_utente_senza_voce_non_vede_chiusure(self):
        self._set_menu(['acquisisci-ai', 'impostazioni'])
        response = self.client.get('/api/closures/list/')
        self.assertEqual(response.status_code, 403)

    def test_utente_con_voce_vede_chiusure(self):
        self._set_menu(['chiusure', 'impostazioni'])
        response = self.client.get('/api/closures/list/')
        self.assertEqual(response.status_code, 200)
        data = response.json()['data']
        self.assertEqual(len(data), 1)
        self.assertEqual(data[0]['id'], self.closure.id)

    def test_utente_con_voce_non_modifica_chiusura(self):
        self._set_menu(['chiusure', 'impostazioni'])
        response = self.client.post(
            f'/api/closures/update/{self.closure.id}/',
            data='{"contanti": 99}',
            content_type='application/json',
        )
        self.assertEqual(response.status_code, 403)
        self.closure.refresh_from_db()
        self.assertEqual(float(self.closure.contanti), 10)
