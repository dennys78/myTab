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
# Soglia Δ% (su media giornaliera) per etichetta stabile.
STABILE_BAND = Decimal('3')
# Un reparto conta solo se pesa almeno così sul totale (o ha movimento € rilevante).
MIN_SHARE_PCT = Decimal('3')
MIN_EURO_MOVIMENTO = Decimal('1000')


def _dec(value) -> Decimal:
    try:
        return Decimal(str(value))
    except Exception:
        return ZERO


def _money(value) -> float:
    return float(_dec(value).quantize(Decimal('0.01')))


def _fmt_euro(value) -> str:
    return f"€ {_money(value):,.2f}".replace(',', 'X').replace('.', ',').replace('X', '.')


def _pct(curr, prev) -> float | None:
    curr, prev = _dec(curr), _dec(prev)
    if prev <= 0:
        return None if curr <= 0 else None
    return float(((curr - prev) / prev * Decimal(100)).quantize(Decimal('0.1')))


def _format_delta(delta_pct) -> str:
    if delta_pct is None:
        return 'n/d'
    sign = '+' if delta_pct > 0 else ''
    return f'{sign}{delta_pct:.1f}%'.replace('.', ',')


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
    media = (totale / Decimal(len(by_day))) if by_day else ZERO
    return {
        'totale': totale,
        'by_dept': by_dept,
        'by_day': by_day,
        'labels': labels,
        'giorni': len(by_day),
        'media_giorno': media,
    }


def _share_pct(amount, totale) -> Decimal:
    if totale <= 0:
        return ZERO
    return (amount / totale * Decimal(100)).quantize(Decimal('0.1'))


def _is_material(amount_curr, amount_prev, totale_curr) -> bool:
    """Esclude micro-reparti che gonfiano le % senza impatto reale."""
    share = _share_pct(amount_curr, totale_curr) if totale_curr > 0 else ZERO
    if share >= MIN_SHARE_PCT:
        return True
    if amount_curr >= MIN_EURO_MOVIMENTO or amount_prev >= MIN_EURO_MOVIMENTO:
        return True
    return abs(amount_curr - amount_prev) >= MIN_EURO_MOVIMENTO


def _dept_rows(curr, prev) -> list[dict]:
    labels = {**prev['labels'], **curr['labels']}
    rows = []
    keys = set(curr['by_dept']) | set(prev['by_dept'])
    for key in keys:
        amount = curr['by_dept'].get(key, ZERO)
        prev_amt = prev['by_dept'].get(key, ZERO)
        if not _is_material(amount, prev_amt, curr['totale']):
            continue
        euro_delta = amount - prev_amt
        rows.append({
            'key': key,
            'label': labels.get(key, key),
            'amount': amount,
            'prev': prev_amt,
            'euro_delta': euro_delta,
            'delta_pct': _pct(amount, prev_amt),
            'share': float(_share_pct(amount, curr['totale'])),
        })
    return rows


def _build_bullets(curr, prev, andamento, delta_media_pct) -> list[str]:
    bullets: list[str] = []
    media_c = curr['media_giorno']
    media_p = prev['media_giorno']

    # 1) Confronto chiaro media/giorno (evita totali su periodi di lunghezza diversa).
    if curr['giorni'] and prev['giorni']:
        bullets.append(
            f"Media giornaliera {_fmt_euro(media_c)} su {curr['giorni']} giornate "
            f"(prima {_fmt_euro(media_p)} su {prev['giorni']}, {_format_delta(delta_media_pct)})."
        )
    elif curr['giorni']:
        bullets.append(
            f"Media giornaliera {_fmt_euro(media_c)} su {curr['giorni']} giornate "
            f"(periodo precedente senza chiusure confrontabili)."
        )

    rows = _dept_rows(curr, prev)
    if rows:
        # 2) Chi ha mosso di più il totale in euro (non la % più spettacolare).
        by_impact = sorted(rows, key=lambda r: r['euro_delta'], reverse=True)
        top = by_impact[0]
        if top['euro_delta'] > 0:
            bullets.append(
                f"{top['label']}: +{_fmt_euro(top['euro_delta'])} "
                f"({_format_delta(top['delta_pct'])}), "
                f"{str(top['share']).replace('.', ',')}% del totale "
                f"({_fmt_euro(top['amount'])})."
            )
        # 3) Maggior calo in euro tra i rilevanti.
        by_drop = sorted(rows, key=lambda r: r['euro_delta'])
        low = by_drop[0]
        if low['euro_delta'] < 0 and (not bullets or low['key'] != (by_impact[0]['key'] if by_impact else None)):
            bullets.append(
                f"{low['label']}: {_fmt_euro(low['euro_delta'])} "
                f"({_format_delta(low['delta_pct'])}) — "
                f"oggi {_fmt_euro(low['amount'])} "
                f"({str(low['share']).replace('.', ',')}% del mix)."
            )
        # Se manca un terzo punto: i due settori più pesanti.
        if len(bullets) < 3:
            by_share = sorted(rows, key=lambda r: r['amount'], reverse=True)[:2]
            if by_share:
                pezzi = []
                for row in by_share:
                    pezzi.append(
                        f"{row['label']} {_fmt_euro(row['amount'])} "
                        f"({str(row['share']).replace('.', ',')}%)"
                    )
                bullets.append('Mix principale: ' + '; '.join(pezzi) + '.')

    if not bullets:
        if andamento == 'in_crescita':
            bullets.append(f"Incasso medio giornaliero in crescita ({_format_delta(delta_media_pct)}).")
        elif andamento == 'in_calo':
            bullets.append(f"Incasso medio giornaliero in calo ({_format_delta(delta_media_pct)}).")
        else:
            bullets.append('Andamento stabile: nessun scostamento rilevante sui settori principali.')

    return bullets[:3]


def build_briefing(closures, period: str = 'month', *, today: date | None = None) -> dict:
    """Calcola andamento sulla media giornaliera e fino a 3 bullet operativi."""
    today = today or date.today()
    if period not in PERIODS:
        period = 'month'
    curr_start, curr_end, prev_start, prev_end = period_windows(period, today)
    curr = _aggregate(closures, curr_start, curr_end)
    prev = _aggregate(closures, prev_start, prev_end)

    delta_media_pct = _pct(curr['media_giorno'], prev['media_giorno'])
    delta_totale_pct = _pct(curr['totale'], prev['totale'])
    andamento = classify_andamento(delta_media_pct)
    bullets = _build_bullets(curr, prev, andamento, delta_media_pct)

    andamento_label = {
        'in_crescita': 'In crescita',
        'in_calo': 'In calo',
        'stabile': 'Stabile',
    }[andamento]

    note_giorni = ''
    if prev['giorni'] and curr['giorni'] and curr['giorni'] != prev['giorni']:
        note_giorni = f" · {curr['giorni']} gg vs {prev['giorni']} gg prec."

    headline = (
        f"{andamento_label}"
        + (f" ({_format_delta(delta_media_pct)} sulla media/giorno)" if delta_media_pct is not None else '')
        + f" · totale {_fmt_euro(curr['totale'])}"
        + note_giorni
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
        'delta_pct': delta_media_pct,
        'delta_totale_pct': delta_totale_pct,
        'totale': _money(curr['totale']),
        'totale_precedente': _money(prev['totale']),
        'media_giorno': _money(curr['media_giorno']),
        'media_giorno_precedente': _money(prev['media_giorno']),
        'giorni_chiusura': curr['giorni'],
        'giorni_precedente': prev['giorni'],
        'headline': headline,
        'bullets': bullets,
        'kpi': {
            'periodo': PERIOD_LABELS[period],
            'andamento': andamento_label,
            'delta_media_giorno_pct': delta_media_pct,
            'media_giorno': _money(curr['media_giorno']),
            'media_giorno_precedente': _money(prev['media_giorno']),
            'totale': _money(curr['totale']),
            'totale_precedente': _money(prev['totale']),
            'giorni_chiusura': curr['giorni'],
            'giorni_precedente': prev['giorni'],
            'bullets': bullets,
        },
    }


BRIEFING_AI_PROMPT = """Sei un analista per una tabaccheria italiana.
Ti passo SOLO fatti numerici già calcolati (JSON). Scrivi in italiano 2 o 3 frasi brevi:
- nessuna invenzione di numeri o percentuali non presenti
- niente elenchi lunghi, niente titoli
- spiega cosa conta davvero (media/giorno e settori con peso reale)
- un consiglio operativo concreto se i fatti lo supportano
Rispondi solo con testo piano, massimo 400 caratteri.

FATTI:
{kpi_json}
"""


def sintesi_prompt(kpi: dict) -> str:
    import json
    return BRIEFING_AI_PROMPT.format(kpi_json=json.dumps(kpi, ensure_ascii=False))
