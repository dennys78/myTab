import { itemIncassato } from './incassatoUtils';
import { normalizeDept } from './repartiChartUtils';

function roundMoney(n) {
  return Math.round((Number(n) || 0) * 100) / 100;
}

export function utileDaVenduto(venduto, pct) {
  return roundMoney((Number(venduto) || 0) * (Number(pct) || 0) / 100);
}

function inPeriod(isoDate, year, monthIndex) {
  const d = new Date(`${isoDate}T12:00:00`);
  if (Number.isNaN(d.getTime())) return false;
  if (d.getFullYear() !== year) return false;
  if (monthIndex == null) return true;
  return d.getMonth() === monthIndex;
}

/**
 * Utile per reparto: venduto (entrate delle chiusure) × % utile.
 * monthIndex null = tutto l'anno.
 */
export function calcolaUtile(closures, departments, year, monthIndex = null) {
  const pctByName = new Map();
  for (const dept of departments || []) {
    const key = normalizeDept(dept.name);
    if (!key) continue;
    pctByName.set(key, Number(dept.utile_pct) || 0);
  }

  const vendutoByName = new Map();
  for (const closure of closures || []) {
    if (!inPeriod(closure.date, year, monthIndex)) continue;
    for (const item of closure.items || []) {
      const key = normalizeDept(item.descrizione);
      if (!key) continue;
      vendutoByName.set(key, roundMoney((vendutoByName.get(key) || 0) + itemIncassato(item)));
    }
  }

  const names = new Set([...pctByName.keys(), ...vendutoByName.keys()]);
  const righe = [...names]
    .map((name) => {
      const venduto = vendutoByName.get(name) || 0;
      const utilePct = pctByName.has(name) ? pctByName.get(name) : 0;
      return {
        name,
        utile_pct: utilePct,
        venduto,
        utile: utileDaVenduto(venduto, utilePct),
        senza_percentuale: !pctByName.has(name) || utilePct <= 0,
      };
    })
    .filter((riga) => riga.venduto > 0 || riga.utile_pct > 0)
    .sort((a, b) => b.utile - a.utile || b.venduto - a.venduto || a.name.localeCompare(b.name));

  const venduto = roundMoney(righe.reduce((sum, riga) => sum + riga.venduto, 0));
  const utile = roundMoney(righe.reduce((sum, riga) => sum + riga.utile, 0));
  const vendutoSenzaPct = roundMoney(
    righe.filter((riga) => riga.senza_percentuale).reduce((sum, riga) => sum + riga.venduto, 0),
  );

  return { righe, venduto, utile, vendutoSenzaPct };
}
