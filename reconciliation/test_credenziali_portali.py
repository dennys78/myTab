from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import Client, TestCase

from reconciliation.models import Company, CredenzialiPortaliAudit

ENV = {
    'LOGISTA_SERVICE_KEY': 'chiave-test',
    'LOGISTA_SERVICE_URL': 'http://logista.test:3501',
    'PORTALE_SERVICE_URL': 'http://portale.test:3500',
}


class CredenzialiPortaliApiTests(TestCase):
    def setUp(self):
        self.company = Company.objects.create(denominazione='Tabaccheria Test')
        self.admin = User.objects.create_user('admin-cred', password='secret-admin', is_staff=True)
        self.operatore = User.objects.create_user('op-cred', password='secret-op', is_staff=False)
        self.client = Client()
        self.env = patch.dict('os.environ', ENV, clear=False)
        self.env.start()
        self.addCleanup(self.env.stop)

    def _login_admin(self):
        self.client.login(username='admin-cred', password='secret-admin')
        session = self.client.session
        session['active_company_id'] = self.company.id
        session.save()

    def _login_op(self):
        self.client.login(username='op-cred', password='secret-op')
        session = self.client.session
        session['active_company_id'] = self.company.id
        session.save()

    def test_non_admin_403(self):
        self._login_op()
        get = self.client.get('/api/credenziali-portali/')
        self.assertEqual(get.status_code, 403)
        post = self.client.post(
            '/api/credenziali-portali/logista/',
            data='{"utente":"u","password":"p","password_mytaba":"secret-op"}',
            content_type='application/json',
        )
        self.assertEqual(post.status_code, 403)

    def test_password_mytaba_errata_403(self):
        self._login_admin()
        with patch('reconciliation.credenziali_views.post_credenziali') as mock_post:
            resp = self.client.post(
                '/api/credenziali-portali/logista/',
                data='{"utente":"u","password":"nuova","password_mytaba":"sbagliata"}',
                content_type='application/json',
            )
        self.assertEqual(resp.status_code, 403)
        self.assertIn('myTaba', resp.json()['error'])
        mock_post.assert_not_called()
        audit = CredenzialiPortaliAudit.objects.get()
        self.assertEqual(audit.esito, CredenzialiPortaliAudit.ESITO_PASSWORD_MYTABA)
        self.assertEqual(audit.portale, 'logista')

    @patch('reconciliation.credenziali_views.post_credenziali')
    def test_inoltro_corretto_e_ok(self, mock_post):
        self._login_admin()
        mock_post.return_value = {
            'ok': True,
            'loggato': True,
            'utente': 'webuser',
            'aggiornato_il': '2026-11-30T10:00:00+01:00',
        }
        resp = self.client.post(
            '/api/credenziali-portali/lotterie/',
            data='{"utente":"webuser","password":"segreta-portale","password_mytaba":"secret-admin"}',
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body['status'], 'success')
        self.assertTrue(body['loggato'])
        self.assertEqual(body['utente'], 'webuser')
        mock_post.assert_called_once_with(
            'lotterie',
            utente='webuser',
            password='segreta-portale',
        )
        dumped = str(body) + resp.content.decode('utf-8')
        self.assertNotIn('segreta-portale', dumped)
        self.assertNotIn('secret-admin', dumped)
        audit = CredenzialiPortaliAudit.objects.get()
        self.assertEqual(audit.esito, CredenzialiPortaliAudit.ESITO_OK)

    @patch('reconciliation.credenziali_views.post_credenziali')
    def test_login_fallito_ripristina(self, mock_post):
        self._login_admin()
        mock_post.return_value = {
            'ok': True,
            'loggato': False,
            'utente': 'old',
            'aggiornato_il': '2026-11-30T09:00:00+01:00',
            'errore': 'OTP non valido',
        }
        resp = self.client.post(
            '/api/credenziali-portali/logista/',
            data='{"password":"bad","password_mytaba":"secret-admin"}',
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 409)
        body = resp.json()
        self.assertFalse(body['loggato'])
        self.assertIn('ripristinate', body['messaggio'])
        self.assertEqual(
            CredenzialiPortaliAudit.objects.get().esito,
            CredenzialiPortaliAudit.ESITO_LOGIN_FALLITO,
        )

    @patch('reconciliation.credenziali_views.post_credenziali')
    def test_rate_limit(self, mock_post):
        self._login_admin()
        mock_post.return_value = {
            'ok': True,
            'loggato': True,
            'utente': 'u',
            'aggiornato_il': '2026-11-30T10:00:00+01:00',
        }
        for _ in range(5):
            ok = self.client.post(
                '/api/credenziali-portali/logista/',
                data='{"password":"x","password_mytaba":"secret-admin"}',
                content_type='application/json',
            )
            self.assertEqual(ok.status_code, 200)
        blocked = self.client.post(
            '/api/credenziali-portali/logista/',
            data='{"password":"x","password_mytaba":"secret-admin"}',
            content_type='application/json',
        )
        self.assertEqual(blocked.status_code, 429)
        self.assertEqual(mock_post.call_count, 5)
        self.assertTrue(
            CredenzialiPortaliAudit.objects.filter(
                esito=CredenzialiPortaliAudit.ESITO_RATE_LIMIT,
            ).exists(),
        )

    @patch('reconciliation.credenziali_views.stato_portale')
    def test_stato_get(self, mock_stato):
        self._login_admin()
        mock_stato.side_effect = lambda p: {
            'id': p,
            'label': p,
            'raggiungibile': p == 'logista',
            'utente': 'logi' if p == 'logista' else None,
            'aggiornato_il': '2026-11-29T12:00:00+01:00' if p == 'logista' else None,
            'errore': None if p == 'logista' else 'offline',
        }
        resp = self.client.get('/api/credenziali-portali/')
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data['portali']['logista']['raggiungibile'])
        self.assertFalse(data['portali']['lotterie']['raggiungibile'])
        self.assertNotIn('password', str(data).lower())

    @patch('reconciliation.credenziali_views.verifica_credenziali')
    def test_verifica_accesso_ok(self, mock_verifica):
        self._login_admin()
        mock_verifica.return_value = {
            'ok': True,
            'loggato': True,
            'utente': 'logi',
            'aggiornato_il': '2026-11-30T10:00:00+01:00',
        }
        resp = self.client.post(
            '/api/credenziali-portali/logista/verifica/',
            data='{"password_mytaba":"secret-admin"}',
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertTrue(body['loggato'])
        self.assertIn('funzionano', body['messaggio'])
        mock_verifica.assert_called_once_with('logista')
        self.assertNotIn('secret-admin', resp.content.decode('utf-8'))


class CredenzialiPortaliClientTests(TestCase):
    def test_sanitize_rimuove_password(self):
        from reconciliation.credenziali_portali import _sanitize
        clean = _sanitize({'ok': True, 'password': 'x', 'utente': 'u', 'api_token': 't'})
        self.assertEqual(clean, {'ok': True, 'utente': 'u'})

    @patch('reconciliation.credenziali_portali.urllib.request.urlopen')
    def test_post_inoltra_body(self, mock_urlopen):
        from reconciliation.credenziali_portali import post_credenziali
        import json

        class Resp:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return json.dumps({
                    'ok': True,
                    'loggato': True,
                    'utente': 'u',
                    'aggiornato_il': '2026-11-30T10:00:00+01:00',
                    'password': 'non-deve-uscire',
                }).encode()

        mock_urlopen.return_value = Resp()
        with patch.dict('os.environ', ENV, clear=False):
            out = post_credenziali('logista', utente='u', password='segreta')
        self.assertTrue(out['ok'])
        self.assertNotIn('password', out)
        req = mock_urlopen.call_args[0][0]
        body = json.loads(req.data.decode())
        self.assertEqual(body, {'utente': 'u', 'password': 'segreta'})
        headers = {str(k).lower(): v for k, v in req.header_items()}
        self.assertEqual(headers.get('x-api-key'), 'chiave-test')
