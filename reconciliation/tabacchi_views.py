"""Preordine tabacchi: il portale chiede la lettura, myTaba calcola, export Logista XLS in pagina."""

from __future__ import annotations

import json
from datetime import timedelta
from decimal import Decimal

from pathlib import Path

from django.conf import settings
from django.http import FileResponse, HttpResponse, JsonResponse
from django.utils import timezone
from django.utils.dateparse import parse_date

from .company_scope import bind_company
from .logista_service import (
    crea_job,
    job_json,
    logista_configurato,
    scadi_job_bloccati,
)
from .models import (
    AppSetting,
    LogistaInvioJob,
    TabacchiPreordine,
    TabacchiPreordineRiga,
    TabaUnoRequest,
)
from .tabacchi_preordine import (
    DEFAULT_GIORNO_CONSEGNA,
    DEFAULT_SCORTA_PCT,
    FAMIGLIE,
    GIORNI_VALIDI,
    LogistaXlsError,
    _decimal,
    _iso,
    _kg,
    _money,
    aams_non_ordinare_da_testo,
    calcola_righe,
    anagrafica_completa_in_payload,
    cerca_anagrafica,
    giorni_alla_consegna,
    inizio_vendite,
    logista_xls_bytes,
    normalizza_scorta_pct,
    numero_json,
    proiezione_dopo_ordine,
    proposta_unita,
    prossimo_giorno_consegna,
    riga_manuale_da_anagrafica,
    scheda_anagrafica,
    totali_ordine,
    urgenza_data_fine,
)

SETTING_NON_ORDINARE = 'tabacchi_aams_non_ordinare'
from .tabauno_portal import agent_is_online, expire_requests
from .views import require_auth

STATI_MODIFICABILI = {
    TabacchiPreordine.BOZZA,
    TabacchiPreordine.ESPORTATO,
    TabacchiPreordine.ANNULLATO,
}


def _ultimo_job_logista(preordine):
    scadi_job_bloccati(preordine.company)
    job = preordine.logista_jobs.order_by('-creato_il', '-id').first()
    return job_json(job) if job else None


def _body(request):
    try:
        data = json.loads(request.body or '{}')
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def _company(request):
    return bind_company(request)


def _giorno_consegna_setting(company):
    setting = AppSetting.objects.filter(company=company, key='tabacchi_giorno_consegna').first()
    if not setting:
        return DEFAULT_GIORNO_CONSEGNA
    try:
        return int(setting.value) % 7
    except (TypeError, ValueError):
        return DEFAULT_GIORNO_CONSEGNA


def _giorni(value, default=7):
    if value is None or value == '':
        giorni = default
    else:
        try:
            giorni = int(value)
        except (TypeError, ValueError):
            return None
    if giorni not in GIORNI_VALIDI:
        return None
    return giorni


def _consegna(value, default):
    if not value:
        return default
    return parse_date(str(value))


def _ultimo(preordine):
    payload = (preordine.request.payload or {}) if preordine.request_id else {}
    return payload.get('ultimo_giorno_chiuso')


def _letto_alle(preordine):
    payload = (preordine.request.payload or {}) if preordine.request_id else {}
    return payload.get('letto_alle') or ''


def _distanza(preordine):
    ultimo = _ultimo(preordine)
    if not ultimo:
        return 0
    return giorni_alla_consegna(timezone.localdate(), ultimo, preordine.data_consegna)


def _aams_non_ordinare(company) -> set:
    setting = AppSetting.objects.filter(company=company, key=SETTING_NON_ORDINARE).first()
    return set(aams_non_ordinare_da_testo(setting.value if setting else None))


def _salva_aams_non_ordinare(company, codici) -> None:
    import json
    puliti = sorted({str(c).strip() for c in codici if str(c).strip()})
    AppSetting.objects.update_or_create(
        company=company,
        key=SETTING_NON_ORDINARE,
        defaults={'value': json.dumps(puliti)},
    )


def _set_non_ordinare(company, aams, attivo: bool) -> None:
    attuale = _aams_non_ordinare(company)
    code = str(aams or '').strip()
    if not code:
        return
    if attivo:
        attuale.add(code)
    else:
        attuale.discard(code)
        # Togli anche eventuali varianti solo-cifre già normalizzate in lista.
        attuale = {c for c in attuale if c != code}
    _salva_aams_non_ordinare(company, attuale)


def _applica_proposta(riga, giorni, distanza, scorta_pct=DEFAULT_SCORTA_PCT, unita_forzate=None, toccata=False):
    proposta = proposta_unita(
        riga.media, riga.giacenza, riga.pacchetti_per_unita, giorni, distanza, scorta_pct,
    )
    proposti = 0 if getattr(riga, 'non_ordinare', False) else proposta['unita']
    riga.unita_proposte = proposti
    if toccata:
        riga.unita = max(0, int(unita_forzate))
    elif not riga.corretto_a_mano:
        riga.unita = proposti
    riga.corretto_a_mano = int(riga.unita) != int(proposti)
    pacchetti = int(riga.unita) * int(riga.pacchetti_per_unita)
    riga.importo = _money(pacchetti * _decimal(riga.prezzo))
    return proposta


def _salva_totali(preordine):
    totali = totali_ordine(list(preordine.righe.all()))
    preordine.totale = totali['importo']
    preordine.kg = totali['kg']
    preordine.save()


def _riga_json(riga, distanza, giorni, inizio, scorta_pct=DEFAULT_SCORTA_PCT, data_consegna=None):
    proposta = proposta_unita(
        riga.media, riga.giacenza, riga.pacchetti_per_unita, giorni, distanza, scorta_pct,
    )
    giorni_fine = proposta['giorni_fine']
    if riga.data_fine:
        data_fine = riga.data_fine.isoformat()
    elif giorni_fine is None:
        data_fine = None
    else:
        data_fine = (inizio + timedelta(days=giorni_fine)).isoformat()
    pacchetti = int(riga.unita) * int(riga.pacchetti_per_unita)
    proiezione = proiezione_dopo_ordine(
        riga.media,
        riga.giacenza,
        riga.pacchetti_per_unita,
        riga.unita,
        distanza,
        giorni,
        data_consegna or riga.preordine.data_consegna,
    )
    return {
        'aams': riga.aams,
        'descrizione': riga.descrizione,
        'famiglia': riga.famiglia,
        'tipo': 'dispositivo' if riga.famiglia in ('Dispositivi', 'Solidi') else 'tabacco',
        'prezzo': numero_json(riga.prezzo),
        'pacchetti_per_unita': int(riga.pacchetti_per_unita),
        'kg_per_unita': numero_json(riga.kg_per_unita, 3),
        'giacenza': numero_json(riga.giacenza),
        'media': float(riga.media),
        'settimane': list(riga.settimane or [0, 0, 0, 0]),
        'giorni_fine': giorni_fine,
        'data_fine': data_fine,
        'urgenza': urgenza_data_fine(giorni_fine, distanza, giorni),
        'unita_proposte': riga.unita_proposte,
        'unita': riga.unita,
        'pacchetti': pacchetti,
        'kg': numero_json(int(riga.unita) * _decimal(riga.kg_per_unita), 3),
        'importo': numero_json(riga.importo),
        'corretto_a_mano': riga.corretto_a_mano,
        'non_ordinare': bool(getattr(riga, 'non_ordinare', False)),
        'giorni_alla_consegna': distanza,
        'giacenza_dopo_consegna': numero_json(proiezione['giacenza_dopo_consegna'], 1),
        'residuo_copertura': numero_json(proiezione['residuo_copertura'], 1),
        'giorni_con_ordine': proiezione['giorni_con_ordine'],
        'data_copre_fino': _iso(proiezione['data_copre_fino']) if proiezione['data_copre_fino'] else None,
        'urgenza_copertura': proiezione['urgenza_copertura'],
    }


def _preordine_json(preordine, company):
    distanza = _distanza(preordine)
    ultimo = _ultimo(preordine)
    inizio = inizio_vendite(timezone.localdate(), ultimo) if ultimo else timezone.localdate()
    scorta_pct = normalizza_scorta_pct(getattr(preordine, 'scorta_pct', DEFAULT_SCORTA_PCT))
    righe = [
        _riga_json(
            riga,
            distanza,
            preordine.giorni_copertura,
            inizio,
            scorta_pct,
            data_consegna=preordine.data_consegna,
        )
        for riga in preordine.righe.all()
    ]
    totali = totali_ordine(righe)
    payload = _payload_preordine(preordine) if preordine.request_id else {}
    return {
        'id': preordine.id,
        'stato': preordine.stato,
        'giorni_copertura': preordine.giorni_copertura,
        'scorta_pct': scorta_pct,
        'data_consegna': preordine.data_consegna.isoformat(),
        'giorni_alla_consegna': distanza,
        'ultimo_giorno_chiuso': ultimo,
        'letto_alle': _letto_alle(preordine),
        'totale': numero_json(preordine.totale),
        'kg': numero_json(preordine.kg, 3),
        'articoli': totali['articoli'],
        'stecche': totali['stecche'],
        'famiglie': list(FAMIGLIE),
        'modificabile': preordine.stato in STATI_MODIFICABILI,
        'agent_online': agent_is_online(company),
        'logista_configurato': logista_configurato(),
        'logista_job': _ultimo_job_logista(preordine),
        'request_id': preordine.request_id,
        'catalogo_completo': anagrafica_completa_in_payload(payload),
        'righe': righe,
        'aggiornato_il': timezone.localtime(preordine.aggiornato_il).isoformat(timespec='seconds'),
    }


def _crea_righe(preordine, dati):
    calcolate, _scartati = calcola_righe(
        dati,
        timezone.localdate(),
        giorni_copertura=preordine.giorni_copertura,
        data_consegna=preordine.data_consegna,
        scorta_pct=getattr(preordine, 'scorta_pct', DEFAULT_SCORTA_PCT),
        aams_non_ordinare=_aams_non_ordinare(preordine.company),
    )
    TabacchiPreordineRiga.objects.bulk_create([
        TabacchiPreordineRiga(
            preordine=preordine,
            aams=riga['aams'],
            descrizione=riga['descrizione'],
            famiglia=riga['famiglia'],
            prezzo=riga['prezzo'],
            pacchetti_per_unita=riga['pacchetti_per_unita'],
            kg_per_unita=riga['kg_per_unita'],
            giacenza=riga['giacenza'],
            media=riga['media'],
            settimane=riga.get('settimane') or [0, 0, 0, 0],
            data_fine=parse_date(riga['data_fine']) if riga.get('data_fine') else None,
            unita_proposte=riga['unita_proposte'],
            unita=riga['unita'],
            non_ordinare=bool(riga.get('non_ordinare')),
            importo=riga['importo'],
        )
        for riga in calcolate
    ])
    _salva_totali(preordine)


def consegna_predefinita(company):
    return prossimo_giorno_consegna(timezone.localdate(), _giorno_consegna_setting(company))


def scorta_ultimo_ordine(company, fallback=DEFAULT_SCORTA_PCT):
    """Percentuale scorta dell'ultimo preordine dell'azienda (slide iniziale)."""
    ultimo = (
        TabacchiPreordine.objects.filter(company=company)
        .order_by('-creato_il', '-id')
        .values_list('scorta_pct', flat=True)
        .first()
    )
    if ultimo is None:
        return normalizza_scorta_pct(fallback, DEFAULT_SCORTA_PCT)
    return normalizza_scorta_pct(ultimo, fallback)


def crea_preordine_da_lettura(company, lettura, user, *, giorni=7, consegna=None, scorta_pct=None):
    if scorta_pct is None:
        scorta_pct = scorta_ultimo_ordine(company)
    preordine = TabacchiPreordine.objects.create(
        company=company,
        creato_da=user,
        request=lettura,
        data_consegna=consegna or consegna_predefinita(company),
        giorni_copertura=giorni,
        scorta_pct=normalizza_scorta_pct(scorta_pct, DEFAULT_SCORTA_PCT),
    )
    _crea_righe(preordine, lettura.payload)
    preordine.refresh_from_db()
    return preordine


def _segna_esportato(preordine):
    if preordine.stato == TabacchiPreordine.BOZZA:
        preordine.stato = TabacchiPreordine.ESPORTATO
        preordine.save(update_fields=['stato', 'aggiornato_il'])


def _logista_attachment(preordine):
    """Ordine_Logista.xls Excel 97 (LibreOffice), colonne Codice AAMS | Quantita."""
    try:
        content = logista_xls_bytes(list(preordine.righe.filter(unita__gt=0).order_by('aams')))
    except LogistaXlsError as exc:
        return JsonResponse({'status': 'error', 'error': str(exc)}, status=500)
    response = HttpResponse(content, content_type='application/vnd.ms-excel')
    response['Content-Disposition'] = 'attachment; filename="Ordine_Logista.xls"'
    _segna_esportato(preordine)
    return response


def _payload_preordine(preordine):
    return (preordine.request.payload or {}) if preordine.request_id else {}


def _crea_riga_manuale(preordine, scheda, unita):
    dati, motivo = riga_manuale_da_anagrafica(scheda, unita)
    if dati is None:
        return None, motivo or 'Articolo non ordinabile.'
    esistente = preordine.righe.filter(aams=dati['aams']).first()
    if esistente:
        # Solo alza/imposta le conf.: non azzerare vendite/giacenza già lette da TabaUno
        # (es. solido in «Altri articoli» con scorta ok, riaggiunto a mano per ordinarlo).
        esistente.unita = dati['unita']
        esistente.corretto_a_mano = True
        pacchetti = int(esistente.unita) * int(esistente.pacchetti_per_unita or 1)
        esistente.importo = _money(pacchetti * _decimal(esistente.prezzo))
        esistente.save()
        _salva_totali(preordine)
        return esistente, None
    # Nuova riga: se la lettura ha già stats per questo AAMS, riusale (non zeri).
    giacenza = dati['giacenza']
    media = dati['media']
    settimane = dati.get('settimane') or [0, 0, 0, 0]
    calc_righe, _ = calcola_righe(
        _payload_preordine(preordine),
        timezone.localdate(),
        giorni_copertura=preordine.giorni_copertura,
        data_consegna=preordine.data_consegna,
        scorta_pct=preordine.scorta_pct,
        aams_non_ordinare=_aams_non_ordinare(preordine.company),
    )
    match = next((r for r in calc_righe if r.get('aams') == dati['aams']), None)
    if match:
        giacenza = match.get('giacenza', giacenza)
        media = match.get('media', media)
        settimane = match.get('settimane') or settimane
    elif _decimal(scheda.get('giacenza') or 0) > 0:
        giacenza = _decimal(scheda.get('giacenza'))
    non_ord = dati['aams'] in _aams_non_ordinare(preordine.company)
    riga = TabacchiPreordineRiga.objects.create(
        preordine=preordine,
        aams=dati['aams'],
        descrizione=dati['descrizione'],
        famiglia=dati['famiglia'],
        prezzo=dati['prezzo'],
        pacchetti_per_unita=dati['pacchetti_per_unita'],
        kg_per_unita=dati['kg_per_unita'],
        giacenza=giacenza,
        media=media,
        settimane=settimane,
        data_fine=None,
        unita_proposte=0,
        unita=dati['unita'],
        corretto_a_mano=True,
        non_ordinare=non_ord,
        importo=dati['importo'],
    )
    _salva_totali(preordine)
    return riga, None


@require_auth
def api_tabacchi_preordine_anagrafica(request, preordine_id):
    """Cerca in anagrafica tabacchi (AAMS o descrizione) per aggiungere fuori statistica."""
    if request.method != 'GET':
        return JsonResponse({'status': 'error', 'error': 'Usa GET'}, status=405)
    company, err = _company(request)
    if err:
        return err
    preordine = TabacchiPreordine.objects.filter(id=preordine_id, company=company).first()
    if not preordine:
        return JsonResponse({'status': 'error', 'error': 'Preordine non trovato.'}, status=404)
    query = request.GET.get('q', '')
    try:
        limit = min(40, max(1, int(request.GET.get('limit') or 20)))
    except (TypeError, ValueError):
        limit = 20
    gia_ordine = set(
        preordine.righe.filter(unita__gt=0).values_list('aams', flat=True)
    )
    payload = _payload_preordine(preordine)
    risultati = cerca_anagrafica(
        payload,
        query,
        limit=limit,
        escludi=gia_ordine,
    )
    return JsonResponse({
        'status': 'success',
        'risultati': risultati,
        'catalogo_completo': anagrafica_completa_in_payload(payload),
    })


@require_auth
def api_tabacchi_preordine_aggiungi_riga(request, preordine_id):
    """Aggiunge (o aggiorna) una riga fuori statistica dall'anagrafica della lettura."""
    if request.method != 'POST':
        return JsonResponse({'status': 'error', 'error': 'Usa POST'}, status=405)
    company, err = _company(request)
    if err:
        return err
    preordine = TabacchiPreordine.objects.filter(id=preordine_id, company=company).first()
    if not preordine:
        return JsonResponse({'status': 'error', 'error': 'Preordine non trovato.'}, status=404)
    if preordine.stato not in STATI_MODIFICABILI:
        return JsonResponse({'status': 'error', 'error': 'Ordine non modificabile.'}, status=409)
    data = _body(request)
    if data is None:
        return JsonResponse({'status': 'error', 'error': 'JSON non valido'}, status=400)
    aams = str(data.get('aams') or '').strip()
    if not aams:
        return JsonResponse({'status': 'error', 'error': 'Indica il codice AAMS.'}, status=400)
    try:
        unita = int(data.get('unita') or 1)
    except (TypeError, ValueError):
        return JsonResponse({'status': 'error', 'error': 'Quantità non valida.'}, status=400)
    if unita < 1:
        return JsonResponse({'status': 'error', 'error': 'La quantità deve essere almeno 1.'}, status=400)
    scheda = scheda_anagrafica(_payload_preordine(preordine), aams)
    if not scheda:
        return JsonResponse(
            {'status': 'error', 'error': 'Articolo non trovato in anagrafica tabacchi.'},
            status=404,
        )
    _riga, motivo = _crea_riga_manuale(preordine, scheda, unita)
    if motivo:
        return JsonResponse({'status': 'error', 'error': f'Articolo non ordinabile ({motivo}).'}, status=409)
    if preordine.stato in (TabacchiPreordine.ANNULLATO, TabacchiPreordine.ESPORTATO):
        preordine.stato = TabacchiPreordine.BOZZA
        preordine.save(update_fields=['stato', 'aggiornato_il'])
    preordine.refresh_from_db()
    return JsonResponse({'status': 'success', 'preordine': _preordine_json(preordine, company)})


@require_auth
def api_tabacchi_preordini(request):
    company, err = _company(request)
    if err:
        return err
    if request.method == 'GET':
        rows = TabacchiPreordine.objects.filter(company=company).order_by('-creato_il', '-id')[:30]
        return JsonResponse({'status': 'success', 'preordini': [
            {
                'id': row.id,
                'stato': row.stato,
                'data_consegna': row.data_consegna.isoformat(),
                'giorni_copertura': row.giorni_copertura,
                'scorta_pct': normalizza_scorta_pct(row.scorta_pct),
                'totale': numero_json(row.totale),
                'kg': numero_json(row.kg, 3),
                'creato_il': timezone.localtime(row.creato_il).isoformat(timespec='seconds'),
            }
            for row in rows
        ], 'agent_online': agent_is_online(company), 'scorta_ultimo': scorta_ultimo_ordine(company)})
    if request.method != 'POST':
        return JsonResponse({'status': 'error', 'error': 'Usa GET o POST'}, status=405)
    row, created = accoda_lettura(company, request.user)
    return JsonResponse({
        'status': 'success',
        'created': created,
        'id': row.id,
        'request_status': row.status,
        'agent_online': agent_is_online(company),
    }, status=201 if created else 200)


def accoda_lettura(company, user):
    """Richiesta preordine_tabacchi all'agente; riusa quella già in coda/in lavorazione."""
    expire_requests()
    # PROCESSING bloccata: l'agente non la riprende più → libera e crea una nuova.
    stuck_after = timezone.now() - timedelta(seconds=90)
    TabaUnoRequest.objects.filter(
        company=company,
        tipo=TabaUnoRequest.TIPO_PREORDINE_TABACCHI,
        status=TabaUnoRequest.PROCESSING,
        picked_at__lt=stuck_after,
    ).update(
        status=TabaUnoRequest.ERROR,
        error='Lettura interrotta, riprova.',
        completed_at=timezone.now(),
    )
    existing = TabaUnoRequest.objects.filter(
        company=company,
        tipo=TabaUnoRequest.TIPO_PREORDINE_TABACCHI,
        status__in=(TabaUnoRequest.PENDING, TabaUnoRequest.PROCESSING),
    ).order_by('created_at', 'id').first()
    if existing:
        return existing, False
    row = TabaUnoRequest.objects.create(
        company=company,
        date=timezone.localdate(),
        tipo=TabaUnoRequest.TIPO_PREORDINE_TABACCHI,
        parametri={},
        requested_by=user,
    )
    return row, True


@require_auth
def api_tabacchi_preordine_da_richiesta(request, request_id):
    if request.method != 'POST':
        return JsonResponse({'status': 'error', 'error': 'Usa POST'}, status=405)
    company, err = _company(request)
    if err:
        return err
    data = _body(request)
    if data is None:
        return JsonResponse({'status': 'error', 'error': 'JSON non valido'}, status=400)
    lettura = TabaUnoRequest.objects.filter(
        id=request_id, company=company, tipo=TabaUnoRequest.TIPO_PREORDINE_TABACCHI,
    ).first()
    if not lettura:
        return JsonResponse({'status': 'error', 'error': 'Richiesta non trovata.'}, status=404)
    if lettura.status != TabaUnoRequest.DONE or not isinstance(lettura.payload, dict):
        return JsonResponse({'status': 'error', 'error': 'La lettura TabaUno non è pronta.'}, status=409)
    giorni = _giorni(data.get('giorni_copertura'), 7)
    if giorni is None:
        return JsonResponse({'status': 'error', 'error': 'Giorni di copertura non validi.'}, status=400)
    consegna = _consegna(data.get('data_consegna'), consegna_predefinita(company))
    if not consegna:
        return JsonResponse({'status': 'error', 'error': 'Data di consegna non valida.'}, status=400)
    esistente = TabacchiPreordine.objects.filter(company=company, request=lettura).order_by('-id').first()
    if esistente:
        return JsonResponse({'status': 'success', 'created': False, 'preordine': _preordine_json(esistente, company)})
    if 'scorta_pct' in data and data.get('scorta_pct') is not None and data.get('scorta_pct') != '':
        scorta = normalizza_scorta_pct(data.get('scorta_pct'), DEFAULT_SCORTA_PCT)
    else:
        scorta = scorta_ultimo_ordine(company)
    preordine = crea_preordine_da_lettura(
        company,
        lettura,
        request.user,
        giorni=giorni,
        consegna=consegna,
        scorta_pct=scorta,
    )
    return JsonResponse({'status': 'success', 'created': True, 'preordine': _preordine_json(preordine, company)}, status=201)


@require_auth
def api_tabacchi_preordine_detail(request, preordine_id):
    company, err = _company(request)
    if err:
        return err
    preordine = TabacchiPreordine.objects.filter(id=preordine_id, company=company).first()
    if not preordine:
        return JsonResponse({'status': 'error', 'error': 'Preordine non trovato.'}, status=404)
    if request.method == 'GET':
        return JsonResponse({'status': 'success', 'preordine': _preordine_json(preordine, company)})
    if request.method == 'DELETE':
        preordine.delete()
        return JsonResponse({'status': 'success'})
    if request.method != 'PATCH':
        return JsonResponse({'status': 'error', 'error': 'Usa GET, PATCH o DELETE'}, status=405)
    if preordine.stato not in STATI_MODIFICABILI:
        return JsonResponse({'status': 'error', 'error': 'Ordine non modificabile.'}, status=409)
    data = _body(request)
    if data is None:
        return JsonResponse({'status': 'error', 'error': 'JSON non valido'}, status=400)
    if 'giorni_copertura' in data:
        giorni = _giorni(data.get('giorni_copertura'))
        if giorni is None:
            return JsonResponse({'status': 'error', 'error': 'Giorni di copertura non validi.'}, status=400)
        preordine.giorni_copertura = giorni
    if 'scorta_pct' in data:
        preordine.scorta_pct = normalizza_scorta_pct(data.get('scorta_pct'))
    if 'data_consegna' in data:
        consegna = parse_date(str(data.get('data_consegna') or ''))
        if not consegna:
            return JsonResponse({'status': 'error', 'error': 'Data di consegna non valida.'}, status=400)
        preordine.data_consegna = consegna
    if preordine.stato in (TabacchiPreordine.ANNULLATO, TabacchiPreordine.ESPORTATO):
        # Modifica dopo export: torna bozza, così va ri-scaricato/depositato.
        preordine.stato = TabacchiPreordine.BOZZA
    preordine.save()
    ultimo = _ultimo(preordine)
    if not ultimo:
        return JsonResponse({'status': 'error', 'error': 'Manca la data di chiusura letta da TabaUno.'}, status=409)
    distanza = giorni_alla_consegna(timezone.localdate(), ultimo, preordine.data_consegna)
    inizio = inizio_vendite(timezone.localdate(), ultimo)
    scorta_pct = normalizza_scorta_pct(preordine.scorta_pct)
    inviate = {}
    non_ordinare_patch = {}
    for item in data.get('righe') or []:
        if not isinstance(item, dict) or item.get('aams') is None:
            continue
        aams = str(item['aams'])
        if 'unita' in item:
            try:
                inviate[aams] = int(item.get('unita') or 0)
            except (TypeError, ValueError):
                return JsonResponse({'status': 'error', 'error': 'Quantità non valide.'}, status=400)
        if 'non_ordinare' in item:
            non_ordinare_patch[aams] = bool(item.get('non_ordinare'))
    for riga in preordine.righe.all():
        if riga.aams in non_ordinare_patch:
            attivo = non_ordinare_patch[riga.aams]
            riga.non_ordinare = attivo
            _set_non_ordinare(company, riga.aams, attivo)
            if attivo and riga.aams not in inviate:
                # Spunta attiva: togli dall'ordine automatico; quantità esplicita resta se inviata.
                inviate[riga.aams] = 0
            elif not attivo and riga.aams not in inviate:
                riga.corretto_a_mano = False
        proposta = _applica_proposta(
            riga,
            preordine.giorni_copertura,
            distanza,
            scorta_pct=scorta_pct,
            unita_forzate=inviate.get(riga.aams),
            toccata=riga.aams in inviate,
        )
        if proposta['giorni_fine'] is None:
            riga.data_fine = None
        else:
            riga.data_fine = inizio + timedelta(days=proposta['giorni_fine'])
        riga.save()
    _salva_totali(preordine)
    preordine.refresh_from_db()
    return JsonResponse({'status': 'success', 'preordine': _preordine_json(preordine, company)})


@require_auth
def api_tabacchi_preordine_csv(request, preordine_id):
    """Compat: stesso XLS Logista (non più CSV dettagliato)."""
    if request.method != 'GET':
        return JsonResponse({'status': 'error', 'error': 'Usa GET'}, status=405)
    company, err = _company(request)
    if err:
        return err
    preordine = TabacchiPreordine.objects.filter(id=preordine_id, company=company).first()
    if not preordine:
        return JsonResponse({'status': 'error', 'error': 'Preordine non trovato.'}, status=404)
    return _logista_attachment(preordine)


@require_auth
def api_tabacchi_preordine_logista(request, preordine_id):
    if request.method != 'GET':
        return JsonResponse({'status': 'error', 'error': 'Usa GET'}, status=405)
    company, err = _company(request)
    if err:
        return err
    preordine = TabacchiPreordine.objects.filter(id=preordine_id, company=company).first()
    if not preordine:
        return JsonResponse({'status': 'error', 'error': 'Preordine non trovato.'}, status=404)
    return _logista_attachment(preordine)


@require_auth
def api_tabacchi_preordine_deposita_tabauno(request, preordine_id):
    """Accoda deposito Ordine_Logista.xls sul PC negozio via agente TabaUno."""
    if request.method != 'POST':
        return JsonResponse({'status': 'error', 'error': 'Usa POST'}, status=405)
    company, err = _company(request)
    if err:
        return err
    preordine = TabacchiPreordine.objects.filter(id=preordine_id, company=company).first()
    if not preordine:
        return JsonResponse({'status': 'error', 'error': 'Preordine non trovato.'}, status=404)
    if not preordine.righe.filter(unita__gt=0).exists():
        return JsonResponse({'status': 'error', 'error': 'Nessuna riga con quantità da depositare.'}, status=409)
    if not agent_is_online(company):
        return JsonResponse({
            'status': 'error',
            'error': 'PC negozio offline. Avvia TabaUnoAgent e riprova.',
            'agent_online': False,
        }, status=409)
    expire_requests()
    existing = None
    for row in TabaUnoRequest.objects.filter(
        company=company,
        tipo=TabaUnoRequest.TIPO_DEPOSITA_ORDINE_LOGISTA,
        status__in=(TabaUnoRequest.PENDING, TabaUnoRequest.PROCESSING),
    ).order_by('created_at', 'id'):
        if (row.parametri or {}).get('preordine_id') == preordine.id:
            existing = row
            break
    if existing:
        return JsonResponse({
            'status': 'success',
            'created': False,
            'id': existing.id,
            'request_status': existing.status,
            'agent_online': True,
        })
    row = TabaUnoRequest.objects.create(
        company=company,
        date=timezone.localdate(),
        tipo=TabaUnoRequest.TIPO_DEPOSITA_ORDINE_LOGISTA,
        parametri={'preordine_id': preordine.id},
        requested_by=request.user,
    )
    return JsonResponse({
        'status': 'success',
        'created': True,
        'id': row.id,
        'request_status': row.status,
        'agent_online': True,
    }, status=201)


def _preordine_per_logista(company, preordine_id):
    if preordine_id:
        return TabacchiPreordine.objects.filter(id=preordine_id, company=company).first()
    return TabacchiPreordine.objects.filter(
        company=company,
        stato__in=(TabacchiPreordine.BOZZA, TabacchiPreordine.ESPORTATO),
    ).order_by('-creato_il', '-id').first()


@require_auth
def api_tabacchi_logista_invia(request):
    """Carica l'ordine nella proposta WebT (non lo invia): job in background sul servizio locale."""
    if request.method != 'POST':
        return JsonResponse({'status': 'error', 'error': 'Usa POST'}, status=405)
    company, err = _company(request)
    if err:
        return err
    data = _body(request)
    if data is None:
        return JsonResponse({'status': 'error', 'error': 'JSON non valido'}, status=400)
    if not logista_configurato():
        return JsonResponse({'status': 'error', 'error': 'Servizio Logista non configurato.'}, status=503)
    preordine = _preordine_per_logista(company, data.get('preordine_id'))
    if not preordine:
        return JsonResponse({'status': 'error', 'error': 'Preordine non trovato.'}, status=404)
    job, rifiuto = crea_job(
        company, preordine, request.user, bool(data.get('svuota')), LogistaInvioJob.ORIGINE_PAGINA,
    )
    if rifiuto:
        status, errore, attivo_id = rifiuto
        body = {'status': 'error', 'error': errore}
        if attivo_id:
            body['job_id'] = attivo_id
        return JsonResponse(body, status=status)
    return JsonResponse({'status': 'success', 'job_id': job.id, 'job': job_json(job)}, status=202)


@require_auth
def api_tabacchi_logista_job(request, job_id):
    if request.method != 'GET':
        return JsonResponse({'status': 'error', 'error': 'Usa GET'}, status=405)
    company, err = _company(request)
    if err:
        return err
    scadi_job_bloccati(company)
    job = LogistaInvioJob.objects.filter(id=job_id, company=company).first()
    if not job:
        return JsonResponse({'status': 'error', 'error': 'Job non trovato.'}, status=404)
    return JsonResponse({'status': 'success', 'job': job_json(job)})


@require_auth
def api_tabacchi_logista_job_foto(request, job_id):
    if request.method != 'GET':
        return JsonResponse({'status': 'error', 'error': 'Usa GET'}, status=405)
    company, err = _company(request)
    if err:
        return err
    job = LogistaInvioJob.objects.filter(id=job_id, company=company).first()
    rel = ''
    if job:
        rel = job.foto_invio_path if request.GET.get('tipo') == 'invio' else job.foto_path
    if not rel:
        return JsonResponse({'status': 'error', 'error': 'Foto non disponibile.'}, status=404)
    path = Path(settings.MEDIA_ROOT) / rel
    if not path.is_file():
        return JsonResponse({'status': 'error', 'error': 'Foto non disponibile.'}, status=404)
    return FileResponse(path.open('rb'), content_type='image/jpeg')
