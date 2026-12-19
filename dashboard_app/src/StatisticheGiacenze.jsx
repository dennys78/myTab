import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Wifi } from 'lucide-react';
import { apiFetch } from './api';

const FILTRI = [
  { id: 'tutti', label: 'Tutti' },
  { id: 'immancabile', label: 'Immancabili' },
  { id: 'esaurito', label: 'Esauriti' },
  { id: 'prima_consegna', label: 'Prima' },
  { id: 'rischio', label: 'Rischio' },
  { id: 'esclusi', label: 'Esclusi' },
];
const FILTRI_MEDIA = [0, 0.5, 1, 1.5, 2, 3, 5];
const MEDIA_DEFAULT = 0.5;
const FILTRI_PCT = [5, 10, 15, 20, 25, 30, 35, 40, 45, 50];

function sopraMedia(riga, soglia) {
  if (soglia == null || Number(soglia) <= 0) return true;
  return Number(riga.media) >= Number(soglia);
}

function etichettaMedia(n) {
  if (Number(n) <= 0) return 'Tutti';
  return `${Number(n).toLocaleString('it-IT', { maximumFractionDigits: 1 })} pz/gg`;
}

function classeRimanentePct(pct) {
  if (pct == null || !Number.isFinite(Number(pct))) return '';
  const n = Number(pct);
  if (n < 15) return 'gia-pct-low';
  if (n >= 50) return 'gia-pct-high';
  return 'gia-pct-mid';
}

const GIORNI_IT = ['Dom', 'Lun', 'Mar', 'Mer', 'Gio', 'Ven', 'Sab'];

function formattaChiusura(iso) {
  if (!iso) return '';
  const [y, m, d] = String(iso).slice(0, 10).split('-');
  return `${d}/${m}/${y}`;
}

/** Es. 2026-12-05 → «Sab 05». */
function formattaFineStimata(iso) {
  if (!iso) return '—';
  const [y, m, d] = String(iso).slice(0, 10).split('-').map(Number);
  if (!y || !m || !d) return '—';
  const data = new Date(y, m - 1, d, 12);
  if (Number.isNaN(data.getTime())) return '—';
  return `${GIORNI_IT[data.getDay()]} ${String(d).padStart(2, '0')}`;
}

/** Sabato della settimana in corso (lunedì–domenica). */
function sabatoSettimanaCorrente(oggi = new Date()) {
  const d = new Date(oggi.getFullYear(), oggi.getMonth(), oggi.getDate(), 12);
  const giorno = d.getDay();
  const versoLunedi = giorno === 0 ? -6 : 1 - giorno;
  d.setDate(d.getDate() + versoLunedi + 5);
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, '0');
  const day = String(d.getDate()).padStart(2, '0');
  return `${y}-${m}-${day}`;
}

function formattaNumero(value, digits = 1) {
  const n = Number(value);
  if (!Number.isFinite(n)) return '—';
  return n.toLocaleString('it-IT', { minimumFractionDigits: 0, maximumFractionDigits: digits });
}

function confronta(a, b, chiave, direzione) {
  const segno = direzione === 'asc' ? 1 : -1;
  const va = a[chiave];
  const vb = b[chiave];
  if (va == null && vb == null) return 0;
  if (va == null) return 1;
  if (vb == null) return -1;
  if (typeof va === 'number' && typeof vb === 'number') return (va - vb) * segno;
  if (typeof va === 'boolean' && typeof vb === 'boolean') return ((va === vb) ? 0 : va ? -1 : 1) * segno;
  return String(va).localeCompare(String(vb), 'it') * segno;
}

export default function StatisticheGiacenze() {
  const [online, setOnline] = useState(null);
  const [analisi, setAnalisi] = useState(null);
  const [requestId, setRequestId] = useState(null);
  const [attesa, setAttesa] = useState(false);
  const [errore, setErrore] = useState('');
  const [dataProiezione, setDataProiezione] = useState(() => sabatoSettimanaCorrente());
  const [filtroStato, setFiltroStato] = useState('tutti');
  const [filtroMedia, setFiltroMedia] = useState(MEDIA_DEFAULT);
  const [filtroPct, setFiltroPct] = useState(null);
  const [ordinamento, setOrdinamento] = useState({ chiave: 'alla_data', direzione: 'asc' });
  const [messaggio, setMessaggio] = useState('');
  const [salvandoAams, setSalvandoAams] = useState('');
  const pollRef = useRef(null);

  const ferma = () => {
    if (pollRef.current) clearTimeout(pollRef.current);
  };

  useEffect(() => () => ferma(), []);

  const caricaStato = useCallback(() => {
    apiFetch('/api/tabauno/status/')
      .then(r => r.json())
      .then(d => { if (d.status === 'success') setOnline(!!d.agent_online); })
      .catch(() => {});
  }, []);

  useEffect(() => {
    caricaStato();
    const timer = setInterval(caricaStato, 5000);
    return () => clearInterval(timer);
  }, [caricaStato]);

  const caricaAnalisi = useCallback(async (id, data) => {
    const params = new URLSearchParams();
    if (id) params.set('request_id', String(id));
    if (data) params.set('data', data);
    const response = await apiFetch(`/api/statistiche/giacenze/?${params}`);
    const body = await response.json();
    if (body.agent_online !== undefined) setOnline(!!body.agent_online);
    if (body.status !== 'success') {
      setErrore(body.error || 'Analisi non disponibile.');
      return null;
    }
    if (body.pronta && body.analisi) {
      setAnalisi(body.analisi);
      setRequestId(body.request_id);
      if (data) setDataProiezione(data);
      setErrore('');
    }
    return body;
  }, []);

  useEffect(() => {
    caricaAnalisi(null, sabatoSettimanaCorrente()).catch(() => {});
  }, [caricaAnalisi]);

  const leggi = async () => {
    if (online !== true || attesa) return;
    setErrore('');
    setMessaggio('');
    setAttesa(true);
    ferma();
    const response = await apiFetch('/api/statistiche/giacenze/lettura/', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: '{}',
    });
    const data = await response.json();
    if (data.status !== 'success') {
      setAttesa(false);
      setOnline(data.agent_online === undefined ? online : !!data.agent_online);
      setErrore(data.error || 'Richiesta non accodata.');
      return;
    }
    setOnline(!!data.agent_online);
    setRequestId(data.id);
    const started = Date.now();
    const poll = async () => {
      try {
        const stato = await apiFetch(`/api/tabauno/requests/${data.id}/`);
        const body = await stato.json();
        setOnline(!!body.agent_online);
        if (body.status === 'done') {
          const analisiBody = await caricaAnalisi(data.id, dataProiezione || sabatoSettimanaCorrente());
          setAttesa(false);
          if (analisiBody?.pronta) {
            const quando = analisiBody.analisi?.letto_alle
              ? String(analisiBody.analisi.letto_alle).replace('T', ' ').slice(0, 19)
              : '';
            setMessaggio(quando ? `Giacenze aggiornate · letto alle ${quando}` : 'Giacenze aggiornate.');
          }
          return;
        }
        if (body.status === 'error' || body.status === 'expired') {
          setAttesa(false);
          setErrore(body.error || 'Lettura TabaUno non riuscita.');
          return;
        }
        if (Date.now() - started > 120000) {
          setAttesa(false);
          setErrore('Lettura troppo lenta: riprova tra un minuto (eventuale richiesta bloccata sul PC).');
          return;
        }
        pollRef.current = setTimeout(poll, 2000);
      } catch {
        setAttesa(false);
        setErrore('Errore di rete durante la lettura.');
      }
    };
    pollRef.current = setTimeout(poll, 2000);
  };

  const cambiaData = async (value) => {
    setDataProiezione(value);
    if (!requestId && !analisi) return;
    setErrore('');
    await caricaAnalisi(requestId, value);
  };

  const impostaEscluso = async (riga, escluso) => {
    if (!riga?.aams || salvandoAams) return;
    setSalvandoAams(riga.aams);
    setErrore('');
    try {
      const response = await apiFetch('/api/statistiche/giacenze/esclusi/', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ aams: riga.aams, escluso }),
      });
      const body = await response.json();
      if (body.status !== 'success') {
        setErrore(body.error || 'Salvataggio non riuscito.');
        return;
      }
      await caricaAnalisi(requestId, dataProiezione || sabatoSettimanaCorrente());
      setMessaggio(escluso
        ? `${riga.descrizione || riga.aams} escluso dalla statistica.`
        : `${riga.descrizione || riga.aams} di nuovo in statistica.`);
    } catch {
      setErrore('Errore di rete durante il salvataggio.');
    } finally {
      setSalvandoAams('');
    }
  };

  const etichette = analisi?.etichette_stato || {
    esaurito: 'Esaurito',
    prima_consegna: 'Finisce prima dell’ordine',
    rischio: 'Rischio',
    ok: 'Copre',
    fermo: 'Fermo',
  };

  const dopoFiltroPct = useMemo(() => {
    const tutte = analisi?.righe || [];
    if (filtroPct == null) return tutte;
    const maxPct = Number(filtroPct);
    // Solo prodotti con % rimanente tra 0 e la soglia scelta (inclusa).
    return tutte.filter(r => {
      if (r.rimanente_pct == null || r.rimanente_pct === '') return false;
      const pct = Number(r.rimanente_pct);
      return Number.isFinite(pct) && pct >= 0 && pct <= maxPct;
    });
  }, [analisi, filtroPct]);

  const dopoFiltroMedia = useMemo(
    () => dopoFiltroPct.filter(r => sopraMedia(r, filtroMedia)),
    [dopoFiltroPct, filtroMedia],
  );

  const conteggi = useMemo(() => {
    const out = {
      tutti: dopoFiltroMedia.length,
      immancabile: 0,
      esaurito: 0,
      prima_consegna: 0,
      rischio: 0,
      esclusi: (analisi?.esclusi || []).length,
    };
    for (const riga of dopoFiltroMedia) {
      if (out[riga.stato] != null) out[riga.stato] += 1;
      if (riga.immancabile) out.immancabile += 1;
    }
    return out;
  }, [dopoFiltroMedia, analisi]);

  const righe = useMemo(() => {
    let lista = filtroStato === 'esclusi'
      ? [...(analisi?.esclusi || [])]
      : [...dopoFiltroMedia];
    if (filtroStato === 'immancabile') lista = lista.filter(r => r.immancabile);
    else if (filtroStato !== 'tutti' && filtroStato !== 'esclusi') lista = lista.filter(r => r.stato === filtroStato);
    const { chiave, direzione } = ordinamento;
    lista.sort((a, b) => confronta(a, b, chiave, direzione));
    return lista;
  }, [analisi, dopoFiltroMedia, filtroStato, ordinamento]);

  const ordina = (chiave) => {
    setOrdinamento(prev => (
      prev.chiave === chiave
        ? { chiave, direzione: prev.direzione === 'asc' ? 'desc' : 'asc' }
        : { chiave, direzione: 'asc' }
    ));
  };

  const freccia = (chiave) => {
    if (ordinamento.chiave !== chiave) return '';
    return ordinamento.direzione === 'asc' ? ' ↑' : ' ↓';
  };

  const intestazione = (chiave, titolo, sotto = '', classe = 'gia-col-num') => (
    <th className={classe}>
      <button
        type="button"
        className={`tab-sort gia-sort ${ordinamento.chiave === chiave ? 'active' : ''}`}
        onClick={() => ordina(chiave)}
      >
        <span className="gia-th-main">{titolo}{freccia(chiave)}</span>
        {sotto ? <span className="gia-th-sub">{sotto}</span> : null}
      </button>
    </th>
  );

  const badgeStato = (riga) => {
    if (!riga.stato) {
      return <span className="gia-badge gia-fermo">Escluso</span>;
    }
    if (riga.immancabile) {
      return <span className="gia-badge gia-immancabile">Immancabile</span>;
    }
    return <span className={`gia-badge gia-${riga.stato}`}>{etichette[riga.stato]}</span>;
  };

  return (
    <div className="tab-page gia-page">
      <header className="tab-header">
        <div>
          <h1>Giacenze</h1>
          <p className="tab-sub">
            {analisi?.ultimo_giorno_chiuso
              ? `Vendite delle ultime 4 settimane · chiusura del ${formattaChiusura(analisi.ultimo_giorno_chiuso)}`
              : 'Vendite delle ultime 4 settimane · proiezione giacenze'}
          </p>
        </div>
      </header>

      {errore && <div className="tab-error">{errore}</div>}
      {messaggio && !errore && <div className="tab-ok">{messaggio}</div>}

      <div className="tab-controls gia-controls">
        {analisi && (
          <>
            <div className="tab-control">
              <span className="tab-label">Giacenza stimata al</span>
              <input
                type="date"
                value={dataProiezione || analisi.data_proiezione}
                min={new Date().toISOString().slice(0, 10)}
                onChange={e => cambiaData(e.target.value)}
              />
            </div>
            <div className="tab-control">
              <span className="tab-label">Media giornaliera</span>
              <select
                value={String(filtroMedia)}
                onChange={e => setFiltroMedia(Number(e.target.value))}
                aria-label="Media giornaliera minima"
                title="Mostra solo articoli con media di vendita giornaliera da questa soglia in su"
              >
                {FILTRI_MEDIA.map(n => (
                  <option key={n} value={String(n)}>{etichettaMedia(n)}</option>
                ))}
              </select>
            </div>
            <div className="tab-control">
              <span className="tab-label">Scorta sul venduto ≤</span>
              <select
                value={filtroPct == null ? '' : String(filtroPct)}
                onChange={e => {
                  const raw = e.target.value;
                  setFiltroPct(raw === '' ? null : Number(raw));
                  setFiltroStato('tutti');
                  if (raw !== '') {
                    setOrdinamento({ chiave: 'rimanente_pct', direzione: 'asc' });
                  }
                }}
                aria-label="Scorta massima rispetto al venduto delle ultime 4 settimane"
                title="Mostra solo articoli la cui giacenza è al massimo questa percentuale del venduto delle ultime 4 settimane"
              >
                <option value="">Tutti</option>
                {FILTRI_PCT.map(n => (
                  <option key={n} value={String(n)}>{n}%</option>
                ))}
              </select>
            </div>
          </>
        )}
        {!analisi && (
          <div className="tab-control gia-control-leggi">
            <button
              type="button"
              className="tab-btn primary gia-btn-leggi"
              onClick={leggi}
              disabled={attesa || online !== true}
              title={online === true ? 'PC remoto raggiungibile' : 'PC remoto non raggiungibile'}
            >
              <Wifi size={16} aria-hidden="true" />
              {attesa ? 'Lettura…' : 'Leggi da PC'}
            </button>
          </div>
        )}
      </div>

      {analisi && (
        <div className="tab-controls gia-controls gia-controls-tools">
          <div className="tab-control gia-control-filtri">
            <div className="gia-filtri" role="group" aria-label="Filtra per stato">
              {FILTRI.map(filtro => (
                <button
                  key={filtro.id}
                  type="button"
                  className={`gia-filtro-btn gia-${filtro.id} ${filtroStato === filtro.id ? 'active' : ''}`}
                  onClick={() => setFiltroStato(filtro.id)}
                >
                  <span className="gia-filtro-dot" aria-hidden="true" />
                  <span className="gia-filtro-label">{filtro.label}</span>
                  <span className="gia-filtro-count">{conteggi[filtro.id] || 0}</span>
                </button>
              ))}
            </div>
          </div>
          <div className="tab-control gia-control-leggi">
            <button
              type="button"
              className="tab-btn primary gia-btn-leggi"
              onClick={leggi}
              disabled={attesa || online !== true}
              title={online === true ? 'PC remoto raggiungibile' : 'PC remoto non raggiungibile'}
            >
              <Wifi size={16} aria-hidden="true" />
              {attesa ? 'Lettura…' : 'Aggiorna da PC'}
            </button>
          </div>
        </div>
      )}

      {!analisi && !attesa && (
        <p className="tab-empty">
          {online === true
            ? 'Premi «Leggi da PC» per caricare le giacenze.'
            : 'Il PC remoto non è raggiungibile: avvia TabaUnoAgent e riprova.'}
        </p>
      )}

      {analisi && (
        <>
          <div className="gia-sep" aria-hidden="true" />

          <div className="tab-table-wrap gia-table-wrap">
            <table className="tab-table gia-table">
              <thead>
                <tr>
                  {intestazione('descrizione', 'Articolo', '', 'gia-col-articolo')}
                  {intestazione('giacenza', 'Giac.', 'oggi')}
                  {intestazione('media', 'Media', 'pz/gg · S1…S4')}
                  {intestazione('rimanente_pct', 'Venduto', '% vs media 4sett')}
                  {intestazione('data_fine', 'Fine', 'stimata')}
                  {intestazione('alla_data', 'Stimati', formattaChiusura(analisi.data_proiezione))}
                  {intestazione('stato', 'Stato', '', 'gia-col-stato')}
                  <th className="gia-col-flag">
                    <span className="gia-th-main">Escludi</span>
                    <span className="gia-th-sub">flag</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {righe.map(riga => (
                  <tr key={riga.aams} className={`gia-row gia-${riga.immancabile ? 'immancabile' : (riga.stato || 'fermo')}${riga.escluso ? ' gia-row-escluso' : ''}`}>
                    <td className="gia-col-articolo">
                      <span className="gia-nome">{riga.descrizione || '—'}</span>
                    </td>
                    <td className="gia-col-num">{formattaNumero(riga.giacenza, 0)}</td>
                    <td className="gia-col-num">
                      {formattaNumero(riga.media, 1)}
                      {(riga.settimane || []).length > 0 && (
                        <span className="gia-trend">{(riga.settimane || []).join(' · ')}</span>
                      )}
                    </td>
                    <td className="gia-col-num">
                      {formattaNumero(riga.venduto_4_settimane, 0)}
                      {riga.rimanente_pct != null && (
                        <span className={`gia-trend ${classeRimanentePct(riga.rimanente_pct)}`}>
                          {riga.rimanente_pct}%
                        </span>
                      )}
                    </td>
                    <td className="gia-col-num" title={riga.data_fine ? formattaChiusura(riga.data_fine) : undefined}>
                      {riga.data_fine ? formattaFineStimata(riga.data_fine) : '—'}
                    </td>
                    <td className={`gia-col-num ${Number(riga.alla_data) < 0 ? 'gia-neg' : ''}`}>
                      {formattaNumero(riga.alla_data, 0)}
                      {riga.mancanti_alla_data > 0 && (
                        <span className="gia-manca"> (−{riga.mancanti_alla_data})</span>
                      )}
                    </td>
                    <td className="gia-col-stato">{badgeStato(riga)}</td>
                    <td className="gia-col-flag">
                      <label className="gia-flag" title={riga.escluso ? 'Togli il flag e rimetti l’articolo in statistica' : 'Escludi dalla statistica. Resta fuori finché non togli il flag.'}>
                        <input
                          type="checkbox"
                          checked={!!riga.escluso || filtroStato === 'esclusi'}
                          disabled={salvandoAams === riga.aams}
                          onChange={() => impostaEscluso(riga, !(riga.escluso || filtroStato === 'esclusi'))}
                          aria-label={`${riga.escluso || filtroStato === 'esclusi' ? 'Rimetti in statistica' : 'Escludi'} ${riga.descrizione || riga.aams}`}
                        />
                      </label>
                    </td>
                  </tr>
                ))}
                {!righe.length && (
                  <tr>
                    <td colSpan={8} className="tab-empty-cell">
                      {filtroStato === 'esclusi'
                        ? 'Nessun articolo escluso.'
                        : (filtroMedia > 0
                          ? `Nessun articolo con media ≥ ${etichettaMedia(filtroMedia)} per questo filtro.`
                          : (filtroPct != null
                            ? `Nessun articolo con rimanente da 0% a ${filtroPct}%.`
                            : 'Nessun articolo in magazzino.'))}
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </>
      )}
    </div>
  );
}
