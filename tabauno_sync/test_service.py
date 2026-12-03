import logging
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tabauno_sync.service import (
    _extract_request,
    _request,
    load_config,
    ordine_logista_path,
    poll_once,
    write_ordine_logista,
)


class _Response:
    status = 204

    def read(self):
        return b''

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class AgentRequestTests(unittest.TestCase):
    def test_request_uses_named_user_agent(self):
        seen = {}

        def capture(request, timeout=30):
            seen['ua'] = request.get_header('User-agent')
            return _Response()

        with patch('tabauno_sync.service.urllib.request.urlopen', capture):
            status, payload = _request(
                {'mytab_url': 'https://www.my-tab.uk', 'agent_token': 'segreto'},
                'GET',
                '/api/tabauno/agent/next/',
            )
        self.assertEqual(status, 204)
        self.assertIsNone(payload)
        self.assertEqual(seen['ua'], 'myTaba-TabaUnoAgent/1.0')
        self.assertNotIn('segreto', seen['ua'])


class OrdineLogistaDepositTests(unittest.TestCase):
    def test_default_path_next_to_tabauno_db(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / 'TabaUno.db'
            path = ordine_logista_path({
                'tabauno_db': str(db),
                'ordine_logista_path': '',
            })
            self.assertEqual(path, (Path(tmp) / 'Ordine_Logista.xls').resolve())

    def test_configured_path(self):
        path = ordine_logista_path({
            'tabauno_db': r'C:\TabaUno\DB\TabaUno.db',
            'ordine_logista_path': r'D:\Ordini\Ordine_Logista.xls',
        })
        self.assertEqual(str(path), r'D:\Ordini\Ordine_Logista.xls')

    def test_atomic_write(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / 'Ordine_Logista.xls'
            result = write_ordine_logista(target, b'\xd0\xcf\x11\xe0demo')
            self.assertEqual(result['bytes'], 8)
            self.assertTrue(result['verificato'])
            self.assertTrue(result['ok'])
            self.assertIn('generato correttamente', result['messaggio'])
            self.assertEqual(target.read_bytes(), b'\xd0\xcf\x11\xe0demo')
            self.assertFalse((target.parent / f'{target.name}.tmp').exists())

    def test_load_config_sets_ordine_default(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / 'config.json'
            cfg.write_text(
                '{"tabauno_db":"C:\\\\TabaUno\\\\DB\\\\TabaUno.db",'
                '"mytab_url":"https://www.my-tab.uk","agent_token":"x"}',
                encoding='utf-8',
            )
            loaded = load_config(cfg)
            self.assertEqual(loaded.get('ordine_logista_path'), '')


class RiavviaAgenteTests(unittest.TestCase):
    def test_extract_returns_ok_payload(self):
        payload = _extract_request(
            {'tabauno_db': 'x'},
            {'tipo': 'riavvia_agente', 'id': 7, 'data': '2026-03-26'},
        )
        self.assertTrue(payload['ok'])
        self.assertIn('Riavvio', payload['messaggio'])

    def test_poll_posts_result_before_restart(self):
        calls = []

        def fake_request(config, method, path, body=None):
            calls.append((method, path, body))
            if method == 'GET':
                return 200, {
                    'id': 42,
                    'data': '2026-03-26',
                    'tipo': 'riavvia_agente',
                    'gratta': 'B',
                    'parametri': {},
                }
            return 200, {'status': 'success', 'id': 42}

        with patch('tabauno_sync.service._request', fake_request), patch(
            'tabauno_sync.service._schedule_service_restart'
        ) as restart:
            poll_once(
                {'mytab_url': 'https://www.my-tab.uk', 'agent_token': 'x', 'tabauno_db': 'db'},
                logging.getLogger('test'),
            )

        self.assertEqual(calls[0][0], 'GET')
        self.assertEqual(calls[1][0], 'POST')
        self.assertEqual(calls[1][1], '/api/tabauno/agent/result/42/')
        self.assertTrue(calls[1][2]['ok'])
        restart.assert_called_once()


if __name__ == '__main__':
    unittest.main()
