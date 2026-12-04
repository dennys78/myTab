"""Briefing andamento dashboard: KPI deterministici su chiusure + eventuale sintesi IA."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

ZERO = Decimal('0')
PERIODS = ('week', 'month', 'three', 'year')
PERIOD_LABELS = {
    'week': 'settimana corrente',
    'month': 'mese corrente',
    'three': 'ultimi tre mesi',
    'year': 'anno corrente',
}
# Soglia Δ% tra periodi per etichetta stabile.
STABILE_BAND = Decimal('3')


def _dec(value) -> Decimal:
    try:
        return Decimal(str(value))
    except Exception:
        return ZERO


def _money(value) -> float:
    return float(_dec(value).quantize(Decimal('0.01')))


def _pct(curr, prev) -> float | None:
    curr, prev = _dec(curr), _dec(prev)
    if prev <= 0:
        return None if curr <= 0 else 100.0
    return float(((curr - prev) / prev * Decimal(100)).quantize(Decimal('0.1')))


def _norm_dept(name) -> str:
    return ' '.join(str(name or '').upper().split())


def item_incassato(item) -> Decimal:
    entrate = _dec(item.get('entrate'))
    if entrate > 0:
        return entrate
    saldo = _dec(item.get('saldo'))
    return saldo if saldo > 0 else ZERO


def closure_incassato(closure) -> Decimal:
    return sum((item_incassato(item) for item in (closure.get('items') or [])), ZERO)


def _add_months(day: date, months: int) -> date:
    month_index = day.month - 1 + months
    year = day.year + month_index // 12
    month = month_index % 12 + 1
    return date(year, month, 1)


def period_windows(period: str, today: date) -> tuple[date, date, date, date]:
    """Restituisce (curr_start, curr_end, prev_start, prev_end)."""
    if period not in PERIODS:
        period = 'month'
    if period == 'week':
        curr_start = today - timedelta(days=today.weekday())
        prev_end = curr_start - timedelta(days=1)
        prev_start = prev_end - timedelta(days=6)
        return curr_start, today, prev_start, prev_end
    if period == 'month':
        curr_start = today.replace(day=1)
        prev_end = curr_start - timedelta(days=1)
        prev_start = prev_end.replace(day=1)
        return curr_start, today, prev_start, prev_end
    if period == 'three':
        curr_start = _add_months(today.replace(day=1), -2)
        prev_end = curr_start - timedelta(days=1)
        prev_start = _add_months(prev_end.replace(day=1), -2)
        return curr_start, today, prev_start, prev_end
    # year: YTD vs stesso intervallo anno precedente
    curr_start = date(today.year, 1, 1)
    try:
        prev_end = date(today.year - 1, today.month, today.day)
    except ValueError:
        prev_end = date(today.year - 1, today.month, 28)
    prev_start = date(today.year - 1, 1, 1)
    return curr_start, today, prev_start, prev_end


def classify_andamento(delta_pct) -> str:
    if delta_pct is None:
        return 'stabile'
    delta = _dec(delta_pct)
    if delta > STABILE_BAND:
        return 'in_crescita'
    if delta < -STABILE_BAND:
        return 'in_calo'
    return 'stabile'


def _in_range(day: date, start: date, end: date) -> bool:
    return start <= day <= end


def _parse_day(value) -> date | None:
    if isinstance(value, date):
        return value
    text = str(value or '')[:10]
    try:
        y, m, d = text.split('-')
        return date(int(y), int(m), int(d))
    except Exception:
        return None


def _aggregate(closures, start: date, end: date):
    totale = ZERO
    by_dept: dict[str, Decimal] = {}
    by_day: dict[date, Decimal] = {}
    labels: dict[str, str] = {}
    for closure in closures or []:
        day = _parse_day(closure.get('date'))
        if day is None or not _in_range(day, start, end):
            continue
        day_total = ZERO
        for item in closure.get('items') or []:
            amount = item_incassato(item)
            if amount <= 0:
                continue
            key = _norm_dept(item.get('descrizione'))
            if not key:
                continue
            labels.setdefault(key, str(item.get('descrizione') or key).strip() or key)
            by_dept[key] = by_dept.get(key, ZERO) + amount
            day_total += amount
        if day_total > 0:
            by_day[day] = by_day.get(day, ZERO) + day_total
            totale += day_total
    return {
        'totale': totale,
        'by_dept': by_dept,
        'by_day': by_day,
        'labels': labels,
        'giorni': len(by_day),
    }


def _format_delta(delta_pct) -> str:
    if delta_pct is None:
        return 'n/d'
    sign = '+' if delta_pct > 0 else ''
    return f'{sign}{delta_pct:.1f}%'.replace('.', ',')


def _build_bullets(curr, prev, andamento, delta_pct) -> list[str]:
    bullets: list[str] = []
    labels = {**prev['labels'], **curr['labels']}
    dept_deltas = []
    for key, amount in curr['by_dept'].items():
        prev_amt = prev['by_dept'].get(key, ZERO)
        if amount <= 0 and prev_amt <= 0:
            continue
        dlt = _pct(amount, prev_amt)
        share = float((amount / curr['totale'] * 100).quantize(Decimal('0.1'))) if curr['totale'] > 0 else 0.0
        dept_deltas.append({
            'key': key,
            'label': labels.get(key, key),
            'delta': dlt,
            'share': share,
            'amount': amount,
        })

    growing = [d for d in dept_deltas if d['delta'] is not None and d['delta'] > STABILE_BAND]
    falling = [d for d in dept_deltas if d['delta'] is not None and d['delta'] < -STABILE_BAND]
    growing.sort(key=lambda d: d['delta'], reverse=True)
    falling.sort(key=lambda d: d['delta'])

    if growing:
        top = growing[0]
        bullets.append(
            f"{top['label']}: in crescita ({_format_delta(top['delta'])}), "
            f"pesa il {str(top['share']).replace('.', ',')}% del totale."
        )
    if falling:
        low = falling[0]
        bullets.append(
            f"{low['label']}: in calo ({_format_delta(low['delta'])}) — "
            f"verifica mix e copertura nel periodo."
        )

    if curr['giorni'] > 0 and curr['totale'] > 0:
        media = curr['totale'] / Decimal(curr['giorni'])
        sotto = sum(1 for value in curr['by_day'].values() if value < media)
        if sotto:
            bullets.append(
                f"{sotto} giornate su {curr['giorni']} sotto la media giornaliera "
                f"(€ {_money(media):.2f})."
            )

    if not bullets:
        if andamento == 'in_crescita':
            bullets.append(f"Incasso complessivo in crescita ({_format_delta(delta_pct)}) rispetto al periodo precedente.")
        elif andamento == 'in_calo':
            bullets.append(f"Incasso complessivo in calo ({_format_delta(delta_pct)}) rispetto al periodo precedente.")
        else:
            bullets.append('Incasso stabile rispetto al periodo precedente; nessun reparto con scostamento rilevante.')

    return bullets[:3]


def build_briefing(closures, period: str = 'month', *, today: date | None = None) -> dict:
    """Calcola andamento, Δ% e fino a 3 bullet operativi."""
    today = today or date.today()
    if period not in PERIODS:
        period = 'month'
    curr_start, curr_end, prev_start, prev_end = period_windows(period, today)
    curr = _aggregate(closures, curr_start, curr_end)
    prev = _aggregate(closures, prev_start, prev_end)
    delta_pct = _pct(curr['totale'], prev['totale'])
    andamento = classify_andamento(delta_pct)
    bullets = _build_bullets(curr, prev, andamento, delta_pct)

    andamento_label = {
        'in_crescita': 'In crescita',
        'in_calo': 'In calo',
        'stabile': 'Stabile',
    }[andamento]

    headline = (
        f"{andamento_label}"
        + (f" ({_format_delta(delta_pct)} vs periodo prec.)" if delta_pct is not None else '')
        + f" · € {_money(curr['totale']):,.2f}".replace(',', 'X').replace('.', ',').replace('X', '.')
    )

    return {
        'period': period,
        'periodo_label': PERIOD_LABELS[period],
        'curr_start': curr_start.isoformat(),
        'curr_end': curr_end.isoformat(),
        'prev_start': prev_start.isoformat(),
        'prev_end': prev_end.isoformat(),
        'andamento': andamento,
        'andamento_label': andamento_label,
        'delta_pct': delta_pct,
        'totale': _money(curr['totale']),
        'totale_precedente': _money(prev['totale']),
        'giorni_chiusura': curr['giorni'],
        'headline': headline,
        'bullets': bullets,
        'kpi': {
            'periodo': PERIOD_LABELS[period],
            'andamento': andamento_label,
            'delta_pct': delta_pct,
            'totale': _money(curr['totale']),
            'totale_precedente': _money(prev['totale']),
            'giorni_chiusura': curr['giorni'],
            'bullets': bullets,
        },
    }


BRIEFING_AI_PROMPT = """Sei un analista per una tabaccheria italiana.
Ti passo SOLO fatti numerici già calcolati (JSON). Scrivi in italiano 2 o 3 frasi brevi:
- nessuna invenzione di numeri o percentuali non presenti
- niente elenchi lunghi, niente titoli
- un consiglio operativo concreto sui settori se i fatti lo supportano
Rispondi solo con testo piano, massimo 400 caratteri.

FATTI:
{kpi_json}
"""


def sintesi_prompt(kpi: dict) -> str:
    import json
    return BRIEFING_AI_PROMPT.format(kpi_json=json.dumps(kpi, ensure_ascii=False))
