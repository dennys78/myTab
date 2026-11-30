import {
  LayoutDashboard,
  Receipt,
  Sparkles,
  Wallet,
  ArrowLeftRight,
  PiggyBank,
  Settings,
  ScrollText,
  ClipboardList,
  ChartColumn,
  KeyRound,
} from 'lucide-react';

export const SIDEBAR_ITEMS = [
  { id: 'dashboard', label: 'Dashboard', icon: LayoutDashboard, adminOnly: true },
  { id: 'chiusure', label: 'Chiusure Cassa', icon: Receipt, adminOnly: true },
  { id: 'acquisisci-ai', label: 'Acquisisci con IA', icon: Sparkles, adminOnly: false },
  { id: 'versamenti', label: 'Versamenti', icon: Wallet, adminOnly: false },
  { id: 'movimenti', label: 'Movimenti', icon: ArrowLeftRight, adminOnly: false },
  { id: 'fondo-cassa', label: 'Fondo Cassa', icon: PiggyBank, adminOnly: false },
  { id: 'ricevute', label: 'Ricevute', icon: ScrollText, adminOnly: false },
  { id: 'ordini', label: 'Ordini', icon: ClipboardList, adminOnly: false },
  { id: 'statistiche', label: 'Statistiche', icon: ChartColumn, adminOnly: false },
  { id: 'credenziali-portali', label: 'Credenziali portali', icon: KeyRound, adminOnly: true },
  { id: 'impostazioni', label: 'Impostazioni', icon: Settings, adminOnly: false, pushToBottom: true },
];

export function getDefaultSidebarMenu(role) {
  const isAdmin = role === 'amministratore';
  return SIDEBAR_ITEMS
    .filter(item => isAdmin || !item.adminOnly)
    .map(item => item.id);
}

export function normalizeSidebarMenu(role, menuIds) {
  const isAdmin = role === 'amministratore';
  const allIds = new Set(SIDEBAR_ITEMS.map(item => item.id));
  const selected = (menuIds || []).filter(id => allIds.has(id));
  if (!selected.length) return getDefaultSidebarMenu(role);
  // Menu salvati prima di Statistiche: aggiunge la voce dopo Ordini.
  if (!selected.includes('statistiche')) {
    const idx = selected.indexOf('ordini');
    if (idx >= 0) selected.splice(idx + 1, 0, 'statistiche');
    else selected.push('statistiche');
  }
  // Menu salvati prima di Credenziali portali: solo admin.
  if (isAdmin && !selected.includes('credenziali-portali')) {
    const idx = selected.indexOf('impostazioni');
    if (idx >= 0) selected.splice(idx, 0, 'credenziali-portali');
    else selected.push('credenziali-portali');
  }
  if (!isAdmin) {
    const adminIds = new Set(SIDEBAR_ITEMS.filter(item => item.adminOnly).map(item => item.id));
    for (let i = selected.length - 1; i >= 0; i -= 1) {
      if (adminIds.has(selected[i])) selected.splice(i, 1);
    }
  }
  return SIDEBAR_ITEMS.map(item => item.id).filter(id => selected.includes(id));
}

export function getVisibleNavItems(role, menuIds) {
  const normalized = normalizeSidebarMenu(role, menuIds ?? getDefaultSidebarMenu(role));
  const byId = Object.fromEntries(SIDEBAR_ITEMS.map(item => [item.id, item]));
  return normalized.map(id => byId[id]).filter(Boolean);
}

export function canAccessView(role, menuIds, viewId) {
  return getVisibleNavItems(role, menuIds).some(item => item.id === viewId);
}
