import { useState } from 'react';
import { Loader2, Sparkles } from 'lucide-react';
import { apiFetch } from './api';
import { REPARTI_CHART_PERIOD_OPTIONS } from './dateFilters';

const ANDAMENTO_CLASS = {
  in_crescita: 'dash-briefing--up',
  in_calo: 'dash-briefing--down',
  stabile: 'dash-briefing--flat',
};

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
          <h2 id="dash-briefing-title" className="dash-briefing__title">Andamento</h2>
          <p className="dash-briefing__hint">KPI dalle chiusure + sintesi breve (IA se configurata).</p>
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
          {briefing.sintesi && (
            <p className="dash-briefing__sintesi">{briefing.sintesi}</p>
          )}
          <ul className="dash-briefing__bullets">
            {(briefing.bullets || []).map((line) => (
              <li key={line}>{line}</li>
            ))}
          </ul>
          {!briefing.ai_used && (
            <p className="dash-briefing__meta">Sintesi IA non disponibile — mostrati solo i fatti calcolati.</p>
          )}
        </div>
      )}
    </section>
  );
}
