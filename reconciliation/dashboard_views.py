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


def _sintesi_groq(prompt: str) -> str | None:
    api_key = _get_groq_key()
    if not api_key:
        return None
    from openai import OpenAI
    model = (os.environ.get('GROQ_TEXT_MODEL') or os.environ.get('GROQ_VISION_MODEL') or 'llama-3.3-70b-versatile').strip()
    client = OpenAI(api_key=api_key, base_url='https://api.groq.com/openai/v1')
    response = client.chat.completions.create(
        model=model,
        temperature=0.2,
        max_tokens=220,
        messages=[{'role': 'user', 'content': prompt}],
    )
    text = (response.choices[0].message.content or '').strip()
    return text[:400] or None


def _sintesi_gemini(prompt: str) -> str | None:
    api_key = _get_gemini_key()
    if not api_key:
        return None
    model = (os.environ.get('GEMINI_TEXT_MODEL') or os.environ.get('GEMINI_VISION_MODEL') or 'gemini-2.5-flash').strip()
    url = (
        f'https://generativelanguage.googleapis.com/v1beta/models/'
        f'{urllib.parse.quote(model, safe="")}:generateContent'
        f'?key={urllib.parse.quote(api_key)}'
    )
    payload = {
        'contents': [{'role': 'user', 'parts': [{'text': prompt}]}],
        'generationConfig': {'temperature': 0.2, 'maxOutputTokens': 220},
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode('utf-8'),
        headers={'Content-Type': 'application/json'},
        method='POST',
    )
    with urllib.request.urlopen(req, timeout=45) as response:
        result = json.loads(response.read().decode('utf-8'))
    candidates = result.get('candidates') or []
    if not candidates:
        return None
    parts = (candidates[0].get('content') or {}).get('parts') or []
    text = ''.join(str(part.get('text') or '') for part in parts).strip()
    return text[:400] or None


def _sintesi_ia(kpi: dict, user=None, company=None) -> str | None:
    prompt = sintesi_prompt(kpi)
    provider = _resolve_ai_provider(user, company) if user is not None else _default_ai_provider()
    try:
        if provider == 'groq':
            return _sintesi_groq(prompt) or _sintesi_gemini(prompt)
        return _sintesi_gemini(prompt) or _sintesi_groq(prompt)
    except Exception as exc:
        logger.warning('sintesi IA briefing fallita: %s', exc)
        return None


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
    sintesi = _sintesi_ia(briefing['kpi'], request.user, company) if use_ai else None
    briefing['sintesi'] = sintesi
    briefing['ai_used'] = bool(sintesi)
    if sintesi:
        briefing['analisi'] = sintesi
    return JsonResponse({'status': 'success', 'briefing': briefing})
