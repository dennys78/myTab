"""Endpoint briefing andamento dashboard."""

from __future__ import annotations

import json
import logging
import os
import urllib.parse
import urllib.request

from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.http import require_POST

from .company_scope import bind_company
from .dashboard_briefing import PERIODS, build_briefing, sintesi_prompt
from .models import CashClosure
from .views import (
    _default_ai_provider,
    _dept_name,
    _effective_ai_provider,
    _get_gemini_key,
    _get_groq_key,
    _resolve_ai_provider,
    require_admin,
)

logger = logging.getLogger(__name__)


def _closures_payload(company):
    rows = []
    qs = CashClosure.objects.filter(company=company).prefetch_related('items')
    for closure in qs:
        items = []
        for item in closure.items.all():
            items.append({
                'descrizione': _dept_name(item.department_name),
                'entrate': float(item.incomes),
                'uscite': float(item.expenses),
                'saldo': float(item.balance),
            })
        rows.append({'date': closure.date.isoformat(), 'items': items})
    return rows


def _sintesi_groq(prompt: str) -> str:
    api_key = _get_groq_key()
    if not api_key:
        raise ValueError('Chiave Groq assente')
    from openai import OpenAI
    model = (
        os.environ.get('GROQ_TEXT_MODEL')
        or 'llama-3.3-70b-versatile'
    ).strip()
    client = OpenAI(api_key=api_key, base_url='https://api.groq.com/openai/v1')
    response = client.chat.completions.create(
        model=model,
        temperature=0.3,
        max_tokens=500,
        messages=[{'role': 'user', 'content': prompt}],
    )
    text = (response.choices[0].message.content or '').strip()
    if not text:
        raise ValueError('Risposta Groq vuota')
    return text[:700]


def _sintesi_gemini(prompt: str) -> str:
    api_key = _get_gemini_key()
    if not api_key:
        raise ValueError('Chiave Gemini assente')
    models = [
        (os.environ.get('GEMINI_TEXT_MODEL') or '').strip(),
        'gemini-2.5-flash',
        'gemini-flash-latest',
        'gemini-2.0-flash',
    ]
    models = [m for m in models if m]
    last_exc = None
    for model in models:
        url = (
            f'https://generativelanguage.googleapis.com/v1beta/models/'
            f'{urllib.parse.quote(model, safe="")}:generateContent'
            f'?key={urllib.parse.quote(api_key)}'
        )
        payload = {
            'contents': [{'role': 'user', 'parts': [{'text': prompt}]}],
            'generationConfig': {'temperature': 0.3, 'maxOutputTokens': 500},
        }
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode('utf-8'),
            headers={'Content-Type': 'application/json'},
            method='POST',
        )
        try:
            with urllib.request.urlopen(req, timeout=60) as response:
                result = json.loads(response.read().decode('utf-8'))
            candidates = result.get('candidates') or []
            if not candidates:
                raise ValueError(f'Gemini senza candidates ({model})')
            parts = (candidates[0].get('content') or {}).get('parts') or []
            text = ''.join(str(part.get('text') or '') for part in parts).strip()
            if not text:
                raise ValueError(f'Risposta Gemini vuota ({model})')
            return text[:700]
        except Exception as exc:
            last_exc = exc
            logger.warning('briefing Gemini modello %s fallito: %s', model, exc)
            continue
    raise last_exc or ValueError('Gemini non disponibile')


def _sintesi_ia(kpi: dict, user=None, company=None) -> tuple[str | None, str | None]:
    """Restituisce (testo, errore)."""
    prompt = sintesi_prompt(kpi)
    preferred = _resolve_ai_provider(user, company) if user is not None else _default_ai_provider()
    provider = _effective_ai_provider(preferred)
    order = [provider, 'groq' if provider == 'gemini' else 'gemini']
    errors = []
    for name in order:
        try:
            if name == 'groq' and _get_groq_key():
                return _sintesi_groq(prompt), None
            if name == 'gemini' and _get_gemini_key():
                return _sintesi_gemini(prompt), None
        except Exception as exc:
            msg = str(exc)[:180]
            errors.append(f'{name}: {msg}')
            logger.warning('sintesi IA briefing (%s) fallita: %s', name, exc)
    if not _get_groq_key() and not _get_gemini_key():
        return None, 'Nessuna chiave API configurata'
    return None, '; '.join(errors) if errors else 'IA non disponibile'


@require_admin
@require_POST
def api_dashboard_briefing(request):
    company, err = bind_company(request)
    if err:
        return err
    try:
        data = json.loads(request.body or '{}')
    except json.JSONDecodeError:
        return JsonResponse({'status': 'error', 'error': 'JSON non valido'}, status=400)
    period = str(data.get('period') or 'month').strip()
    if period not in PERIODS:
        return JsonResponse({'status': 'error', 'error': 'Periodo non valido.'}, status=400)
    use_ai = data.get('use_ai', True) is not False
    today = timezone.localdate()
    briefing = build_briefing(_closures_payload(company), period, today=today)
    ai_error = None
    sintesi = None
    if use_ai:
        sintesi, ai_error = _sintesi_ia(briefing['kpi'], request.user, company)
    briefing['sintesi'] = sintesi
    briefing['ai_used'] = bool(sintesi)
    briefing['ai_error'] = ai_error
    if sintesi:
        briefing['analisi'] = sintesi
    return JsonResponse({'status': 'success', 'briefing': briefing})
