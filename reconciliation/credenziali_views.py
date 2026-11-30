"""API Credenziali portali: inoltro sicuro a Logista / Lotterie (solo admin)."""

from __future__ import annotations

import json
import logging
from datetime import timedelta

from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.http import require_http_methods

from .credenziali_portali import (
    PORTALE_LOGISTA,
    PORTALE_LOTTERIE,
    PORTALI,
    RATE_LIMIT_MAX,
    RATE_LIMIT_ORE,
    CredenzialiPortaliError,
    post_credenziali,
    stato_portale,
    verifica_credenziali,
)
from .models import CredenzialiPortaliAudit
from .views import require_admin

logger = logging.getLogger(__name__)


def _body(request):
    try:
        data = json.loads(request.body or '{}')
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def _audit(user, portale: str, esito: str):
    CredenzialiPortaliAudit.objects.create(user=user, portale=portale, esito=esito)
    logger.info(
        'credenziali_portali audit user_id=%s username=%s portale=%s esito=%s',
        getattr(user, 'id', None),
        getattr(user, 'username', ''),
        portale,
        esito,
    )


def _rate_limit_ok(user) -> bool:
    since = timezone.now() - timedelta(hours=RATE_LIMIT_ORE)
    count = CredenzialiPortaliAudit.objects.filter(
        user=user,
        creato_il__gte=since,
    ).exclude(esito=CredenzialiPortaliAudit.ESITO_RATE_LIMIT).count()
    return count < RATE_LIMIT_MAX


@require_admin
@require_http_methods(['GET'])
def api_credenziali_portali_stato(request):
    return JsonResponse({
        'status': 'success',
        'portali': {
            PORTALE_LOGISTA: stato_portale(PORTALE_LOGISTA),
            PORTALE_LOTTERIE: stato_portale(PORTALE_LOTTERIE),
        },
        'rate_limit': {
            'max': RATE_LIMIT_MAX,
            'ore': RATE_LIMIT_ORE,
        },
    })


@require_admin
@require_http_methods(['POST'])
def api_credenziali_portali_aggiorna(request, portale):
    if portale not in PORTALI:
        return JsonResponse({'status': 'error', 'error': 'Portale non valido.'}, status=404)

    if not _rate_limit_ok(request.user):
        _audit(request.user, portale, CredenzialiPortaliAudit.ESITO_RATE_LIMIT)
        return JsonResponse({
            'status': 'error',
            'error': f'Troppi tentativi: massimo {RATE_LIMIT_MAX} all’ora. Riprova più tardi.',
        }, status=429)

    data = _body(request)
    if data is None:
        _audit(request.user, portale, CredenzialiPortaliAudit.ESITO_VALIDAZIONE)
        return JsonResponse({'status': 'error', 'error': 'JSON non valido.'}, status=400)

    password_mytaba = data.get('password_mytaba')
    if not password_mytaba or not request.user.check_password(str(password_mytaba)):
        _audit(request.user, portale, CredenzialiPortaliAudit.ESITO_PASSWORD_MYTABA)
        return JsonResponse({
            'status': 'error',
            'error': 'Password myTaba non corretta.',
        }, status=403)

    utente = data.get('utente')
    password = data.get('password')
    has_utente = utente is not None and str(utente).strip() != ''
    has_password = password is not None and str(password) != ''
    if not has_utente and not has_password:
        _audit(request.user, portale, CredenzialiPortaliAudit.ESITO_VALIDAZIONE)
        return JsonResponse({
            'status': 'error',
            'error': 'Indica almeno il nuovo utente o la nuova password.',
        }, status=400)

    try:
        risultato = post_credenziali(
            portale,
            utente=str(utente).strip() if has_utente else None,
            password=str(password) if has_password else None,
        )
    except CredenzialiPortaliError as exc:
        _audit(request.user, portale, CredenzialiPortaliAudit.ESITO_SERVIZIO)
        return JsonResponse({'status': 'error', 'error': exc.messaggio}, status=502)

    return _risposta_esito_login(
        request.user,
        portale,
        risultato,
        ok_msg='Accesso riuscito, credenziali salvate.',
        fail_msg='Accesso non riuscito: credenziali precedenti ripristinate.',
    )


def _risposta_esito_login(user, portale, risultato, *, ok_msg: str, fail_msg: str):
    if risultato.get('ok') is True and risultato.get('loggato') is True:
        _audit(user, portale, CredenzialiPortaliAudit.ESITO_OK)
        return JsonResponse({
            'status': 'success',
            'ok': True,
            'loggato': True,
            'utente': risultato.get('utente'),
            'aggiornato_il': risultato.get('aggiornato_il'),
            'messaggio': ok_msg,
        })
    if risultato.get('ok') is True and risultato.get('loggato') is False:
        _audit(user, portale, CredenzialiPortaliAudit.ESITO_LOGIN_FALLITO)
        return JsonResponse({
            'status': 'error',
            'ok': True,
            'loggato': False,
            'utente': risultato.get('utente'),
            'aggiornato_il': risultato.get('aggiornato_il'),
            'error': risultato.get('errore') or fail_msg,
            'messaggio': fail_msg,
        }, status=409)
    _audit(user, portale, CredenzialiPortaliAudit.ESITO_SERVIZIO)
    return JsonResponse({
        'status': 'error',
        'error': risultato.get('errore') or 'Operazione non riuscita.',
    }, status=502)


@require_admin
@require_http_methods(['POST'])
def api_credenziali_portali_verifica(request, portale):
    """Prova l'accesso con le credenziali già salvate sul Mac mini (senza cambiarle)."""
    if portale not in PORTALI:
        return JsonResponse({'status': 'error', 'error': 'Portale non valido.'}, status=404)

    if not _rate_limit_ok(request.user):
        _audit(request.user, portale, CredenzialiPortaliAudit.ESITO_RATE_LIMIT)
        return JsonResponse({
            'status': 'error',
            'error': f'Troppi tentativi: massimo {RATE_LIMIT_MAX} all’ora. Riprova più tardi.',
        }, status=429)

    data = _body(request)
    if data is None:
        _audit(request.user, portale, CredenzialiPortaliAudit.ESITO_VALIDAZIONE)
        return JsonResponse({'status': 'error', 'error': 'JSON non valido.'}, status=400)

    password_mytaba = data.get('password_mytaba')
    if not password_mytaba or not request.user.check_password(str(password_mytaba)):
        _audit(request.user, portale, CredenzialiPortaliAudit.ESITO_PASSWORD_MYTABA)
        return JsonResponse({
            'status': 'error',
            'error': 'Password myTaba non corretta.',
        }, status=403)

    try:
        risultato = verifica_credenziali(portale)
    except CredenzialiPortaliError as exc:
        _audit(request.user, portale, CredenzialiPortaliAudit.ESITO_SERVIZIO)
        return JsonResponse({'status': 'error', 'error': exc.messaggio}, status=502)

    return _risposta_esito_login(
        request.user,
        portale,
        risultato,
        ok_msg='Accesso riuscito: le credenziali funzionano.',
        fail_msg='Accesso non riuscito: le credenziali sul Mac mini non sono valide.',
    )
