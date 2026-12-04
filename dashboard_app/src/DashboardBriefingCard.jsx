import { useState } from 'react';
import { Loader2, Sparkles } from 'lucide-react';
import { apiFetch } from './api';
import { REPARTI_CHART_PERIOD_OPTIONS } from './dateFilters';

const ANDAMENTO_CLASS = {
  in_crescita: 'dash-briefing--up',
  in_calo: 'dash-briefing--down',
  stabile: 'dash-briefing--flat',
};

function formatEuro(n) {
  const v = Number(n);
  if (!Number.isFinite(v)) return '—';
  return v.toLocaleString('it-IT', { style: 'currency', currency: 'EUR' });
}

function formatDelta(pct) {
  if (pct == null || !Number.isFinite(Number(pct))) return 'n/d';
  const n = Number(pct);
  const sign = n > 0 ? '+' : '';
  return `${sign}${n.toLocaleString('it-IT', { maximumFractionDigits: 1 })}%`;
}

export default function DashboardBriefingCard() {
  const [period, setPeriod] = useState('month');
  const [loading, setLoading] = useState(false);
  const [errore, setErrore] = useState('');
  const [briefing, setBriefing] = useState(null);

  const analizza = async () => {
    setLoading(true);
    setErrore('');
    try {
      const res = await apiFetch('/api/dashboard/briefing/', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ period, use_ai: true }),
      });
      const data = await res.json();
      if (data.status !== 'success' || !data.briefing) {
        throw new Error(data.error || 'Analisi non disponibile.');
      }
      setBriefing(data.briefing);
    } catch (err) {
      setBriefing(null);
      setErrore(err.message || 'Errore di rete.');
    } finally {
      setLoading(false);
    }
  };

  return (
    <section className="dash-briefing" aria-labelledby="dash-briefing-title">
      <div className="dash-briefing__toolbar">
        <div className="dash-briefing__intro">
          <h2 id="dash-briefing-title" className="dash-briefing__title">Andamento per categoria</h2>
          <p className="dash-briefing__hint">Reparti rilevanti + analisi breve con suggerimenti.</p>
        </div>
        <div className="dash-briefing__actions">
          <label className="dash-briefing__period">
            <span className="dash-briefing__period-label">Periodo</span>
            <select
              value={period}
              onChange={(e) => setPeriod(e.target.value)}
              disabled={loading}
              aria-label="Periodo analisi"
            >
              {REPARTI_CHART_PERIOD_OPTIONS.map((opt) => (
                <option key={opt.value} value={opt.value}>{opt.label}</option>
              ))}
            </select>
          </label>
          <button
            type="button"
            className="tab-btn primary dash-briefing__btn"
            onClick={analizza}
            disabled={loading}
          >
            {loading ? <Loader2 size={16} className="spin" /> : <Sparkles size={16} />}
            {loading ? 'Analisi…' : 'Analizza periodo'}
          </button>
        </div>
      </div>

      {errore && <div className="tab-error dash-briefing__error">{errore}</div>}

      {briefing && (
        <div className={`dash-briefing__card ${ANDAMENTO_CLASS[briefing.andamento] || ''}`}>
          <p className="dash-briefing__headline">{briefing.headline}</p>

          {(briefing.categorie || []).length > 0 && (
            <div className="dash-briefing__cats" role="table" aria-label="Categorie">
              <div className="dash-briefing__cats-head" role="row">
                <span role="columnheader">Categoria</span>
                <span role="columnheader">Incasso</span>
                <span role="columnheader">Mix</span>
                <span role="columnheader">vs prec.</span>
              </div>
              {briefing.categorie.map((cat) => (
                <div
                  key={cat.label}
                  className={`dash-briefing__cats-row dash-briefing__cats-row--${cat.stato || 'stabile'}`}
                  role="row"
                >
                  <span role="cell" className="dash-briefing__cat-name">{cat.label}</span>
                  <span role="cell">{formatEuro(cat.importo)}</span>
                  <span role="cell">{String(cat.share_pct).replace('.', ',')}%</span>
                  <span role="cell">{formatDelta(cat.delta_pct)}</span>
                </div>
              ))}
            </div>
          )}

          {briefing.analisi && (
            <div className="dash-briefing__analisi">
              <h3 className="dash-briefing__analisi-title">Analisi e suggerimenti</h3>
              <p className="dash-briefing__sintesi">{briefing.analisi}</p>
            </div>
          )}

          {briefing.ai_used ? (
            <p className="dash-briefing__meta">Testo rivisto con IA sulle categorie calcolate.</p>
          ) : (
            <p className="dash-briefing__meta">Analisi deterministica dalle chiusure (IA non usata).</p>
          )}
        </div>
      )}
    </section>
  );
}
