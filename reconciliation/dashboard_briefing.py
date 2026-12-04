"""Briefing andamento dashboard: focus per categoria + analisi con suggerimenti."""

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
STABILE_BAND = Decimal('3')
MIN_SHARE_PCT = Decimal('3')
MIN_EURO_MOVIMENTO = Decimal('1000')
MAX_CATEGORIE = 6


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
    share = _share_pct(amount_curr, totale_curr) if totale_curr > 0 else ZERO
    if share >= MIN_SHARE_PCT:
        return True
    if amount_curr >= MIN_EURO_MOVIMENTO or amount_prev >= MIN_EURO_MOVIMENTO:
        return True
    return abs(amount_curr - amount_prev) >= MIN_EURO_MOVIMENTO


def _dept_rows(curr, prev) -> list[dict]:
    labels = {**prev['labels'], **curr['labels']}
    rows = []
    giorni = curr['giorni'] or 1
    for key in set(curr['by_dept']) | set(prev['by_dept']):
        amount = curr['by_dept'].get(key, ZERO)
        prev_amt = prev['by_dept'].get(key, ZERO)
        if not _is_material(amount, prev_amt, curr['totale']):
            continue
        delta_pct = _pct(amount, prev_amt)
        stato = classify_andamento(delta_pct)
        rows.append({
            'key': key,
            'label': labels.get(key, key),
            'amount': amount,
            'prev': prev_amt,
            'euro_delta': amount - prev_amt,
            'delta_pct': delta_pct,
            'share': float(_share_pct(amount, curr['totale'])),
            'media_giorno': amount / Decimal(giorni),
            'stato': stato,
        })
    rows.sort(key=lambda r: r['amount'], reverse=True)
    return rows


def _categorie_payload(rows: list[dict]) -> list[dict]:
    out = []
    for row in rows[:MAX_CATEGORIE]:
        out.append({
            'label': row['label'],
            'importo': _money(row['amount']),
            'share_pct': row['share'],
            'delta_pct': row['delta_pct'],
            'euro_delta': _money(row['euro_delta']),
            'media_giorno': _money(row['media_giorno']),
            'stato': row['stato'],
            'riga': (
                f"{row['label']}: {_fmt_euro(row['amount'])} "
                f"({str(row['share']).replace('.', ',')}% del mix) · "
                f"media/gg {_fmt_euro(row['media_giorno'])} · "
                f"{_format_delta(row['delta_pct'])} vs prec."
            ),
        })
    return out


def _build_analisi(categorie: list[dict], andamento: str, delta_media_pct, periodo_label: str) -> str:
    """Testo breve + suggerimenti, senza dipendere dall'IA."""
    if not categorie:
        return (
            f"Nel periodo ({periodo_label}) non ci sono categorie con peso sufficiente "
            f"per un confronto utile. Verifica che le chiusure abbiano i reparti valorizzati."
        )

    parti = []
    top = categorie[0]
    parti.append(
        f"Nel {periodo_label} il mix è guidato da {top['label']} "
        f"({str(top['share_pct']).replace('.', ',')}% · {_fmt_euro(top['importo'])})."
    )

    in_calo = [c for c in categorie if c['stato'] == 'in_calo']
    in_crescita = [c for c in categorie if c['stato'] == 'in_crescita']

    if in_calo:
        worst = min(in_calo, key=lambda c: c['euro_delta'])
        parti.append(
            f"{worst['label']} è in calo ({_format_delta(worst['delta_pct'])}, "
            f"{_fmt_euro(worst['euro_delta'])}): conviene controllare scorte, "
            f"visibilità in banco e confronto con le settimane migliori."
        )
    if in_crescita:
        best = max(in_crescita, key=lambda c: c['euro_delta'])
        if not in_calo or best['label'] != (in_calo and min(in_calo, key=lambda c: c['euro_delta'])['label']):
            parti.append(
                f"{best['label']} spinge il periodo ({_format_delta(best['delta_pct'])}): "
                f"mantieni disponibilità e posizione primaria."
            )

    if andamento == 'in_calo' and delta_media_pct is not None:
        parti.append(
            f"Nel complesso la media giornaliera è in calo ({_format_delta(delta_media_pct)}): "
            f"priorità al recupero della categoria in maggiore perdita euro."
        )
    elif andamento == 'in_crescita' and delta_media_pct is not None and not in_calo:
        parti.append(
            f"Media giornaliera in crescita ({_format_delta(delta_media_pct)}): "
            f"tieni d'occhio che il mix resti bilanciato e non dipenda da un solo reparto."
        )
    elif top['share_pct'] >= 60:
        parti.append(
            f"Concentrazione alta su {top['label']}: un calo lì peserebbe subito sull'incasso — "
            f"vale la pena rafforzare almeno una seconda categoria."
        )

    text = ' '.join(parti)
    return text[:520]


def build_briefing(closures, period: str = 'month', *, today: date | None = None) -> dict:
    today = today or date.today()
    if period not in PERIODS:
        period = 'month'
    curr_start, curr_end, prev_start, prev_end = period_windows(period, today)
    curr = _aggregate(closures, curr_start, curr_end)
    prev = _aggregate(closures, prev_start, prev_end)

    delta_media_pct = _pct(curr['media_giorno'], prev['media_giorno'])
    andamento = classify_andamento(delta_media_pct)
    rows = _dept_rows(curr, prev)
    categorie = _categorie_payload(rows)
    andamento_label = {
        'in_crescita': 'In crescita',
        'in_calo': 'In calo',
        'stabile': 'Stabile',
    }[andamento]

    headline = (
        f"{andamento_label}"
        + (f" · media/giorno {_format_delta(delta_media_pct)}" if delta_media_pct is not None else '')
        + f" · {curr['giorni']} giornate analizzate"
    )
    analisi = _build_analisi(categorie, andamento, delta_media_pct, PERIOD_LABELS[period])
    bullets = [c['riga'] for c in categorie[:4]]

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
        'totale': _money(curr['totale']),
        'totale_precedente': _money(prev['totale']),
        'media_giorno': _money(curr['media_giorno']),
        'media_giorno_precedente': _money(prev['media_giorno']),
        'giorni_chiusura': curr['giorni'],
        'giorni_precedente': prev['giorni'],
        'headline': headline,
        'categorie': categorie,
        'bullets': bullets,
        'analisi': analisi,
        'kpi': {
            'periodo': PERIOD_LABELS[period],
            'andamento': andamento_label,
            'delta_media_giorno_pct': delta_media_pct,
            'categorie': [
                {
                    'label': c['label'],
                    'importo': c['importo'],
                    'share_pct': c['share_pct'],
                    'delta_pct': c['delta_pct'],
                    'euro_delta': c['euro_delta'],
                    'stato': c['stato'],
                }
                for c in categorie
            ],
            'analisi_base': analisi,
        },
    }


BRIEFING_AI_PROMPT = """Sei un analista per una tabaccheria italiana.
Ti passo categorie con peso reale e una bozza di analisi. Riscrivi in italiano 3-5 frasi:
- resta ancorato ai numeri del JSON (niente inventare)
- parla per CATEGORIA, non del totale generico
- chiudi con 1-2 suggerimenti operativi concreti
- niente elenchi lunghi, niente titoli
Massimo 500 caratteri.

JSON:
{kpi_json}
"""


def sintesi_prompt(kpi: dict) -> str:
    import json
    return BRIEFING_AI_PROMPT.format(kpi_json=json.dumps(kpi, ensure_ascii=False))
