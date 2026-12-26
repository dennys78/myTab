import json
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import Client, TestCase

from reconciliation.models import Company, Department


class DepartmentUtileTests(TestCase):
    def setUp(self):
        self.company = Company.objects.create(denominazione='Test Utile')
        self.user = User.objects.create_user('admin_utile', password='x', is_staff=True)
        self.client = Client()
        self.client.force_login(self.user)
        session = self.client.session
        session['active_company_id'] = self.company.id
        session.save()
        self.dept = Department.objects.create(company=self.company, name='TABACCHI')

    def test_lista_include_percentuale(self):
        self.dept.utile_pct = Decimal('10.50')
        self.dept.save(update_fields=['utile_pct'])
        response = self.client.get('/api/departments/')
        self.assertEqual(response.status_code, 200)
        row = response.json()['data'][0]
        self.assertEqual(row['name'], 'TABACCHI')
        self.assertEqual(row['utile_pct'], 10.5)

    def test_aggiorna_solo_percentuale(self):
        response = self.client.put(
            f'/api/departments/update/{self.dept.id}/',
            data=json.dumps({'utile_pct': '8,5'}),
            content_type='application/json',
        )
        self.assertEqual(response.status_code, 200)
        self.dept.refresh_from_db()
        self.assertEqual(self.dept.name, 'TABACCHI')
        self.assertEqual(self.dept.utile_pct, Decimal('8.50'))

    def test_rifiuta_percentuale_oltre_cento(self):
        response = self.client.put(
            f'/api/departments/update/{self.dept.id}/',
            data=json.dumps({'utile_pct': 120}),
            content_type='application/json',
        )
        self.assertEqual(response.status_code, 400)
        self.dept.refresh_from_db()
        self.assertEqual(self.dept.utile_pct, Decimal('0.00'))
