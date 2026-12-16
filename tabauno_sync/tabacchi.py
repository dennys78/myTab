"""Lettura tabacchi e dispositivi/solidi da TabaUno, solo quando il portale la chiede.

Non calcola le stecche/confezioni: restituisce anagrafica, vendite e giacenze.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from .extract import TabaUnoError, _cleanup, _table, open_readonly

WINDOW_DAYS = 28
SETTORE_TABACCHI = '01'
SETTORE_DISPOSITIVI = '20'
# In anagrafica solidi la descrizione è spesso «11 - LEVIA…» mentre OrdineTab usa K0011.
_DESC_CODICE_CORTO = re.compile(r'^(\d+)\s*[-–.]')


def _text(value) -> str:
    if value is None:
        return ''
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    text = str(value).strip()
    if text.endswith('.0') and text[:-2].isdigit():
        return text[:-2]
    return text


def _descrizione(value) -> str:
    return ' '.join(_text(value).split())


def _num(value) -> Decimal:
    if value is None or value == '':
        return Decimal('0')
    return Decimal(str(value))


def _day(value):
    text = _text(value)
    if len(text) < 10:
        return None
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


def _iso(day: date) -> str:
    return day.isoformat()


def _require(connection, table, columns):
    real = _table(connection, table)
    if not real:
        raise TabaUnoError(f'Tabella {table} assente.')
    found = {row[1] for row in connection.execute(f'PRAGMA table_info("{real}")')}
    missing = [name for name in columns if name not in found]
    if missing:
        raise TabaUnoError(f'{table}: mancano le colonne {", ".join(missing)}.')
    return real, found


def extract_tabacchi_data(tabauno_db, storico_db, magx_db, oggi, ordine_tab_db=None) -> dict:
    """Legge anagrafica, vendite e giacenze. oggi è la data della richiesta, non il periodo.

    L'elenco «fuori statistica» usa il catalogo disponibili di OrdineTab.db (Tabacchi +
    Dispositivi Logista), unito all'anagrafica negozio in TabaUno.db.
    """
    _day(oggi)
    main = open_readonly(tabauno_db)
    storico = None
    magx = None
    ordine_tab = None
    try:
        if not storico_db:
            raise TabaUnoError('Database storico non indicato.')
        if not magx_db:
            raise TabaUnoError('Database magazzino non indicato.')
        storico = open_readonly(storico_db)
        magx = open_readonly(magx_db)
        if ordine_tab_db and Path(ordine_tab_db).is_file():
            ordine_tab = open_readonly(ordine_tab_db)
        return _read(main, storico, magx, ordine_tab=ordine_tab)
    finally:
        _cleanup(main)
        if storico is not None:
            _cleanup(storico)
        if magx is not None:
            _cleanup(magx)
        if ordine_tab is not None:
            _cleanup(ordine_tab)


def _read_anagrafica_tabacchi(main) -> dict:
    anagrafica_table, _cols = _require(
        main,
        'tabacchi',
        ('CodiceAams', 'Descrizione', 'Categoria', 'Prezzo', 'PrezzoKG', 'MinimoOrdine', 'Giacenza', 'ID'),
    )
    anagrafica = {}
    for codice, descrizione, categoria, prezzo, prezzo_kg, minimo, giacenza, row_id in main.execute(
        f'''SELECT CodiceAams, Descrizione, Categoria, Prezzo, PrezzoKG, MinimoOrdine, Giacenza, ID
            FROM "{anagrafica_table}"'''
    ):
        aams = _text(codice)
        if not aams:
            continue
        rank = int(row_id or 0)
        current = anagrafica.get(aams)
        if current is not None and rank < current['_id']:
            continue
        anagrafica[aams] = {
            'aams': aams,
            'descrizione': _descrizione(descrizione),
            'categoria': _text(categoria),
            'prezzo': _num(prezzo),
            'prezzo_kg': _num(prezzo_kg),
            'minimo_grammi': _num(minimo),
            'pacstecca': 0,
            'giacenza': _num(giacenza),
            'tipo': 'tabacco',
            '_id': rank,
        }
    return anagrafica


def _read_anagrafica_dispositivi(main) -> dict:
    try:
        table, cols = _require(
            main,
            'Dispositivi',
            ('IdArticolo', 'Descrizione', 'Categoria', 'Prezzo1', 'MinimoOrdine', 'Pacstecca', 'Giacenza', 'ID'),
        )
    except TabaUnoError:
        return {}
    has_gia = 'Giacenza' in cols
    has_barcode = 'Barcode' in cols
    anagrafica = {}
    select_cols = [
        'ID', 'IdArticolo', 'Descrizione', 'Categoria', 'Prezzo1', 'MinimoOrdine', 'Pacstecca',
        'Giacenza' if has_gia else '0',
    ]
    if has_barcode:
        select_cols.append('Barcode')
    select = ', '.join(select_cols)
    for row in main.execute(f'SELECT {select} FROM "{table}"'):
        if has_barcode:
            row_id, codice, descrizione, categoria, prezzo, minimo, pacstecca, giacenza, barcode = row
        else:
            row_id, codice, descrizione, categoria, prezzo, minimo, pacstecca, giacenza = row
            barcode = ''
        aams = _text(codice)
        if not aams:
            continue
        # Uniforma K11 / K011 → K0011 così coincide con OrdineTab / Logista.
        aams = _codice_logista_k(aams) or aams
        rank = int(row_id or 0)
        current = anagrafica.get(aams)
        if current is not None and rank < current['_id']:
            continue
        anagrafica[aams] = {
            'aams': aams,
            'descrizione': _descrizione(descrizione),
            'categoria': _text(categoria),
            'prezzo': _num(prezzo),
            'prezzo_kg': Decimal('0'),
            'minimo_grammi': _num(minimo),
            'pacstecca': int(_num(pacstecca)),
            'giacenza': _num(giacenza),
            'tipo': 'dispositivo',
            '_id': rank,
            '_barcode': _text(barcode),
        }
    return anagrafica


def _codice_logista_k(code: str) -> str | None:
    """Normalizza K0011 / k11 / 0011 → forma K+4 cifre se è un codice K numerico."""
    text = _text(code)
    if not text:
        return None
    upper = text.upper()
    if upper.startswith('K') and upper[1:].isdigit():
        return 'K' + upper[1:].zfill(4)
    return None


def _forme_corte_dispositivo(code: str) -> list[str]:
    """K0011 → 0011, 11; '11' → 11."""
    text = _text(code)
    if not text:
        return []
    forms = []
    logista = _codice_logista_k(text)
    if logista:
        digits = logista[1:]
        forms.append(digits)
        forms.append(digits.lstrip('0') or '0')
    elif text.isdigit():
        forms.append(text)
        forms.append(text.lstrip('0') or '0')
    return forms


def _is_solido(info: dict) -> bool:
    cat = _text(info.get('categoria')).upper()
    return 'SOLIDI' in cat


def _indice_logista_corto(dispositivi: dict, *, solo_solidi=False) -> dict:
    """Mappa codice corto (11) → codice Logista (K0011) da anagrafica K* e descrizione."""
    index = {}
    for aams, info in (dispositivi or {}).items():
        if solo_solidi and not _is_solido(info) and not _codice_logista_k(aams):
            continue
        code = _text(aams)
        if not code:
            continue
        target = _codice_logista_k(code)
        if target is None:
            continue
        for short in _forme_corte_dispositivo(code):
            index.setdefault(short, target)
        desc = _text(info.get('descrizione'))
        match = _DESC_CODICE_CORTO.match(desc)
        if match:
            index.setdefault(match.group(1), target)
    return index


def _logista_index_negozio(dispositivi: dict, disponibili: dict) -> dict:
    """Corto→K solo per solidi presenti in negozio (non tutto il catalogo OrdineTab).

    OrdineTab arricchisce solo quando il negozio ha già IdArticolo numerico o
    descrizione «11 - …» da collegare a un K* del catalogo.
    """
    index = _indice_logista_corto(dispositivi, solo_solidi=True)
    # Completa con K* OrdineTab se il negozio ha il progressivo corto senza la K.
    catalog_k = _indice_logista_corto(
        {
            aams: info for aams, info in (disponibili or {}).items()
            if info.get('tipo') == 'dispositivo' or _codice_logista_k(aams)
        },
        solo_solidi=True,
    )
    for aams, info in (dispositivi or {}).items():
        code = _text(aams)
        shorts = []
        if code.isdigit():
            shorts.append(code)
            shorts.append(code.lstrip('0') or '0')
        desc = _text(info.get('descrizione'))
        match = _DESC_CODICE_CORTO.match(desc)
        if match:
            shorts.append(match.group(1))
        for short in shorts:
            if short in index:
                continue
            target = catalog_k.get(short)
            if target:
                index[short] = target
    return index


def _rekey_dispositivi_logista(dispositivi: dict, logista_index: dict) -> dict:
    """Unisci IdArticolo corto negozio (11) al codice Logista (K0011)."""
    out = {}
    for aams, info in (dispositivi or {}).items():
        code = _text(aams)
        if not code:
            continue
        canon = _codice_logista_k(code)
        if canon is None and code.isdigit():
            short = code.lstrip('0') or '0'
            canon = logista_index.get(code) or logista_index.get(short)
        if canon is None:
            desc = _text(info.get('descrizione'))
            match = _DESC_CODICE_CORTO.match(desc)
            if match:
                canon = logista_index.get(match.group(1))
        if canon is None:
            canon = code
        row = dict(info)
        row['aams'] = canon
        existing = out.get(canon)
        if existing is None:
            out[canon] = row
            continue
        if _num(row.get('giacenza')) > _num(existing.get('giacenza')):
            existing['giacenza'] = row['giacenza']
        if int(row.get('pacstecca') or 0) > 0 and int(existing.get('pacstecca') or 0) <= 0:
            existing['pacstecca'] = row['pacstecca']
        if row.get('_id') is not None and (
            existing.get('_id') is None or int(row['_id']) >= int(existing.get('_id') or 0)
        ):
            existing['_id'] = row['_id']
        if row.get('_barcode') and not existing.get('_barcode'):
            existing['_barcode'] = row['_barcode']
        if row.get('descrizione') and (
            not existing.get('descrizione')
            or len(row['descrizione']) > len(existing.get('descrizione') or '')
        ):
            existing['descrizione'] = row['descrizione']
    return out


def _dispositivo_aliases(dispositivi: dict, logista_index: dict | None = None) -> tuple[dict, set]:
    """Mappa ID / barcode / corto solidi → codice Logista.

    Ritorna (aliases, strong_keys). ``strong_keys`` sono chiavi cassa affidabili
    (codice esatto, ID riga, barcode): solo queste abilitano settori ≠ 01/20.
    I progressivi corti K* (11→K0011) entrano negli aliases ma non in strong_keys,
    e vincono sull'ID riga se entrambi pretendono lo stesso numero (evita che
    Dispositivi.ID=11 rubi le vendite di LEVIA K0011).
    """
    aliases = {}
    strong_keys = set()
    logista_index = logista_index or {}
    short_prefer = dict(logista_index)

    for aams, info in (dispositivi or {}).items():
        code = _text(aams)
        if not code:
            continue
        aliases[code] = code
        aliases[code.upper()] = code
        strong_keys.add(code)
        strong_keys.add(code.upper())
        logista = _codice_logista_k(code)
        if logista:
            aliases[logista] = code
            aliases[logista.upper()] = code
            strong_keys.add(logista)
            for short in _forme_corte_dispositivo(code):
                short_prefer.setdefault(short, code)
        desc = _text(info.get('descrizione'))
        match = _DESC_CODICE_CORTO.match(desc)
        if match and (logista or _is_solido(info)):
            short_prefer.setdefault(match.group(1), code)
        barcode = _text(info.get('_barcode'))
        if barcode:
            aliases[barcode] = code
            aliases[barcode.upper()] = code
            strong_keys.add(barcode)
            strong_keys.add(barcode.upper())

    # Corti solidi (11→K0011): prima degli ID riga; strong se il solido è in negozio.
    for short, code in short_prefer.items():
        short = _text(short)
        if not short:
            continue
        existing = aliases.get(short)
        if existing is None or existing == code:
            aliases[short] = code
            # Abilita settori ≠ 20 solo per corti di solidi negozio (non catalogo fantasma).
            if code in (dispositivi or {}):
                strong_keys.add(short)

    # ID riga: solo solidi (LEVIA/K*). I dispositivi «classici» restano sul codice
    # Logista / barcode in cassa — come il criterio originale, senza gonfiare l'ordine.
    for aams, info in (dispositivi or {}).items():
        code = _text(aams)
        row_id = info.get('_id')
        if not code or row_id is None:
            continue
        if not (_is_solido(info) or _codice_logista_k(code)):
            continue
        key = str(int(row_id))
        if key in short_prefer and short_prefer[key] != code:
            continue
        if key not in aliases:
            aliases[key] = code
            strong_keys.add(key)

    return aliases, strong_keys


def _canon_article(raw, aliases: dict) -> str:
    text = _text(raw)
    if not text:
        return ''
    return aliases.get(text) or aliases.get(text.upper()) or text


def _merge_day_maps(target: dict, source: dict) -> None:
    for day, value in (source or {}).items():
        if isinstance(value, (int, float, Decimal)):
            target[day] = float(target.get(day, 0) or 0) + float(value)
        else:
            target[day] = value


def _remap_keyed_maps(data: dict, aliases: dict) -> dict:
    """Unisci chiavi alias (ID numerico, barcode) sotto il codice Logista."""
    out = {}
    for key, value in (data or {}).items():
        canon = _canon_article(key, aliases)
        if not canon:
            continue
        bucket = out.setdefault(canon, {})
        if isinstance(value, dict):
            _merge_day_maps(bucket, value)
        else:
            out[canon] = value
    return out


def _read_vendite(
    storico, settori, start, ultimo, *, device_aliases=None, strong_keys=None,
) -> dict:
    """Vendite tabacchi (01) + dispositivi/solidi (20).

    Altri settori solo se la chiave cassa è «forte» (codice esatto / ID riga /
    barcode), non per i soli progressivi corti del catalogo K*.
    """
    sales_table, sales_cols = _require(
        storico, 'StoricoCassa', ('Data', 'IdArticolo', 'Qta', 'CodiceSettore'),
    )
    has_barcode = 'Barcode' in sales_cols
    settori = {_text(s) for s in settori}
    aliases = device_aliases or {}
    strong = {_text(k) for k in (strong_keys or set()) if _text(k)}
    vendite = {}
    if has_barcode:
        sql = f'''SELECT Data, IdArticolo, Barcode, CodiceSettore, SUM(Qta)
            FROM "{sales_table}"
            WHERE Data >= ? AND Data <= ?
            GROUP BY Data, IdArticolo, Barcode, CodiceSettore'''
    else:
        sql = f'''SELECT Data, IdArticolo, CodiceSettore, SUM(Qta)
            FROM "{sales_table}"
            WHERE Data >= ? AND Data <= ?
            GROUP BY Data, IdArticolo, CodiceSettore'''
    for row in storico.execute(sql, (_iso(start), _iso(ultimo))):
        if has_barcode:
            data, id_articolo, barcode, settore, qta = row
        else:
            data, id_articolo, settore, qta = row
            barcode = ''
        day = _day(data)
        article = _text(id_articolo) or _text(barcode)
        qty = _num(qta)
        if not day or not article or qty <= 0:
            continue
        settore = _text(settore)
        barcode_txt = _text(barcode)
        if settore not in settori:
            # Es. solidi LEVIA su settore 21: solo con match ID/barcode/codice noto.
            if article not in strong and barcode_txt not in strong:
                continue
        vendite.setdefault(article, {})[_iso(day)] = float(
            _num(vendite.get(article, {}).get(_iso(day), 0)) + qty
        )
    return vendite


def _read_giacenze(magx, table_name, stock_start, ultimo) -> dict:
    try:
        stock_table, _stock_cols = _require(
            magx, table_name, ('Data', 'IdArticolo', 'Giacenza', 'IdRow'),
        )
    except TabaUnoError:
        return {}
    chosen = {}
    for id_row, data, id_articolo, giacenza in magx.execute(
        f'''SELECT IdRow, Data, IdArticolo, Giacenza FROM "{stock_table}"
            WHERE Data >= ? AND Data <= ?''',
        (_iso(stock_start), _iso(ultimo)),
    ):
        day = _day(data)
        article = _text(id_articolo)
        if not day or not article:
            continue
        key = (article, _iso(day))
        rank = int(id_row or 0)
        current = chosen.get(key)
        if current is None or rank >= current[0]:
            chosen[key] = (rank, _num(giacenza))
    giacenze = {}
    for (article, day), (_rank, stock) in chosen.items():
        giacenze.setdefault(article, {})[day] = float(stock)
    return giacenze


def _ultima_giacenza(giorni: dict):
    if not giorni:
        return None
    last_day = max(giorni)
    return giorni[last_day]


def _read_anagrafica_disponibili(ordine_tab) -> dict:
    """Catalogo ordinabile Logista da OrdineTab.db (comparto Disponibili)."""
    if ordine_tab is None:
        return {}
    disponibili = _read_anagrafica_tabacchi(ordine_tab)
    for aams, info in _read_anagrafica_dispositivi(ordine_tab).items():
        disponibili.setdefault(aams, info)
    return disponibili


def _merge_disponibili(anagrafica: dict, disponibili: dict) -> None:
    """Unisce il catalogo Logista preservando giacenza/tipo/pacstecca del negozio."""
    for aams, info in (disponibili or {}).items():
        existing = anagrafica.get(aams)
        if existing is None:
            anagrafica[aams] = info
            continue
        merged = dict(info)
        # Stock e confezione: il negozio vince sempre se ha valori utili.
        if _num(existing.get('giacenza')) > 0:
            merged['giacenza'] = existing['giacenza']
        if existing.get('tipo') == 'dispositivo':
            merged['tipo'] = 'dispositivo'
            if int(existing.get('pacstecca') or 0) > 0:
                merged['pacstecca'] = existing['pacstecca']
        if existing.get('_id') is not None:
            merged['_id'] = existing['_id']
        if existing.get('_barcode') and not merged.get('_barcode'):
            merged['_barcode'] = existing['_barcode']
        anagrafica[aams] = merged


def _read(main, storico, magx, *, ordine_tab=None) -> dict:
    # Anagrafica negozio (venduti / giacenze locali).
    anagrafica = _read_anagrafica_tabacchi(main)
    dispositivi_raw = _read_anagrafica_dispositivi(main)

    # Catalogo Disponibili (OrdineTab): prodotti ordinabili Logista, anche non ancora
    # presenti in anagrafica negozio. Sovrascrive prezzo/minimo se già noti.
    disponibili = _read_anagrafica_disponibili(ordine_tab)

    # Solidi: negozio «11» / «11 - LEVIA…» → K0011 (senza indexare tutto OrdineTab).
    logista_index = _logista_index_negozio(dispositivi_raw, disponibili)
    dispositivi = _rekey_dispositivi_logista(dispositivi_raw, logista_index)
    logista_index = _logista_index_negozio(dispositivi, disponibili)
    aliases, strong_keys = _dispositivo_aliases(dispositivi, logista_index)

    for aams, info in dispositivi.items():
        # I codici dispositivo non devono sovrascrivere i tabacchi AAMS.
        anagrafica.setdefault(aams, info)
    _merge_disponibili(anagrafica, disponibili)

    sales_table, _sales_cols = _require(
        storico, 'StoricoCassa', ('Data', 'IdArticolo', 'Qta', 'CodiceSettore'),
    )
    ultimo_raw = storico.execute(f'SELECT MAX(Data) FROM "{sales_table}"').fetchone()[0]
    ultimo = _day(ultimo_raw)
    aperture = []
    vendite = {}
    giacenze = {}
    if ultimo is not None:
        start = ultimo - timedelta(days=WINDOW_DAYS - 1)
        stock_start = ultimo - timedelta(days=WINDOW_DAYS)
        # Solo giorni di apertura nelle ultime 4 settimane (non tutto lo storico).
        for (raw,) in storico.execute(
            f'''SELECT DISTINCT Data FROM "{sales_table}"
                WHERE Data >= ? AND Data <= ?''',
            (_iso(start), _iso(ultimo)),
        ):
            day = _day(raw)
            if day:
                aperture.append(day)
        aperture.sort()
        vendite = _remap_keyed_maps(
            _read_vendite(
                storico,
                (SETTORE_TABACCHI, SETTORE_DISPOSITIVI),
                start,
                ultimo,
                device_aliases=aliases,
                strong_keys=strong_keys,
            ),
            aliases,
        )
        giacenze_taba = _read_giacenze(magx, 'Tabacchi', stock_start, ultimo)
        giacenze_dsp = _remap_keyed_maps(
            _read_giacenze(magx, 'Dispositivi', stock_start, ultimo),
            aliases,
        )
        # Alcune installazioni tengono i solidi in tabella MagX dedicata.
        giacenze_sol = _remap_keyed_maps(
            _read_giacenze(magx, 'Solidi', stock_start, ultimo),
            aliases,
        )
        giacenze = {**giacenze_taba, **giacenze_dsp, **giacenze_sol}

    def _scheda(info):
        return {
            'aams': info['aams'],
            'descrizione': info['descrizione'],
            'categoria': info['categoria'],
            'tipo': info.get('tipo') or 'tabacco',
            'prezzo': float(info['prezzo']),
            'prezzo_kg': float(info['prezzo_kg']),
            'minimo_grammi': float(info['minimo_grammi']),
            'pacstecca': int(info.get('pacstecca') or 0),
            'giacenza': float(info['giacenza']),
        }

    catalogo = [_scheda(info) for info in anagrafica.values()]
    catalogo.sort(key=lambda item: (item['descrizione'], item['aams']))

    # Solo articoli con vendite nella finestra: l'anagrafica completa resta in `anagrafica`.
    articoli = []
    for aams, sales in vendite.items():
        info = anagrafica.get(aams)
        if not info:
            continue
        scheda = _scheda(info)
        stock_hist = giacenze.get(aams, {})
        scheda['vendite_giornaliere'] = sales
        scheda['giacenze_fine_giorno'] = stock_hist
        # Se il catalogo OrdineTab ha azzerato lo stock, recupera l'ultima giacenza MagX.
        if float(scheda['giacenza'] or 0) <= 0:
            ultima = _ultima_giacenza(stock_hist)
            if ultima is not None:
                scheda['giacenza'] = float(ultima)
        articoli.append(scheda)
    articoli.sort(key=lambda item: (item['descrizione'], item['aams']))
    return {
        'articoli': articoli,
        'anagrafica': catalogo,
        'anagrafica_fonte': 'ordine_tab+negozio' if disponibili else 'negozio',
        'giorni_apertura': [_iso(day) for day in aperture],
        'ultimo_giorno_chiuso': _iso(ultimo) if ultimo else None,
        'letto_alle': datetime.now().astimezone().isoformat(timespec='seconds'),
    }
