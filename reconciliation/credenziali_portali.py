"""Client HTTP per aggiornare utente/password su Logista (3501) e Portale lotterie (3500).

myTaba non salva mai le password: le inoltra ai servizi sul Mac mini.
"""

from __future__ import annotations

import json
import logging
import os
import urllib.error
import urllib.request

logger = logging.getLogger(__name__)

PORTALE_LOGISTA = 'logista'
PORTALE_LOTTERIE = 'lotterie'
PORTALI = (PORTALE_LOGISTA, PORTALE_LOTTERIE)

DEFAULT_URLS = {
    PORTALE_LOGISTA: 'http://host.docker.internal:3501',
    PORTALE_LOTTERIE: 'http://host.docker.internal:3500',
}
LABELS = {
    PORTALE_LOGISTA: 'Logista',
    PORTALE_LOTTERIE: 'Portale lotterie',
}
GET_TIMEOUT = 15
POST_TIMEOUT = 120
RATE_LIMIT_MAX = 5
RATE_LIMIT_ORE = 1


class CredenzialiPortaliError(RuntimeError):
    def __init__(self, messaggio: str, *, status: int | None = None):
        super().__init__(messaggio)
        self.messaggio = messaggio
        self.status = status


def _api_key() -> str:
    return (os.environ.get('LOGISTA_SERVICE_KEY') or '').strip()


def service_url(portale: str) -> str:
    if portale == PORTALE_LOGISTA:
        raw = os.environ.get('LOGISTA_SERVICE_URL') or DEFAULT_URLS[PORTALE_LOGISTA]
    elif portale == PORTALE_LOTTERIE:
        raw = os.environ.get('PORTALE_SERVICE_URL') or DEFAULT_URLS[PORTALE_LOTTERIE]
    else:
        raise CredenzialiPortaliError(f'Portale sconosciuto: {portale}.')
    return str(raw).strip().rstrip('/')


def servizio_configurato() -> bool:
    return bool(_api_key())


def _sanitize(data: dict) -> dict:
    """Rimuove eventuali chiavi sensibili dalla risposta del servizio."""
    if not isinstance(data, dict):
        return {}
    out = {}
    for key, value in data.items():
        low = str(key).lower()
        if 'password' in low or 'pwd' in low or 'secret' in low or 'token' in low:
            continue
        out[key] = value
    return out


def _request(portale: str, method: str, percorso: str, corpo: dict | None = None, *, timeout: int) -> dict:
    key = _api_key()
    if not key:
        raise CredenzialiPortaliError('Servizi portali non configurati (manca LOGISTA_SERVICE_KEY).')
    url = f'{service_url(portale)}{percorso}'
    data = None if corpo is None else json.dumps(corpo).encode('utf-8')
    headers = {
        'Accept': 'application/json',
        'x-api-key': key,
        'User-Agent': 'myTaba-Credenziali/1.0',
    }
    if data is not None:
        headers['Content-Type'] = 'application/json'
    richiesta = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(richiesta, timeout=timeout) as response:
            raw = response.read().decode('utf-8', errors='replace')
    except urllib.error.HTTPError as exc:
        raw_err = ''
        try:
            raw_err = exc.read().decode('utf-8', errors='replace') or ''
            body = json.loads(raw_err or '{}')
        except (ValueError, OSError):
            body = {}
        dettaglio = ''
        if isinstance(body, dict):
            body = _sanitize(body)
            dettaglio = str(
                body.get('errore')
                or body.get('error')
                or body.get('message')
                or body.get('msg')
                or ''
            ).strip()
        elif raw_err.strip():
            dettaglio = ' '.join(raw_err.strip().split())[:180]
        if exc.code in (401, 403):
            raise CredenzialiPortaliError('Servizio: chiave non valida.', status=exc.code) from exc
        if exc.code == 404:
            raise CredenzialiPortaliError(
                f'Servizio {LABELS.get(portale, portale)}: manca l’endpoint '
                f'/config/credenziali sul Mac mini (porta '
                f'{"3501" if portale == PORTALE_LOGISTA else "3500"}). '
                f'Va aggiornato il servizio locale.'
                + (f' Dettaglio: {dettaglio}' if dettaglio else ''),
                status=404,
            ) from exc
        raise CredenzialiPortaliError(
            dettaglio or f'Servizio {LABELS.get(portale, portale)} ha risposto {exc.code}.',
            status=exc.code,
        ) from exc
    except urllib.error.URLError as exc:
        if isinstance(exc.reason, TimeoutError):
            raise CredenzialiPortaliError(
                f'Servizio {LABELS.get(portale, portale)}: tempo scaduto ({timeout} s).',
            ) from exc
        raise CredenzialiPortaliError(
            f'Servizio {LABELS.get(portale, portale)} non raggiungibile.',
        ) from exc
    except (TimeoutError, OSError) as exc:
        raise CredenzialiPortaliError(
            f'Servizio {LABELS.get(portale, portale)}: tempo scaduto ({timeout} s).',
        ) from exc
    try:
        parsed = json.loads(raw or '{}')
    except ValueError as exc:
        raise CredenzialiPortaliError('Risposta servizio non valida.') from exc
    if not isinstance(parsed, dict):
        raise CredenzialiPortaliError('Risposta servizio non valida.')
    return _sanitize(parsed)


def get_credenziali(portale: str) -> dict:
    return _request(portale, 'GET', '/config/credenziali', timeout=GET_TIMEOUT)


def post_credenziali(portale: str, *, utente: str | None = None, password: str | None = None) -> dict:
    body = {}
    if utente is not None and str(utente).strip() != '':
        body['utente'] = str(utente).strip()
    if password is not None and str(password) != '':
        body['password'] = str(password)
    if not body:
        raise CredenzialiPortaliError('Indica almeno utente o password.')
    # Non loggare il body: contiene la password.
    logger.info('credenziali POST portale=%s campi=%s', portale, sorted(body.keys()))
    return _request(portale, 'POST', '/config/credenziali', body, timeout=POST_TIMEOUT)


def verifica_credenziali(portale: str) -> dict:
    """Rilancia il login sul Mac mini con le credenziali già salvate (nessuna password nuova)."""
    stato = get_credenziali(portale)
    utente = str(stato.get('utente') or '').strip()
    if not utente:
        raise CredenzialiPortaliError('Nessun utente configurato sul servizio: imposta prima le credenziali.')
    logger.info('credenziali VERIFY portale=%s', portale)
    return post_credenziali(portale, utente=utente)


def stato_portale(portale: str) -> dict:
    """Stato senza password: utente, aggiornato_il, raggiungibile."""
    base = {
        'id': portale,
        'label': LABELS.get(portale, portale),
        'raggiungibile': False,
        'utente': None,
        'aggiornato_il': None,
        'errore': None,
    }
    if not servizio_configurato():
        base['errore'] = 'Servizio non configurato (manca LOGISTA_SERVICE_KEY).'
        return base
    try:
        data = get_credenziali(portale)
    except CredenzialiPortaliError as exc:
        base['errore'] = exc.messaggio
        return base
    base['raggiungibile'] = True
    base['utente'] = str(data.get('utente') or '').strip() or None
    base['aggiornato_il'] = data.get('aggiornato_il') or None
    return base
