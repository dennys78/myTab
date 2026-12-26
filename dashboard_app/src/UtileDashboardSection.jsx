import { useEffect, useMemo, useState } from 'react';
import { Percent } from 'lucide-react';
import { apiFetch } from './api';
import { getCurrentMonthName } from './incassatoUtils';
import { calcolaUtile } from './utileUtils';

const PERIOD_OPTIONS = [
  { value: 'month', label: 'Mese corrente' },
  { value: 'year', label: 'Anno corrente' },
];

function euro(value) {
  return `€ ${Number(value || 0).toFixed(2)}`;
}

export default function UtileDashboardSection({ closures }) {
  const now = new Date();
  const year = now.getFullYear();
  const monthIndex = now.getMonth();
  const [period, setPeriod] = useState('month');
  const [departments, setDepartments] = useState([]);
  const [error, setError] = useState('');

  useEffect(() => {
    let cancelled = false;
    apiFetch('/api/departments/')
      .then((r) => r.json())
      .then((d) => {
        if (cancelled) return;
        if (d.status === 'success') setDepartments(d.data || []);
        else setError(d.error || 'Reparti non disponibili.');
      })
      .catch(() => {
        if (!cancelled) setError('Errore di rete nel caricamento dei reparti.');
      });
    return () => {
      cancelled = true;
    };
  }, [closures]);

  const calcolo = useMemo(
    () => calcolaUtile(closures, departments, year, period === 'year' ? null : monthIndex),
    [closures, departments, year, monthIndex, period],
  );

  const monthName = getCurrentMonthName();
  const periodoLabel = period === 'year' ? String(year) : monthName;

  return (
    <section className="utile-section" aria-labelledby="utile-heading">
      <div className="utile-section__header">
        <div>
          <div className="utile-section__title-row">
            <Percent size={22} className="utile-section__icon" aria-hidden />
            <h2 id="utile-heading" className="utile-section__title">Utile</h2>
          </div>
          <p className="utile-section__hint">
            Utile = venduto del reparto × % utile impostata in Gestione Reparti.
            Il venduto è la somma delle entrate dalle chiusure cassa.
          </p>
        </div>
        <div className="incassato-section__filter">
          <label htmlFor="utile-period" className="incassato-section__filter-label">Periodo</label>
          <select
            id="utile-period"
            className="reparti-chart-select"
            value={period}
            onChange={(e) => setPeriod(e.target.value)}
          >
            {PERIOD_OPTIONS.map((option) => (
              <option key={option.value} value={option.value}>{option.label}</option>
            ))}
          </select>
        </div>
      </div>

      {error && <p className="utile-section__error">{error}</p>}

      <div className="incassato-kpis utile-kpis">
        <div className="incassato-kpi incassato-kpi--primary">
          <span className="incassato-kpi__label">Utile {periodoLabel}</span>
          <span className="incassato-kpi__value">{euro(calcolo.utile)}</span>
        </div>
        <div className="incassato-kpi">
          <span className="incassato-kpi__label">Venduto {periodoLabel}</span>
          <span className="incassato-kpi__value incassato-kpi__value--muted">{euro(calcolo.venduto)}</span>
        </div>
      </div>

      {calcolo.vendutoSenzaPct > 0 && (
        <p className="utile-section__hint">
          Venduto senza % utile: <strong>{euro(calcolo.vendutoSenzaPct)}</strong>.
          Imposta la percentuale in Gestione → Reparti.
        </p>
      )}

      {calcolo.righe.length === 0 ? (
        <p className="utile-section__empty">Nessun venduto nel periodo selezionato.</p>
      ) : (
        <div className="utile-table-wrap">
          <table className="utile-table">
            <thead>
              <tr>
                <th>Reparto</th>
                <th>% Utile</th>
                <th>Venduto</th>
                <th>Utile</th>
              </tr>
            </thead>
            <tbody>
              {calcolo.righe.map((riga) => (
                <tr key={riga.name}>
                  <td data-label="Reparto">{riga.name}</td>
                  <td data-label="% Utile">{riga.utile_pct > 0 ? `${riga.utile_pct.toFixed(2)}%` : '—'}</td>
                  <td data-label="Venduto">{euro(riga.venduto)}</td>
                  <td data-label="Utile">{euro(riga.utile)}</td>
                </tr>
              ))}
              <tr className="utile-table__total">
                <td data-label="Reparto">Totale</td>
                <td data-label="% Utile">—</td>
                <td data-label="Venduto">{euro(calcolo.venduto)}</td>
                <td data-label="Utile">{euro(calcolo.utile)}</td>
              </tr>
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
