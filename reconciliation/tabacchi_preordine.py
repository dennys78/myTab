"""Calcolo delle stecche tabacchi. Non legge i database: lavora sul JSON dell'agente."""

from __future__ import annotations

import io
from datetime import date, timedelta
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_UP
from pathlib import Path

CENT = Decimal('0.01')
GRAM = Decimal('0.001')
ZERO = Decimal('0')
GIORNI_VALIDI = (5, 7, 10, 14)
DEFAULT_COPERURA = 7
DEFAULT_SCORTA_PCT = 200
SCORTA_PCT_MIN = 10
SCORTA_PCT_MAX = 250
PESO_RECENTE = 7
PESO_MEDIO = 14
DEFAULT_GIORNO_CONSEGNA = 0  # lunedì

FAMIGLIE = (
    'Sigarette',
    'Tabacco riscaldato',
    'Trinciati',
    'Sigari e sigaretti',
    'Altri tabacchi',
    'Dispositivi',
    'Solidi',
)

_CATEGORIA_FAMIGLIA = {
    'SIGARETTE': 'Sigarette',
    'PRODOTTI DA INALAZIONE SENZA COMBUSTIONE (PLI)': 'Tabacco riscaldato',
    'TABACCHI DA INALAZIONE SENZA COMBUSTIONE': 'Tabacco riscaldato',
    'TRINCIATI PER SIGARETTE': 'Trinciati',
    'SIGARI': 'Sigari e sigaretti',
    'SIGARETTI': 'Sigari e sigaretti',
    'DISPOSITIVI ELETTRONICI E ALTRI PRODOTTI': 'Dispositivi',
    'SIGARETTE ELETTRONICHE': 'Dispositivi',
    'SIGARETTE ELETTRONICHE RICARICABILI E RICARICHE': 'Dispositivi',
    'SIGARETTE ELETTRONICHE MONOUSO': 'Dispositivi',
    'PRODOTTI SENZA COMBUSTIONE - SOLIDI DIVERSI DA TABACCO': 'Solidi',
    'NICOTINE POUCHES': 'Solidi',
}


def _decimal(value) -> Decimal:
    if isinstance(value, Decimal):
        return value
    if value is None or value == '':
        return ZERO
    return Decimal(str(value))


def _money(value) -> Decimal:
    return _decimal(value).quantize(CENT, rounding=ROUND_HALF_UP)


def _kg(value) -> Decimal:
    return _decimal(value).quantize(GRAM, rounding=ROUND_HALF_UP)


def _day(value):
    if isinstance(value, date):
        return value
    text = str(value or '')[:10]
    return date.fromisoformat(text)


def _iso(day: date) -> str:
    return day.isoformat()


def _text_code(value) -> str:
    text = str(value or '').strip()
    if text.endswith('.0') and text[:-2].isdigit():
        return text[:-2]
    return text


def famiglia_da_categoria(categoria) -> str:
    key = ' '.join(str(categoria or '').strip().upper().split())
    return _CATEGORIA_FAMIGLIA.get(key, 'Altri tabacchi')


def unita_ordine(prezzo, prezzo_kg, minimo_grammi):
    """Restituisce (pacchetti_per_unita, kg_per_unita) oppure (None, motivo)."""
    prezzo = _decimal(prezzo)
    prezzo_kg = _decimal(prezzo_kg)
    minimo = _decimal(minimo_grammi)
    if prezzo <= 0 or prezzo_kg <= 0 or minimo <= 0:
        return None, 'parametri mancanti'
    raw = (minimo * prezzo_kg) / (Decimal('1000') * prezzo)
    unita = int(raw.to_integral_value(rounding=ROUND_HALF_UP))
    if unita <= 0:
        return None, 'unità zero'
    return unita, _kg(minimo / Decimal('1000'))


def unita_ordine_dispositivo(pacstecca):
    """Confezione dispositivo/solido: pezzi per unità d'ordine, senza kg."""
    pezzi = int(_decimal(pacstecca))
    if pezzi <= 0:
        pezzi = 1
    return pezzi, ZERO


def is_dispositivo(articolo) -> bool:
    if (articolo or {}).get('tipo') == 'dispositivo':
        return True
    return famiglia_da_categoria((articolo or {}).get('categoria')) in {'Dispositivi', 'Solidi'}


def giorni_alla_consegna(oggi, ultimo_chiuso, data_consegna) -> int:
    oggi = _day(oggi)
    ultimo = _day(ultimo_chiuso)
    consegna = _day(data_consegna)
    inizio = oggi if oggi > ultimo else ultimo + timedelta(days=1)
    return max(0, (consegna - inizio).days)


def inizio_vendite(oggi, ultimo_chiuso):
    oggi = _day(oggi)
    ultimo = _day(ultimo_chiuso)
    return oggi if oggi > ultimo else ultimo + timedelta(days=1)


def prossimo_giorno_consegna(oggi, weekday=DEFAULT_GIORNO_CONSEGNA):
    """Prossimo giorno di consegna Logista dopo oggi (0=lunedì … 6=domenica)."""
    day = _day(oggi)
    target = int(weekday) % 7
    delta = (target - day.weekday()) % 7
    if delta == 0:
        delta = 7
    return day + timedelta(days=delta)


def _peso(ultimo, day) -> int:
    age = (ultimo - day).days
    if age < PESO_RECENTE:
        return 3
    if age < PESO_MEDIO:
        return 2
    return 1


def media_riferimento(vendite, giacenze, giorni_apertura, ultimo, pacchetti_per_unita):
    """Media pesata pacchetti/giorno. Esclude i giorni in cui l'articolo era esaurito."""
    ultimo = _day(ultimo)
    start = ultimo - timedelta(days=27)
    unita = _decimal(pacchetti_per_unita)
    soglia = max(Decimal('2'), unita * Decimal('0.10'))
    sales = {_day(key): _decimal(value) for key, value in (vendite or {}).items()}
    stocks = {_day(key): _decimal(value) for key, value in (giacenze or {}).items()}
    opening = sorted({_day(day) for day in (giorni_apertura or []) if start <= _day(day) <= ultimo})
    numeratore = ZERO
    denominatore = ZERO
    esclusi = 0
    for day in opening:
        venduto = sales.get(day, ZERO)
        precedente = stocks.get(day - timedelta(days=1))
        if precedente is not None and precedente <= soglia and venduto <= max(precedente, ZERO):
            esclusi += 1
            continue
        peso = _peso(ultimo, day)
        numeratore += venduto * peso
        denominatore += Decimal(peso)
    media = (numeratore / denominatore) if denominatore else ZERO
    return media, esclusi


def settimane_vendite(vendite, ultimo):
    """Totali pezzi per le 4 settimane precedenti: S1 finisce in U, poi S2, S3, S4."""
    ultimo = _day(ultimo)
    sales = {_day(key): _decimal(value) for key, value in (vendite or {}).items()}
    totali = []
    for index in range(4):
        end = ultimo - timedelta(days=7 * index)
        start = end - timedelta(days=6)
        totali.append(int(sum(
            (qty for day, qty in sales.items() if start <= day <= end),
            ZERO,
        )))
    return totali


def normalizza_scorta_pct(value, default=DEFAULT_SCORTA_PCT):
    try:
        pct = int(value)
    except (TypeError, ValueError):
        return default
    return max(SCORTA_PCT_MIN, min(SCORTA_PCT_MAX, pct))


def proposta_unita(media, giacenza, pacchetti_per_unita, giorni_copertura, alla_distanza, scorta_pct=DEFAULT_SCORTA_PCT):
    media = _decimal(media)
    giacenza = _decimal(giacenza)
    unita_size = _decimal(pacchetti_per_unita)
    distanza = _decimal(alla_distanza)
    copertura = int(giorni_copertura)
    fattore = Decimal(normalizza_scorta_pct(scorta_pct)) / Decimal('100')
    alla = max(ZERO, giacenza - media * distanza)
    target = media * copertura * fattore
    mancano = target - alla
    soglia = Decimal('0.25') * unita_size
    if unita_size <= 0 or mancano < soglia:
        pezzi = 0
    else:
        pezzi = int((mancano / unita_size).to_integral_value(rounding=ROUND_CEILING))
    if media == 0:
        giorni_fine = None
    else:
        giorni_fine = int((max(ZERO, giacenza) / media).to_integral_value(rounding=ROUND_FLOOR))
    return {
        'alla_consegna': alla,
        'unita': pezzi,
        'giorni_fine': giorni_fine,
    }


def urgenza_data_fine(giorni_fine, giorni_alla, giorni_copertura):
    if giorni_fine is None:
        return 'normale'
    if giorni_fine <= int(giorni_alla):
        return 'rossa'
    if giorni_fine < int(giorni_alla) + int(giorni_copertura) + 3:
        return 'arancione'
    return 'normale'


def proiezione_dopo_ordine(
    media,
    giacenza,
    pacchetti_per_unita,
    unita_ordinate,
    giorni_alla,
    giorni_copertura,
    data_consegna,
):
    """Stima scorta dopo consegna e a fine copertura, inclusa la merce ordinata."""
    media = _decimal(media)
    giacenza = _decimal(giacenza)
    unita_size = _decimal(pacchetti_per_unita)
    distanza = _decimal(giorni_alla)
    copertura = int(giorni_copertura)
    pezzi_ordine = max(0, int(unita_ordinate or 0)) * unita_size
    alla = max(ZERO, giacenza - media * distanza)
    dopo_consegna = alla + pezzi_ordine
    residuo = dopo_consegna - media * copertura
    if media <= 0:
        giorni_con_ordine = None
        data_copre_fino = None
        urgenza = 'normale'
    else:
        giorni_con_ordine = int((dopo_consegna / media).to_integral_value(rounding=ROUND_FLOOR))
        consegna = _day(data_consegna)
        data_copre_fino = consegna + timedelta(days=giorni_con_ordine) if consegna else None
        if residuo < 0:
            urgenza = 'rossa'
        elif residuo < media * Decimal('3'):
            urgenza = 'arancione'
        else:
            urgenza = 'normale'
    return {
        'giacenza_dopo_consegna': dopo_consegna,
        'residuo_copertura': residuo,
        'giorni_con_ordine': giorni_con_ordine,
        'data_copre_fino': data_copre_fino,
        'urgenza_copertura': urgenza,
    }


def _vendite_ultime_4_settimane(vendite, ultimo):
    """Taglia le vendite giornaliere alla finestra di 28 giorni che termina in ``ultimo``."""
    ultimo = _day(ultimo)
    if not ultimo:
        return {}
    start = ultimo - timedelta(days=27)
    out = {}
    for key, value in (vendite or {}).items():
        day = _day(key)
        if day is None or day < start or day > ultimo:
            continue
        out[_iso(day)] = value
    return out


# Sotto questa soglia (pz in 4 settimane) i dispositivi non vengono auto-proposti:
# una vendita isolata non deve riempire «Da ordinare».
MIN_VENDUTO_DISPOSITIVI_4SETT = 2


def calcola_righe(
    dati_agente,
    oggi,
    *,
    giorni_copertura=DEFAULT_COPERURA,
    data_consegna=None,
    scorta_pct=DEFAULT_SCORTA_PCT,
    aams_non_ordinare=None,
):
    if int(giorni_copertura) not in GIORNI_VALIDI:
        raise ValueError('I giorni di copertura devono essere 5, 7, 10 o 14.')
    scorta_pct = normalizza_scorta_pct(scorta_pct)
    ultimo = (dati_agente or {}).get('ultimo_giorno_chiuso')
    if not ultimo:
        return [], []
    oggi = _day(oggi)
    consegna = _day(data_consegna or prossimo_giorno_consegna(oggi))
    distanza = giorni_alla_consegna(oggi, ultimo, consegna)
    inizio = inizio_vendite(oggi, ultimo)
    start_finestra = _day(ultimo) - timedelta(days=27)
    aperture = [
        day for day in ((dati_agente or {}).get('giorni_apertura') or [])
        if start_finestra <= _day(day) <= _day(ultimo)
    ]
    blocco = {_aams_chiave(code) for code in (aams_non_ordinare or []) if code}
    righe = []
    scartati = []
    for articolo in (dati_agente or {}).get('articoli') or []:
        aams = _text_code(articolo.get('aams'))
        if is_dispositivo(articolo):
            unita_size, kg_per_unita = unita_ordine_dispositivo(articolo.get('pacstecca'))
        else:
            unita_size, kg_or_reason = unita_ordine(
                articolo.get('prezzo'), articolo.get('prezzo_kg'), articolo.get('minimo_grammi'),
            )
            if unita_size is None:
                scartati.append({'aams': aams, 'motivo': kg_or_reason})
                continue
            kg_per_unita = kg_or_reason
        vendite = _vendite_ultime_4_settimane(articolo.get('vendite_giornaliere') or {}, ultimo)
        media, _esclusi = media_riferimento(
            vendite,
            articolo.get('giacenze_fine_giorno') or {},
            aperture,
            ultimo,
            unita_size,
        )
        proposta = proposta_unita(
            media, articolo.get('giacenza'), unita_size, giorni_copertura, distanza, scorta_pct,
        )
        pezzi = proposta['unita']
        settimane = settimane_vendite(vendite, ultimo)
        famiglia = famiglia_da_categoria(articolo.get('categoria'))
        # Dispositivi: solo venduto reale nelle 4 settimane, niente proposte da 1 pezzo isolato.
        if famiglia == 'Dispositivi' and sum(settimane) < MIN_VENDUTO_DISPOSITIVI_4SETT:
            pezzi = 0
        non_ordinare = _aams_chiave(aams) in blocco
        if non_ordinare:
            pezzi = 0
        prezzo = _money(articolo.get('prezzo'))
        pacchetti = pezzi * unita_size
        giorni_fine = proposta['giorni_fine']
        data_fine = None if giorni_fine is None else inizio + timedelta(days=giorni_fine)
        urgenza = urgenza_data_fine(giorni_fine, distanza, giorni_copertura)
        proiezione = proiezione_dopo_ordine(
            media,
            articolo.get('giacenza'),
            unita_size,
            pezzi,
            distanza,
            giorni_copertura,
            consegna,
        )
        righe.append({
            'aams': aams,
            'descrizione': ' '.join(str(articolo.get('descrizione') or '').split()),
            'famiglia': famiglia,
            'tipo': 'dispositivo' if is_dispositivo(articolo) else 'tabacco',
            'prezzo': prezzo,
            'pacchetti_per_unita': unita_size,
            'kg_per_unita': kg_per_unita,
            'giacenza': _decimal(articolo.get('giacenza')),
            'media': media,
            'settimane': settimane,
            'giorni_fine': giorni_fine,
            'data_fine': _iso(data_fine) if data_fine else None,
            'urgenza': urgenza,
            'unita_proposte': pezzi,
            'unita': pezzi,
            'pacchetti': pacchetti,
            'kg': _kg(pezzi * kg_per_unita),
            'importo': _money(pacchetti * prezzo),
            'non_ordinare': non_ordinare,
            'alla_consegna': proposta['alla_consegna'],
            'giorni_alla_consegna': distanza,
            'giacenza_dopo_consegna': proiezione['giacenza_dopo_consegna'],
            'residuo_copertura': proiezione['residuo_copertura'],
            'giorni_con_ordine': proiezione['giorni_con_ordine'],
            'data_copre_fino': _iso(proiezione['data_copre_fino']) if proiezione['data_copre_fino'] else None,
            'urgenza_copertura': proiezione['urgenza_copertura'],
        })
    return righe, scartati


def aams_non_ordinare_da_testo(raw):
    """Lista AAMS con «non ordinare» da AppSetting JSON."""
    if raw is None or str(raw).strip() == '':
        return []
    import json
    try:
        parsed = json.loads(raw) if isinstance(raw, str) else raw
    except json.JSONDecodeError:
        return []
    if not isinstance(parsed, list):
        return []
    return [_text_code(item) for item in parsed if _text_code(item)]


def _aams_chiave(value) -> str:
    """Normalizza AAMS per confronto (togli zeri a sinistra sui soli numerici)."""
    text = _text_code(value)
    if text.isdigit():
        return text.lstrip('0') or '0'
    return text.lower()


def anagrafica_completa_in_payload(dati_agente) -> bool:
    """True se la lettura agente include il catalogo `anagrafica` (non solo i venduti)."""
    raw = (dati_agente or {}).get('anagrafica')
    return isinstance(raw, list) and len(raw) > 0


def anagrafica_da_payload(dati_agente):
    """Catalogo completo dalla lettura: chiave `anagrafica`, altrimenti fallback su `articoli`."""
    dati = dati_agente or {}
    raw = dati.get('anagrafica')
    if not isinstance(raw, list) or not raw:
        raw = dati.get('articoli') or []
    catalogo = []
    visti = set()
    for item in raw:
        if not isinstance(item, dict):
            continue
        aams = _text_code(item.get('aams'))
        if not aams or aams in visti:
            continue
        visti.add(aams)
        catalogo.append({
            'aams': aams,
            'descrizione': ' '.join(str(item.get('descrizione') or '').split()),
            'categoria': ' '.join(str(item.get('categoria') or '').split()),
            'tipo': item.get('tipo') or ('dispositivo' if is_dispositivo(item) else 'tabacco'),
            'prezzo': _money(item.get('prezzo')),
            'prezzo_kg': _decimal(item.get('prezzo_kg')),
            'minimo_grammi': _decimal(item.get('minimo_grammi')),
            'pacstecca': int(_decimal(item.get('pacstecca') or 0)),
            'giacenza': _decimal(item.get('giacenza')),
            'famiglia': famiglia_da_categoria(item.get('categoria')),
        })
    catalogo.sort(key=lambda row: (row['descrizione'].lower(), row['aams']))
    return catalogo


def _token_in_descrizione(token, descrizione):
    """True se il token compare nella descrizione (parola intera, prefisso o sottostringa)."""
    if not token:
        return True
    desc = descrizione.lower()
    if token in desc:
        return True
    return any(parola.startswith(token) for parola in desc.split())


def _match_descrizione(query, descrizione):
    """Tutte le parole della query devono trovare un pezzo nella descrizione (blu → blue)."""
    testo = ' '.join(str(query or '').strip().lower().split())
    if not testo:
        return True
    desc = ' '.join(str(descrizione or '').lower().split())
    if testo in desc:
        return True
    return all(_token_in_descrizione(token, desc) for token in testo.split())


def cerca_anagrafica(dati_agente, query, *, limit=20, escludi=None):
    """Cerca per codice AAMS o descrizione; `escludi` = set di aams già in ordine."""
    testo = ' '.join(str(query or '').strip().lower().split())
    testo_aams = _aams_chiave(testo) if testo else ''
    blocco = {_aams_chiave(code) for code in (escludi or []) if code}
    risultati = []
    for item in anagrafica_da_payload(dati_agente):
        if _aams_chiave(item['aams']) in blocco:
            continue
        if testo:
            aams_l = item['aams'].lower()
            desc_l = item['descrizione'].lower()
            aams_norm = _aams_chiave(item['aams'])
            match_codice = (
                testo in aams_l
                or (testo_aams and testo_aams == aams_norm)
                or (testo.isdigit() and testo_aams and testo_aams in aams_norm)
            )
            if not match_codice and not _match_descrizione(testo, desc_l):
                continue
        risultati.append({
            'aams': item['aams'],
            'descrizione': item['descrizione'],
            'famiglia': item['famiglia'],
            'tipo': item['tipo'],
            'prezzo': float(item['prezzo']),
            'pacstecca': item['pacstecca'],
        })
        if len(risultati) >= int(limit):
            break
    return risultati


def scheda_anagrafica(dati_agente, aams):
    codice = _text_code(aams)
    chiave = _aams_chiave(codice)
    for item in anagrafica_da_payload(dati_agente):
        if item['aams'] == codice or _aams_chiave(item['aams']) == chiave:
            return item
    return None


def riga_manuale_da_anagrafica(scheda, unita):
    """Riga fuori statistica: stessa forma delle altre, media/giacenza/proposta a zero."""
    pezzi = max(0, int(unita or 0))
    if is_dispositivo(scheda):
        unita_size, kg_per_unita = unita_ordine_dispositivo(scheda.get('pacstecca'))
    else:
        unita_size, kg_or_reason = unita_ordine(
            scheda.get('prezzo'), scheda.get('prezzo_kg'), scheda.get('minimo_grammi'),
        )
        if unita_size is None:
            return None, kg_or_reason
        kg_per_unita = kg_or_reason
    prezzo = _money(scheda.get('prezzo'))
    pacchetti = pezzi * unita_size
    return {
        'aams': _text_code(scheda.get('aams')),
        'descrizione': ' '.join(str(scheda.get('descrizione') or '').split()),
        'famiglia': famiglia_da_categoria(scheda.get('categoria')),
        'tipo': 'dispositivo' if is_dispositivo(scheda) else 'tabacco',
        'prezzo': prezzo,
        'pacchetti_per_unita': unita_size,
        'kg_per_unita': kg_per_unita,
        'giacenza': ZERO,
        'media': ZERO,
        'settimane': [0, 0, 0, 0],
        'data_fine': None,
        'unita_proposte': 0,
        'unita': pezzi,
        'importo': _money(pacchetti * prezzo),
        'corretto_a_mano': True,
    }, None


def numero_json(value, places=2):
    quantized = _decimal(value).quantize(Decimal('1').scaleb(-places), rounding=ROUND_HALF_UP)
    return float(quantized)


def _valore_riga(riga, key, default=0):
    if isinstance(riga, dict):
        return riga.get(key, default)
    return getattr(riga, key, default)


def totali_ordine(righe):
    attivi = [riga for riga in righe if int(_valore_riga(riga, 'unita') or 0) > 0]
    articoli = len(attivi)
    stecche = 0
    kg = ZERO
    importo = ZERO
    for riga in attivi:
        pezzi = int(_valore_riga(riga, 'unita') or 0)
        stecche += pezzi
        kg_riga = _valore_riga(riga, 'kg', None)
        if kg_riga is None:
            kg_riga = pezzi * _decimal(_valore_riga(riga, 'kg_per_unita'))
        kg += _decimal(kg_riga)
        importo += _decimal(_valore_riga(riga, 'importo') or 0)
    return {
        'articoli': articoli,
        'stecche': stecche,
        'kg': _kg(kg),
        'importo': _money(importo),
    }


def codice_aams_logista(aams) -> str:
    """Codice come nel file Ordine Logista (AAMS numerici corti con zeri a sinistra)."""
    text = _text_code(aams)
    if text.isdigit() and len(text) < 4:
        return text.zfill(4)
    return text


def quantita_logista(unita, kg_per_unita, famiglia='', tipo='') -> str:
    """Quantità Logista: kg con virgola per tabacchi, confezioni intere per dispositivi/solidi."""
    pezzi = int(unita or 0)
    kg_u = _decimal(kg_per_unita)
    is_dsp = (
        famiglia in ('Dispositivi', 'Solidi')
        or tipo == 'dispositivo'
        or kg_u <= 0
    )
    if is_dsp:
        return str(pezzi)
    kg = _kg(pezzi * kg_u)
    testo = f'{kg:.3f}'.rstrip('0').rstrip('.')
    return testo.replace('.', ',')


def righe_export_logista(righe):
    """Lista (Codice AAMS, Quantita) solo per righe con quantità > 0."""
    out = []
    for riga in righe:
        unita = int(_valore_riga(riga, 'unita') or 0)
        if unita <= 0:
            continue
        out.append((
            codice_aams_logista(_valore_riga(riga, 'aams')),
            quantita_logista(
                unita,
                _valore_riga(riga, 'kg_per_unita'),
                _valore_riga(riga, 'famiglia', ''),
                _valore_riga(riga, 'tipo', ''),
            ),
        ))
    return out


class LogistaXlsError(RuntimeError):
    """Generazione Ordine_Logista.xls fallita (LibreOffice assente o conversione ko)."""


def find_soffice() -> str | None:
    """Percorso di soffice/LibreOffice, se disponibile."""
    import shutil

    for name in ('soffice', 'libreoffice'):
        found = shutil.which(name)
        if found:
            return found
    for candidate in (
        '/usr/bin/soffice',
        '/usr/lib/libreoffice/program/soffice',
        '/Applications/LibreOffice.app/Contents/MacOS/soffice',
    ):
        if Path(candidate).is_file():
            return candidate
    return None


def logista_xls_bytes(righe) -> bytes:
    """Ordine_Logista.xls Excel 97-2003 via openpyxl + LibreOffice (compatibile TabaUno)."""
    rows = righe_export_logista(righe)
    return _logista_xls_via_libreoffice(rows)


def _write_text_cell(sheet, row: int, column: int, value: str) -> None:
    cell = sheet.cell(row=row, column=column, value=str(value))
    cell.data_type = 's'
    cell.number_format = '@'


def _logista_xlsx_path(rows, work_dir: Path) -> Path:
    from openpyxl import Workbook

    xlsx_path = work_dir / 'ordine.xlsx'
    book = Workbook()
    sheet = book.active
    sheet.title = 'Foglio1'
    _write_text_cell(sheet, 1, 1, 'Codice AAMS')
    _write_text_cell(sheet, 1, 2, 'Quantita')
    for index, (codice, quantita) in enumerate(rows, start=2):
        _write_text_cell(sheet, index, 1, codice)
        _write_text_cell(sheet, index, 2, quantita)
    book.save(xlsx_path)
    return xlsx_path


def _logista_xls_via_libreoffice(rows) -> bytes:
    """xlsx temporaneo → conversione headless «MS Excel 97» → byte .xls."""
    import shutil
    import subprocess
    import tempfile
    import uuid

    soffice = find_soffice()
    if not soffice:
        raise LogistaXlsError(
            'LibreOffice (soffice) non installato: impossibile generare Ordine_Logista.xls.'
        )

    work_dir = Path(tempfile.mkdtemp(prefix='ordine_logista_'))
    user_install = Path(tempfile.gettempdir()) / f'lo-{uuid.uuid4().hex}'
    try:
        xlsx_path = _logista_xlsx_path(rows, work_dir)
        user_install.mkdir(parents=True, exist_ok=True)
        cmd = [
            soffice,
            '--headless',
            '--norestore',
            f'-env:UserInstallation={user_install.resolve().as_uri()}',
            '--convert-to', 'xls:MS Excel 97',
            '--outdir', str(work_dir),
            str(xlsx_path),
        ]
        try:
            completed = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise LogistaXlsError(
                'Conversione LibreOffice di Ordine_Logista.xls scaduta (60s).'
            ) from exc

        xls_path = work_dir / 'ordine.xls'
        if completed.returncode != 0 or not xls_path.is_file():
            detail = (completed.stderr or completed.stdout or '').strip()
            raise LogistaXlsError(
                'Conversione LibreOffice di Ordine_Logista.xls fallita'
                + (f': {detail}' if detail else '.')
            )
        content = xls_path.read_bytes()
        if not content.startswith(b'\xd0\xcf\x11\xe0'):
            raise LogistaXlsError('File convertito non è un .xls OLE valido.')
        return content
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)
        shutil.rmtree(user_install, ignore_errors=True)


def workbook_stream_ends_at_eof(xls_bytes: bytes) -> bool:
    """True se lo stream Workbook termina esattamente sull'ultimo record EOF (niente zeri in coda)."""
    import struct

    import olefile

    ole = olefile.OleFileIO(io.BytesIO(xls_bytes))
    try:
        if not ole.exists('Workbook'):
            return False
        data = ole.openstream('Workbook').read()
    finally:
        ole.close()

    pos = 0
    last_eof_end = None
    while pos + 4 <= len(data):
        code, length = struct.unpack_from('<HH', data, pos)
        pos += 4 + length
        if code == 0x000A:  # EOF
            last_eof_end = pos
        if length > 0x8220:  # record BIFF sospetto: interrompi
            break
    if last_eof_end is None:
        return False
    return last_eof_end == len(data)