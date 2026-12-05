"""Briefing andamento dashboard: focus per categoria + analisi con suggerimenti."""

from __future__ import annotations

import calendar
from datetime import date, timedelta
from decimal import Decimal

ZERO = Decimal('0')
PERIODS = ('week', 'month', 'three', 'year')
PERIOD_LABELS = {
    'week': 'settimana corrente',
    'month': 'mese in corso',
    'three': 'ultimi tre mesi',
    'year': 'anno in corso',
}
STABILE_BAND = Decimal('3')
MIN_SHARE_PCT = Decimal('3')
MIN_EURO_MOVIMENTO = Decimal('1000')
MAX_CATEGORIE = 6
MESI_CONFRONTO = 3  # mesi precedenti, stesso intervallo giorni
MESI_IT = (
    'gennaio', 'febbraio', 'marzo', 'aprile', 'maggio', 'giugno',
    'luglio', 'agosto', 'settembre', 'ottobre', 'novembre', 'dicembre',
)
# Servizi / flussi non caratterizzanti per l'andamento commerciale
EXCLUDED_DEPTS = frozenset({
    'MOONEY',
    'MONEY',  # alias OCR
    'LIS',
    'PAGAMENTO FORNITORI',
    'PAG FORNITORI',
    'PAG. FORNITORI',
})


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


def _is_excluded_dept(name) -> bool:
    """Mooney, LIS, Pagamento Fornitori: servizi, esclusi dall'andamento."""
    key = _norm_dept(name)
    if not key:
        return False
    if key in EXCLUDED_DEPTS:
        return True
    # Varianti tipo "PAGAMENTO AI FORNITORI" / "PAG.FORNITORI"
    compact = key.replace('.', ' ').replace('-', ' ')
    compact = ' '.join(compact.split())
    if compact in EXCLUDED_DEPTS:
        return True
    if 'FORNITOR' in compact and compact.startswith('PAG'):
        return True
    return False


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


def _clamp_day(year: int, month: int, day: int) -> date:
    last = calendar.monthrange(year, month)[1]
    return date(year, month, min(day, last))


def period_windows(period: str, today: date) -> tuple[date, date, date, date]:
    """Per il mese confronta lo stesso intervallo giorni (1→oggi) col mese scorso."""
    if period not in PERIODS:
        period = 'month'
    if period == 'week':
        curr_start = today - timedelta(days=today.weekday())
        prev_end = curr_start - timedelta(days=1)
        prev_start = prev_end - timedelta(days=6)
        return curr_start, today, prev_start, prev_end
    if period == 'month':
        curr_start = today.replace(day=1)
        prev_month_end = curr_start - timedelta(days=1)
        prev_start = prev_month_end.replace(day=1)
        prev_end = _clamp_day(prev_start.year, prev_start.month, today.day)
        return curr_start, today, prev_start, prev_end
    if period == 'three':
        curr_start = _add_months(today.replace(day=1), -2)
        prev_end = curr_start - timedelta(days=1)
        prev_start = _add_months(prev_end.replace(day=1), -2)
        return curr_start, today, prev_start, prev_end
    curr_start = date(today.year, 1, 1)
    prev_end = _clamp_day(today.year - 1, today.month, today.day)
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
            if not key or _is_excluded_dept(key):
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


def _is_sunday(day: date) -> bool:
    return day.weekday() == 6


def _count_open_days(start: date, end: date) -> int:
    """Giorni di apertura (lun–sab) inclusivi; domeniche escluse."""
    if end < start:
        return 0
    total = 0
    day = start
    while day <= end:
        if not _is_sunday(day):
            total += 1
        day += timedelta(days=1)
    return total


def _remaining_open_days(today: date) -> int:
    """Giorni aperti ancora da lavorare: da domani a fine mese, senza domeniche."""
    days_in_month = calendar.monthrange(today.year, today.month)[1]
    month_end = date(today.year, today.month, days_in_month)
    return _count_open_days(today + timedelta(days=1), month_end)


def _project_close(amount, media_giorno, giorni_aperti_rimanenti: int) -> Decimal:
    if media_giorno <= 0 or giorni_aperti_rimanenti <= 0:
        return _dec(amount)
    return _dec(amount) + _dec(media_giorno) * Decimal(giorni_aperti_rimanenti)


def _dept_rows(curr, prev, *, recent=None, recent_prev=None, giorni_aperti_rimanenti: int | None = None) -> list[dict]:
    labels = {**prev['labels'], **curr['labels']}
    if recent:
        labels.update(recent.get('labels') or {})
    rows = []
    giorni = curr['giorni'] or 1
    for key in set(curr['by_dept']) | set(prev['by_dept']):
        amount = curr['by_dept'].get(key, ZERO)
        prev_amt = prev['by_dept'].get(key, ZERO)
        if not _is_material(amount, prev_amt, curr['totale']):
            continue
        delta_pct = _pct(amount, prev_amt)
        recent_amt = (recent or {}).get('by_dept', {}).get(key, ZERO)
        recent_prev_amt = (recent_prev or {}).get('by_dept', {}).get(key, ZERO)
        momentum_pct = _pct(recent_amt, recent_prev_amt) if recent else None
        media_giorno = amount / Decimal(giorni)
        proiezione = None
        if giorni_aperti_rimanenti is not None:
            proiezione = _project_close(amount, media_giorno, giorni_aperti_rimanenti)
        rows.append({
            'key': key,
            'label': labels.get(key, key),
            'amount': amount,
            'prev': prev_amt,
            'euro_delta': amount - prev_amt,
            'delta_pct': delta_pct,
            'share': float(_share_pct(amount, curr['totale'])),
            'media_giorno': media_giorno,
            'proiezione': proiezione,
            'stato': classify_andamento(delta_pct),
            'recent': recent_amt,
            'momentum_pct': momentum_pct,
        })
    rows.sort(key=lambda r: r['amount'], reverse=True)
    return rows


def _categorie_payload(rows: list[dict]) -> list[dict]:
    out = []
    for row in rows[:MAX_CATEGORIE]:
        proiezione = row.get('proiezione')
        out.append({
            'label': row['label'],
            'importo': _money(row['amount']),
            'share_pct': row['share'],
            'delta_pct': row['delta_pct'],
            'euro_delta': _money(row['euro_delta']),
            'media_giorno': _money(row['media_giorno']),
            'proiezione_fine_mese': _money(proiezione) if proiezione is not None else None,
            'stato': row['stato'],
            'momentum_pct': row.get('momentum_pct'),
            'riga': (
                f"{row['label']}: {_fmt_euro(row['amount'])} "
                f"({str(row['share']).replace('.', ',')}% del mix) · "
                f"media/gg {_fmt_euro(row['media_giorno'])} · "
                f"{_format_delta(row['delta_pct'])} vs stesso periodo prec."
                + (
                    f" · ultimi 7gg {_format_delta(row['momentum_pct'])}"
                    if row.get('momentum_pct') is not None else ''
                )
                + (
                    f" · prev. mese {_fmt_euro(proiezione)}"
                    if proiezione is not None else ''
                )
            ),
        })
    return out


def _priorita_spingere(rows: list[dict]) -> list[dict]:
    """Categorie su cui conviene spingere ora (peso + momentum/crescita)."""
    scored = []
    for row in rows:
        score = ZERO
        # Peso nel mix
        score += _dec(row['share']) * Decimal('2')
        # Crescita sul periodo
        if row['delta_pct'] is not None and row['delta_pct'] > 0:
            score += min(_dec(row['delta_pct']), Decimal('40'))
        # Momentum recente (ultimi 7 giorni)
        mom = row.get('momentum_pct')
        if mom is not None and mom > 0:
            score += min(_dec(mom), Decimal('30'))
        # Calo recente ma peso alto = opportunità di recupero
        if mom is not None and mom < -STABILE_BAND and row['share'] >= 8:
            score += Decimal('12')
            motivo = 'recupero: peso alto ma ultimi 7 giorni deboli'
        elif row['delta_pct'] is not None and row['delta_pct'] > STABILE_BAND:
            motivo = 'in spinta nel periodo: mantieni stock e visibilità'
        elif mom is not None and mom > STABILE_BAND:
            motivo = 'accelerazione negli ultimi 7 giorni'
        elif row['share'] >= 15:
            motivo = 'pilastro del mix: proteggilo e proponilo'
        else:
            motivo = 'categoria rilevante da presidiare'
        scored.append({
            'label': row['label'],
            'score': float(score),
            'motivo': motivo,
            'share_pct': row['share'],
            'delta_pct': row['delta_pct'],
            'momentum_pct': mom,
        })
    scored.sort(key=lambda r: r['score'], reverse=True)
    return scored[:3]


def _mese_label(day: date) -> str:
    return f"{MESI_IT[day.month - 1]} {day.year}"


def _mtd_slice(today: date, months_ago: int) -> tuple[date, date]:
    """Stesso intervallo calendario: dal 1 al giorno N del mese (N = oggi.day)."""
    start = _add_months(today.replace(day=1), -months_ago)
    if months_ago == 0:
        return start, today
    return start, _clamp_day(start.year, start.month, today.day)


def _average_dept_baseline(aggs: list[dict]) -> dict:
    """Media dei totali per reparto sui mesi di confronto (stesso intervallo giorni)."""
    if not aggs:
        return {'by_dept': {}, 'labels': {}, 'totale': ZERO, 'giorni': 0, 'media_giorno': ZERO}
    labels = {}
    sums: dict[str, Decimal] = {}
    counts: dict[str, int] = {}
    media_sum = ZERO
    tot_sum = ZERO
    usable = 0
    for agg in aggs:
        if agg['giorni'] <= 0:
            continue
        usable += 1
        media_sum += agg['media_giorno']
        tot_sum += agg['totale']
        labels.update(agg['labels'])
        for key, amount in agg['by_dept'].items():
            sums[key] = sums.get(key, ZERO) + amount
            counts[key] = counts.get(key, 0) + 1
    if usable <= 0:
        return {'by_dept': {}, 'labels': labels, 'totale': ZERO, 'giorni': 0, 'media_giorno': ZERO}
    by_dept = {
        key: (sums[key] / Decimal(counts[key]))
        for key in sums
    }
    return {
        'by_dept': by_dept,
        'labels': labels,
        'totale': tot_sum / Decimal(usable),
        'giorni': usable,
        'media_giorno': media_sum / Decimal(usable),
    }


def _mese_context(curr, today: date, confronti: list[dict], delta_vs_media_mesi) -> dict:
    days_in_month = calendar.monthrange(today.year, today.month)[1]
    giorni_trascorsi = today.day
    giorni_rimanenti = max(0, days_in_month - giorni_trascorsi)
    # Proiezione su giorni aperti (lun–sab): le domeniche non contano.
    giorni_aperti_rimanenti = _remaining_open_days(today)
    media = curr['media_giorno']
    proiezione = _project_close(curr['totale'], media, giorni_aperti_rimanenti)
    incompleto = giorni_trascorsi < days_in_month
    return {
        'incompleto': incompleto,
        'giorni_trascorsi': giorni_trascorsi,
        'giorni_mese': days_in_month,
        'giorni_rimanenti': giorni_rimanenti,
        'giorni_aperti_rimanenti': giorni_aperti_rimanenti,
        'domeniche_escluse': True,
        'totale_parziale': _money(curr['totale']),
        'proiezione_fine_mese': _money(proiezione),
        'media_giorno': _money(media),
        'media_mesi_precedenti': _money(
            sum((_dec(c['media_giorno']) for c in confronti), ZERO) / Decimal(len(confronti))
        ) if confronti else None,
        'delta_vs_mesi_precedenti_pct': delta_vs_media_mesi,
        'confronti': confronti,
    }


def _build_analisi(categorie, priorita, andamento, delta_media_pct, periodo_label, mese=None) -> str:
    if not categorie and not mese:
        return (
            f"Nel periodo ({periodo_label}) non ci sono categorie con peso sufficiente "
            f"per un confronto utile."
        )

    parti = []
    if mese and periodo_label == 'mese in corso':
        if mese.get('incompleto'):
            parti.append(
                f"Mese incompleto: giorno {mese['giorni_trascorsi']} di {mese['giorni_mese']} "
                f"(incassati {_fmt_euro(mese['totale_parziale'])})."
            )
        else:
            parti.append(
                f"Mese chiuso ({mese['giorni_mese']} giorni): "
                f"totale {_fmt_euro(mese['totale_parziale'])}."
            )
        if mese.get('media_mesi_precedenti') is not None and mese.get('delta_vs_mesi_precedenti_pct') is not None:
            parti.append(
                f"Media/giorno attuale {_fmt_euro(mese['media_giorno'])} vs "
                f"{_fmt_euro(mese['media_mesi_precedenti'])} negli stessi giorni "
                f"dei mesi precedenti ({_format_delta(mese['delta_vs_mesi_precedenti_pct'])}): "
                f"{'in crescita' if andamento == 'in_crescita' else 'in calo' if andamento == 'in_calo' else 'stabile'}."
            )
        if mese.get('incompleto'):
            aperti = mese.get('giorni_aperti_rimanenti', mese['giorni_rimanenti'])
            parti.append(
                f"Se la media resta {_fmt_euro(mese['media_giorno'])}/giorno aperto, "
                f"chiusura stimata del mese ≈ {_fmt_euro(mese['proiezione_fine_mese'])} "
                f"(mancano {aperti} giorni aperti, domeniche escluse)."
            )

    if categorie:
        top = categorie[0]
        parti.append(
            f"Il mix è guidato da {top['label']} "
            f"({str(top['share_pct']).replace('.', ',')}% · {_fmt_euro(top['importo'])})."
        )
        in_calo = [c for c in categorie if c['stato'] == 'in_calo']
        if in_calo:
            worst = min(in_calo, key=lambda c: c['euro_delta'])
            parti.append(
                f"Da recuperare: {worst['label']} ({_format_delta(worst['delta_pct'])}, "
                f"{_fmt_euro(worst['euro_delta'])}) — scorte a vista, proposta attiva in banco."
            )

    if priorita:
        top_p = priorita[0]
        parti.append(f"Cosa spingere ora: {top_p['label']} — {top_p['motivo']}.")
        if len(priorita) > 1:
            altri = ', '.join(p['label'] for p in priorita[1:3])
            parti.append(f"Secondarie da presidiare: {altri}.")

    return ' '.join(parti)[:700]


def build_briefing(closures, period: str = 'month', *, today: date | None = None) -> dict:
    today = today or date.today()
    if period not in PERIODS:
        period = 'month'

    recent_end = today
    recent_start = today - timedelta(days=6)
    recent_prev_end = recent_start - timedelta(days=1)
    recent_prev_start = recent_prev_end - timedelta(days=6)
    recent = _aggregate(closures, recent_start, recent_end)
    recent_prev = _aggregate(closures, recent_prev_start, recent_prev_end)

    confronti = []
    mese = None

    if period == 'month':
        curr_start, curr_end = _mtd_slice(today, 0)
        curr = _aggregate(closures, curr_start, curr_end)
        prev_aggs = []
        for months_ago in range(1, MESI_CONFRONTO + 1):
            start, end = _mtd_slice(today, months_ago)
            agg = _aggregate(closures, start, end)
            if agg['giorni'] <= 0:
                continue
            delta_m = _pct(curr['media_giorno'], agg['media_giorno'])
            confronti.append({
                'label': _mese_label(start),
                'start': start.isoformat(),
                'end': end.isoformat(),
                'giorni': agg['giorni'],
                'totale_parziale': _money(agg['totale']),
                'media_giorno': _money(agg['media_giorno']),
                'delta_pct': delta_m,
            })
            prev_aggs.append(agg)
        prev = _average_dept_baseline(prev_aggs)
        # Fallback: se non ci sono mesi precedenti, usa window classica
        if not prev_aggs:
            _cs, _ce, prev_start, prev_end = period_windows(period, today)
            prev = _aggregate(closures, prev_start, prev_end)
            prev_start_iso, prev_end_iso = prev_start.isoformat(), prev_end.isoformat()
        else:
            prev_start_iso = confronti[-1]['start']
            prev_end_iso = confronti[0]['end']
        delta_media_pct = _pct(curr['media_giorno'], prev['media_giorno'])
        andamento = classify_andamento(delta_media_pct)
        mese = _mese_context(curr, today, confronti, delta_media_pct)
        giorni_aperti_rimanenti = mese['giorni_aperti_rimanenti'] if mese.get('incompleto') else 0
    else:
        curr_start, curr_end, prev_start, prev_end = period_windows(period, today)
        curr = _aggregate(closures, curr_start, curr_end)
        prev = _aggregate(closures, prev_start, prev_end)
        prev_start_iso, prev_end_iso = prev_start.isoformat(), prev_end.isoformat()
        delta_media_pct = _pct(curr['media_giorno'], prev['media_giorno'])
        andamento = classify_andamento(delta_media_pct)
        giorni_aperti_rimanenti = None

    rows = _dept_rows(
        curr, prev,
        recent=recent, recent_prev=recent_prev,
        giorni_aperti_rimanenti=giorni_aperti_rimanenti,
    )
    categorie = _categorie_payload(rows)
    priorita = _priorita_spingere(rows)

    andamento_label = {
        'in_crescita': 'In crescita',
        'in_calo': 'In calo',
        'stabile': 'Stabile',
    }[andamento]

    if mese:
        headline = (
            f"{andamento_label}"
            + (f" · {_format_delta(delta_media_pct)} vs stessi giorni dei mesi prec." if delta_media_pct is not None else '')
            + f" · giorno {mese['giorni_trascorsi']}/{mese['giorni_mese']}"
            + f" · chiusura stimata {_fmt_euro(mese['proiezione_fine_mese'])}"
        )
    else:
        headline = (
            f"{andamento_label}"
            + (f" · ritmo {_format_delta(delta_media_pct)}" if delta_media_pct is not None else '')
            + f" · {PERIOD_LABELS[period]}"
        )

    analisi = _build_analisi(
        categorie, priorita, andamento, delta_media_pct, PERIOD_LABELS[period], mese=mese,
    )

    return {
        'period': period,
        'periodo_label': PERIOD_LABELS[period],
        'curr_start': curr_start.isoformat(),
        'curr_end': curr_end.isoformat(),
        'prev_start': prev_start_iso,
        'prev_end': prev_end_iso,
        'andamento': andamento,
        'andamento_label': andamento_label,
        'delta_pct': delta_media_pct,
        'totale': _money(curr['totale']),
        'totale_precedente': _money(prev['totale']),
        'media_giorno': _money(curr['media_giorno']),
        'media_giorno_precedente': _money(prev['media_giorno']),
        'giorni_chiusura': curr['giorni'],
        'giorni_precedente': prev.get('giorni') or 0,
        'headline': headline,
        'categorie': categorie,
        'priorita': priorita,
        'mese': mese,
        'bullets': [c['riga'] for c in categorie[:4]],
        'analisi': analisi,
        'kpi': {
            'periodo': PERIOD_LABELS[period],
            'andamento': andamento_label,
            'delta_media_giorno_pct': delta_media_pct,
            'mese': mese,
            'categorie': [
                {
                    'label': c['label'],
                    'importo': c['importo'],
                    'share_pct': c['share_pct'],
                    'delta_pct': c['delta_pct'],
                    'euro_delta': c['euro_delta'],
                    'momentum_7gg_pct': c.get('momentum_pct'),
                    'proiezione_fine_mese': c.get('proiezione_fine_mese'),
                    'stato': c['stato'],
                }
                for c in categorie
            ],
            'priorita_spingere': priorita,
            'analisi_base': analisi,
        },
    }


BRIEFING_AI_PROMPT = """Sei il consulente operativo di una tabaccheria italiana.
Hai JSON sul MESE IN CORSO (spesso incompleto): giorni trascorsi, confronto con gli STESSI giorni
dei mesi precedenti, proiezione di chiusura su giorni APERTI (domeniche escluse),
categorie con proiezione_fine_mese e priorità.

Scrivi in italiano 4-6 frasi utili al bancone:
1) sei in crescita/calo/stabile rispetto agli stessi giorni dei mesi scorsi (cita la %)
2) se il ritmo resta così, come chiuderete il mese (proiezione, ricordando che la domenica siete chiusi)
3) 1-2 categorie da SPINGERE subito e perché (cita anche la previsione di chiusura se utile)
4) 1 categoria da recuperare se in calo, con un'azione concreta

Regole: usa solo i numeri del JSON; niente titoli; niente elenchi lunghi; massimo 700 caratteri.

JSON:
{kpi_json}
"""


def sintesi_prompt(kpi: dict) -> str:
    import json
    return BRIEFING_AI_PROMPT.format(kpi_json=json.dumps(kpi, ensure_ascii=False))
