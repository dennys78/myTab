import { matchesDept } from './repartiChartUtils';

const MONTH_LABELS_SHORT = ['Gen', 'Feb', 'Mar', 'Apr', 'Mag', 'Giu', 'Lug', 'Ago', 'Set', 'Ott', 'Nov', 'Dic'];

/** Valore scope: stringa vuota = totale di tutti i reparti */
export const INCASSATO_SCOPE_ALL = '';

function roundMoney(n) {
  return Math.round(n * 100) / 100;
}

/** Entrate reparto; se assenti usa saldo positivo (chiusure incomplete). */
export function itemIncassato(item) {
  const entrate = Number(item.entrate) || 0;
  if (entrate > 0) return entrate;
  const saldo = Number(item.saldo) || 0;
  return saldo > 0 ? saldo : 0;
}

export function closureIncassato(closure) {
  return roundMoney((closure.items || []).reduce((sum, item) => sum + itemIncassato(item), 0));
}

function closureIncassatoForDept(closure, deptKey) {
  if (!deptKey) return closureIncassato(closure);
  let total = 0;
  for (const item of closure.items || []) {
    if (matchesDept(item.descrizione, deptKey)) total += itemIncassato(item);
  }
  return roundMoney(total);
}

function closureAmount(closure, deptKey = INCASSATO_SCOPE_ALL) {
  return closureIncassatoForDept(closure, deptKey || '');
}

export function getMonthLabel(monthIndex) {
  return MONTH_LABELS_SHORT[monthIndex] || '';
}

export function getTotalIncassatoForMonth(closures, year, monthIndex, deptKey = INCASSATO_SCOPE_ALL) {
  let total = 0;
  for (const c of closures) {
    const d = new Date(`${c.date}T12:00:00`);
    if (Number.isNaN(d.getTime())) continue;
    if (d.getFullYear() === year && d.getMonth() === monthIndex) {
      total += closureAmount(c, deptKey);
    }
  }
  return roundMoney(total);
}

export function getTotalIncassatoForYear(closures, year, deptKey = INCASSATO_SCOPE_ALL) {
  let total = 0;
  for (const c of closures) {
    const d = new Date(`${c.date}T12:00:00`);
    if (Number.isNaN(d.getTime())) continue;
    if (d.getFullYear() === year) total += closureAmount(c, deptKey);
  }
  return roundMoney(total);
}

/** Serie giornaliera nel mese (solo giorni con chiusure). */
export function getDailyIncassatoSeries(closures, year, monthIndex, deptKey = INCASSATO_SCOPE_ALL) {
  const byDate = new Map();
  for (const c of closures) {
    const d = new Date(`${c.date}T12:00:00`);
    if (Number.isNaN(d.getTime())) continue;
    if (d.getFullYear() !== year || d.getMonth() !== monthIndex) continue;
    const inc = closureAmount(c, deptKey);
    if (inc <= 0) continue;
    byDate.set(c.date, roundMoney((byDate.get(c.date) || 0) + inc));
  }
  return [...byDate.entries()]
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([date, value]) => ({ date, value, label: formatDayLabel(date) }));
}

/** Serie mensile nell'anno (12 mesi, anche a zero). */
export function getMonthlyIncassatoSeries(closures, year, deptKey = INCASSATO_SCOPE_ALL) {
  const totals = Array(12).fill(0);
  for (const c of closures) {
    const d = new Date(`${c.date}T12:00:00`);
    if (Number.isNaN(d.getTime())) continue;
    if (d.getFullYear() !== year) continue;
    totals[d.getMonth()] += closureAmount(c, deptKey);
  }
  return totals.map((value, monthIndex) => ({
    monthIndex,
    value: roundMoney(value),
    label: getMonthLabel(monthIndex),
  }));
}

function formatDayLabel(iso) {
  const d = new Date(`${iso}T12:00:00`);
  return d.toLocaleDateString('it-IT', { day: '2-digit', month: '2-digit' });
}

export function averageNonZeroValues(series) {
  const values = series.map((p) => p.value).filter((v) => v > 0);
  if (!values.length) return null;
  return roundMoney(values.reduce((a, b) => a + b, 0) / values.length);
}

/** Giorni aperti (lun–sab) inclusivi tra due date. */
export function countOpenDaysFromTo(startDate, endDate) {
  const start = new Date(startDate);
  const end = new Date(endDate);
  if (Number.isNaN(start.getTime()) || Number.isNaN(end.getTime()) || end < start) return 0;
  start.setHours(12, 0, 0, 0);
  end.setHours(12, 0, 0, 0);
  let n = 0;
  const cur = new Date(start);
  while (cur <= end) {
    if (cur.getDay() !== 0) n += 1;
    cur.setDate(cur.getDate() + 1);
  }
  return n;
}

/** Giorni aperti ancora da lavorare: da domani a fine mese, senza domeniche. */
export function remainingOpenDaysInMonth(today = new Date()) {
  const y = today.getFullYear();
  const m = today.getMonth();
  const last = new Date(y, m + 1, 0);
  const tomorrow = new Date(y, m, today.getDate() + 1);
  if (tomorrow > last) return 0;
  return countOpenDaysFromTo(tomorrow, last);
}

export function projectMonthClose(partialTotal, dailyAvg, remainingOpenDays) {
  const partial = Number(partialTotal) || 0;
  const avg = Number(dailyAvg) || 0;
  const days = Math.max(0, Number(remainingOpenDays) || 0);
  if (avg <= 0 || days <= 0) return roundMoney(partial);
  return roundMoney(partial + avg * days);
}

/**
 * Proiezione chiusura mese corrente per scope (totale o reparto).
 * Media = totale finora / giorni aperti già trascorsi (lun–sab, domeniche escluse).
 * Giorni restanti = aperti da domani a fine mese.
 */
export function getCurrentMonthForecast(closures, year, monthIndex, deptKey = INCASSATO_SCOPE_ALL, today = new Date()) {
  const partial = getTotalIncassatoForMonth(closures, year, monthIndex, deptKey);
  const monthStart = new Date(year, monthIndex, 1);
  const lastDay = new Date(year, monthIndex + 1, 0).getDate();
  const sameMonth = today.getFullYear() === year && today.getMonth() === monthIndex;
  const elapsedEnd = sameMonth ? today : new Date(year, monthIndex, lastDay);
  const openElapsed = countOpenDaysFromTo(monthStart, elapsedEnd);
  const dailyAvg = openElapsed > 0 ? roundMoney(partial / openElapsed) : null;
  const remainingOpen = sameMonth ? remainingOpenDaysInMonth(today) : 0;
  const incomplete = sameMonth && today.getDate() < lastDay;
  const projected = incomplete
    ? projectMonthClose(partial, dailyAvg, remainingOpen)
    : partial;
  return {
    partial,
    dailyAvg,
    openElapsedDays: openElapsed,
    remainingOpenDays: remainingOpen,
    projected,
    incomplete: Boolean(incomplete && remainingOpen > 0),
  };
}

/** Serie mensile con forecast sul mese corrente (se incompleto). */
export function getMonthlyIncassatoSeriesWithForecast(
  closures,
  year,
  deptKey = INCASSATO_SCOPE_ALL,
  today = new Date(),
) {
  const series = getMonthlyIncassatoSeries(closures, year, deptKey);
  if (today.getFullYear() !== year) return series;
  const monthIndex = today.getMonth();
  const forecast = getCurrentMonthForecast(closures, year, monthIndex, deptKey, today);
  if (!forecast.incomplete || !(forecast.projected > forecast.partial)) return series;
  return series.map((point) => (
    point.monthIndex === monthIndex
      ? { ...point, forecast: forecast.projected }
      : point
  ));
}

export const INCASSATO_PERIOD_OPTIONS = [
  { value: 'month', label: 'Mese corrente' },
  { value: 'year', label: 'Anno corrente' },
];

export function getIncassatoPeriodLabel(period) {
  return period === 'year' ? 'anno corrente' : 'mese corrente';
}

export function getCurrentMonthName() {
  const now = new Date();
  return now.toLocaleDateString('it-IT', { month: 'long', year: 'numeric' });
}
