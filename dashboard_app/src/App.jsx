import React, { useCallback, useEffect, useState } from 'react';
import { LayoutDashboard, Receipt, Settings, ChevronDown, ChevronRight, Euro, Edit2, Save, X, Calculator, Trash2, Menu, Sparkles, LogOut, Loader2, Wallet, PiggyBank, Image as ImageIcon, Upload, ArrowLeftRight } from 'lucide-react';
import { apiFetch } from './api';
import { useAuth } from './auth';
import Login from './Login';
import AcquisisciChiusure from './AcquisisciChiusure';
import AcquisisciChiusureAI from './AcquisisciChiusureAI';
import RepartiManager from './RepartiManager';
import Impostazioni from './Impostazioni';
import Ricevute from './Ricevute';
import GestioneUtenti from './GestioneUtenti';
import Versamenti from './Versamenti';
import Movimenti from './Movimenti';
import FondoCassa from './FondoCassa';
import OrdineGratta from './OrdineGratta';
import OrdineTabacchi from './OrdineTabacchi';
import StatisticheGiacenze from './StatisticheGiacenze';
import IncassiOggi from './IncassiOggi';
import CredenzialiPortali from './CredenzialiPortali';
import InstallPwa from './InstallPwa';
import WebPushSetup from './WebPushSetup';
import PushNotifyButton from './PushNotifyButton';
import PromemoriaDashboardCard from './PromemoriaDashboardCard';
import PromemoriaMovimentiDashboardCard from './PromemoriaMovimentiDashboardCard';
import RepartiTrendCharts from './RepartiTrendCharts';
import IncassatoDashboardSection from './IncassatoDashboardSection';
import UtileDashboardSection from './UtileDashboardSection';
import { calcolaUtile } from './utileUtils';
import DashboardBriefingCard from './DashboardBriefingCard';
import MyTabBrand from './MyTabBrand';
import { getVisibleNavItems, canAccessView } from './navConfig';
import { useLandscapeOnMobile } from './useLandscapeOnMobile';
import {
  calcDifferenza,
  calcItemSaldo,
  calcTotalsReparti,
  inferWithReports,
  roundMoney,
} from './closureCalc';
import './index.css';

function AppShell() {
  const { user, logout, switchCompany } = useAuth();

  const [closures, setClosures] = useState([]);
  const [versamenti, setVersamenti] = useState([]);
  const [movimentiCassa, setMovimentiCassa] = useState([]);
  const [saldoCassa, setSaldoCassa] = useState(null);
  const [fondoCassa, setFondoCassa] = useState(0);
  const [reparti, setReparti] = useState([]);
  const [loading, setLoading] = useState(true);
  const [expandedId, setExpandedId] = useState(null);

  const [editingId, setEditingId] = useState(null);
  const [editFormData, setEditFormData] = useState({});
  const [saving, setSaving] = useState(false);
  const [closuresFilter, setClosuresFilter] = useState('week');

  const isAdmin = user?.role === 'amministratore';
  const navItems = React.useMemo(
    () => getVisibleNavItems(user?.role, user?.sidebar_menu),
    [user],
  );
  const canSeeClosures = canAccessView(user?.role, user?.sidebar_menu, 'dashboard')
    || canAccessView(user?.role, user?.sidebar_menu, 'chiusure');
  const canEditClosures = isAdmin;
  const canAcquireAI = canAccessView(user?.role, user?.sidebar_menu, 'acquisisci-ai');

  const [currentView, setCurrentView] = useState('acquisisci-ai');

  const [isMobileMenuOpen, setIsMobileMenuOpen] = useState(false);
  const [versamentoEditId, setVersamentoEditId] = useState(null);
  const [movimentoEditId, setMovimentoEditId] = useState(null);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [settingsSection, setSettingsSection] = useState(isAdmin ? 'azienda' : 'generali');
  const [ricevuteOpen, setRicevuteOpen] = useState(false);
  const [ricevuteSection, setRicevuteSection] = useState('clienti');
  const [ordiniOpen, setOrdiniOpen] = useState(false);
  const [ordiniSection, setOrdiniSection] = useState('gratta');
  const [statisticheOpen, setStatisticheOpen] = useState(false);
  const [statisticheSection, setStatisticheSection] = useState('giacenze');

  const settingsSubsections = isAdmin
    ? [
        { id: 'azienda', label: 'Azienda e portale' },
        { id: 'credenziali', label: 'Credenziali portali' },
        { id: 'rettifiche', label: 'Rettifiche' },
        { id: 'reparti', label: 'Reparti' },
        { id: 'utenti', label: 'Utenti' },
        { id: 'parametri-posta', label: 'Parametri posta' },
        { id: 'generali', label: 'IA ed assistenti' },
      ]
    : [{ id: 'generali', label: 'IA ed assistenti' }];

  const ricevuteSubsections = [
    { id: 'clienti', label: 'Clienti' },
    { id: 'valori-bollati', label: 'Emissione ricevute' },
  ];

  const ordiniSubsections = [
    { id: 'gratta', label: 'Ordine Gratta e Vinci' },
    { id: 'tabacchi', label: 'Ordine Tabacchi' },
  ];

  const statisticheSubsections = [
    { id: 'giacenze', label: 'Giacenze' },
    { id: 'incassi', label: 'Incassi di oggi' },
  ];

  const fetchClosures = useCallback(() => {
    if (!canSeeClosures) return;
    apiFetch('/api/closures/list/')
      .then(res => res.json())
      .then(data => { if (data.status === 'success') setClosures(data.data); setLoading(false); })
      .catch(() => setLoading(false));
  }, [canSeeClosures]);

  useEffect(() => {
    if (!user || !navItems.length) return;
    if (currentView === 'ordine-gratta') {
      setOrdiniOpen(true);
      setCurrentView('ordini');
      return;
    }
    if (currentView === 'reparti' || currentView === 'utenti') {
      if (isAdmin) {
        setSettingsSection(currentView);
        setSettingsOpen(true);
        setCurrentView('impostazioni');
      } else {
        setCurrentView(navItems[0]?.id || 'acquisisci-ai');
      }
      return;
    }
    const ids = navItems.map(item => item.id);
    if (!ids.includes(currentView)) {
      setCurrentView(ids[0]);
    }
  }, [user, navItems, currentView, isAdmin]);

  useEffect(() => {
    if (!user) return;
    const params = new URLSearchParams(window.location.search);
    const view = params.get('view');
    if (!view) return;
    if (view === 'reparti' || view === 'utenti' || view === 'credenziali' || view === 'credenziali-portali') {
      if (isAdmin) {
        setSettingsSection(view === 'credenziali-portali' ? 'credenziali' : view);
        setSettingsOpen(true);
        setCurrentView('impostazioni');
      }
      window.history.replaceState({}, '', window.location.pathname);
      return;
    }
    if (canAccessView(user.role, user.sidebar_menu, view)) {
      setCurrentView(view);
      window.history.replaceState({}, '', window.location.pathname);
    }
  }, [user, isAdmin]);


  const fetchVersamenti = useCallback(() => {
    apiFetch('/api/versamenti/')
      .then(r => r.json())
      .then(d => {
        if (d.status === 'success') {
          setVersamenti(d.data);
          setSaldoCassa(d.saldo_cassa);
        }
      })
      .catch(() => {});
  }, []);

  const fetchMovimentiCassa = useCallback(() => {
    apiFetch('/api/movimenti-cassa/')
      .then(r => r.json())
      .then(d => {
        if (d.status === 'success') {
          setMovimentiCassa(d.data);
          setSaldoCassa(d.saldo_cassa);
        }
      })
      .catch(() => {});
  }, []);

  const fetchFondoCassa = useCallback(() => {
    apiFetch('/api/fondo-cassa/')
      .then(r => r.json())
      .then(d => { if (d.status === 'success') setFondoCassa(d.totale); })
      .catch(() => {});
  }, []);

  const fetchReparti = useCallback(() => {
    if (!isAdmin) return;
    apiFetch('/api/departments/')
      .then(r => r.json())
      .then(d => { if (d.status === 'success') setReparti(d.data || []); })
      .catch(() => {});
  }, [isAdmin]);

  const refreshDashboardData = useCallback(() => {
    fetchClosures();
    fetchVersamenti();
    fetchMovimentiCassa();
    fetchFondoCassa();
    fetchReparti();
  }, [fetchClosures, fetchVersamenti, fetchMovimentiCassa, fetchFondoCassa, fetchReparti]);

  useEffect(() => { refreshDashboardData(); }, [refreshDashboardData]);

  useEffect(() => {
    if (currentView === 'dashboard' && isAdmin) {
      fetchVersamenti();
      fetchMovimentiCassa();
    }
  }, [currentView, isAdmin, fetchVersamenti, fetchMovimentiCassa]);

  useEffect(() => {
    const closeMenuOnLandscape = () => {
      const isLandscapeCompact = window.matchMedia('(orientation: landscape) and (max-height: 560px)').matches
        || window.matchMedia('(max-width: 1100px) and (orientation: landscape)').matches;
      // In orizzontale su fold/phone il menu resta contratto; si riapre dal hamburger.
      if (isLandscapeCompact) setIsMobileMenuOpen(false);
    };
    closeMenuOnLandscape();
    window.addEventListener('resize', closeMenuOnLandscape);
    window.addEventListener('orientationchange', closeMenuOnLandscape);
    return () => {
      window.removeEventListener('resize', closeMenuOnLandscape);
      window.removeEventListener('orientationchange', closeMenuOnLandscape);
    };
  }, []);

  const totaleVersato = versamenti.reduce((acc, v) => acc + v.importo_versato, 0);
  const hasPromemoriaVersamenti = versamenti.some(v => v.ricorda_promemoria === true || v.ricorda_promemoria === 1);
  const hasPromemoriaMovimenti = movimentiCassa.some(m => m.ricorda_promemoria === true || m.ricorda_promemoria === 1);
  const movimentiCassaNet = movimentiCassa.reduce((acc, m) => {
    const imp = Number(m.importo) || 0;
    return acc + (m.tipo === 'USCITA' ? -imp : imp);
  }, 0);
  const totalContantiCalcolato =
    closures.reduce((acc, c) => acc + (c.summary.totale_cassetto || 0), 0) - totaleVersato + movimentiCassaNet;
  const totalContanti = saldoCassa ?? totalContantiCalcolato;
  const utileMese = calcolaUtile(
    closures,
    reparti,
    new Date().getFullYear(),
    new Date().getMonth(),
  ).utile;

  const isSameOrAfter = (date, start) => date.getTime() >= start.getTime();
  const currentMonthStart = () => {
    const now = new Date();
    return new Date(now.getFullYear(), now.getMonth(), 1);
  };
  const currentWeekStart = () => {
    const now = new Date();
    const day = now.getDay() || 7;
    const start = new Date(now.getFullYear(), now.getMonth(), now.getDate() - day + 1);
    start.setHours(0, 0, 0, 0);
    return start;
  };
  const threeMonthsStart = () => {
    const now = new Date();
    return new Date(now.getFullYear(), now.getMonth() - 2, 1);
  };
  const filteredClosures = closures.filter(closure => {
    if (closuresFilter === 'all') return true;
    const date = new Date(`${closure.date}T00:00:00`);
    if (Number.isNaN(date.getTime())) return true;
    if (closuresFilter === 'week') return isSameOrAfter(date, currentWeekStart());
    if (closuresFilter === 'month') return isSameOrAfter(date, currentMonthStart());
    if (closuresFilter === 'three') return isSameOrAfter(date, threeMonthsStart());
    return true;
  });

  const closuresTotals = filteredClosures.reduce((acc, closure) => {
    const s = closure.summary;
    acc.contanti += s.contanti || 0;
    acc.pag_pos += s.pag_pos || 0;
    acc.distrib += s.distrib || 0;
    acc.cassa_auto += s.cassa_auto || 0;
    acc.totale += s.totale || 0;
    acc.totale_cassetto += s.totale_cassetto || 0;
    acc.differenza += s.differenza || 0;
    return acc;
  }, { contanti: 0, pag_pos: 0, distrib: 0, cassa_auto: 0, totale: 0, totale_cassetto: 0, differenza: 0 });

  const toggleRow = (id) => { if (editingId) return; setExpandedId(expandedId === id ? null : id); };

  const handleEditClick = (closure) => {
    setEditingId(closure.id);
    const items = JSON.parse(JSON.stringify(closure.items));
    setEditFormData({
      ...closure.summary,
      items,
      deleted_item_ids: [],
      with_reports: inferWithReports(closure.summary, items),
    });
  };

  const handleCancelEdit = () => { setEditingId(null); setEditFormData({}); };

  const recalcEditSummary = (summary, items, withReports) => ({
    ...summary,
    differenza: calcDifferenza(summary, items, withReports),
  });

  const handleInputChange = (e) => {
    const { name, value } = e.target;
    if (name === 'differenza') return;
    setEditFormData(prev => {
      const parsed = parseFloat(value) || 0;
      const updated = { ...prev, [name]: parsed };
      let withReports = prev.with_reports;
      if (name === 'totale_cassetto' && parsed > 0) withReports = false;
      if (name === 'totale_cassetto' && parsed === 0 && prev.items?.length) {
        withReports = inferWithReports(updated, prev.items);
      }
      return {
        ...recalcEditSummary(updated, prev.items, withReports),
        with_reports: withReports,
      };
    });
  };

  const handleItemInputChange = (itemId, field, value) => {
    setEditFormData(prev => {
      const items = prev.items.map(item => {
        if (item.id !== itemId) return item;
        const next = {
          ...item,
          [field]: field === 'descrizione' ? value.toUpperCase() : (parseFloat(value) || 0),
        };
        if (field === 'uscite') next.uscite = Math.abs(next.uscite);
        if (field === 'entrate' || field === 'uscite') {
          next.saldo = calcItemSaldo(next);
        }
        return next;
      });
      return {
        ...recalcEditSummary(prev, items, prev.with_reports),
        items,
      };
    });
  };

  const handleRemoveItem = (itemId) => {
    setEditFormData(prev => {
      const item = prev.items.find(i => i.id === itemId);
      if (!item) return prev;

      const amount = Number(item.entrate || item.saldo || 0);
      const updated = {
        ...prev,
        contanti: roundMoney(Math.max(0, (prev.contanti || 0) - amount)),
        totale: roundMoney(Math.max(0, (prev.totale || 0) - amount)),
        totale_cassetto: roundMoney(Math.max(0, (prev.totale_cassetto || 0) - amount)),
        items: prev.items.filter(i => i.id !== itemId),
        deleted_item_ids: [...(prev.deleted_item_ids || []), itemId],
      };
      return {
        ...recalcEditSummary(updated, updated.items, updated.with_reports ?? prev.with_reports),
      };
    });
  };

  const handleSaveEdit = (id) => {
    const summary = recalcEditSummary(editFormData, editFormData.items, editFormData.with_reports);
    const body = {
      ...summary,
      with_reports: !!editFormData.with_reports,
      items: editFormData.items.map(item => ({
        ...item,
        uscite: Math.abs(Number(item.uscite) || 0),
        saldo: calcItemSaldo(item),
      })),
      deleted_item_ids: editFormData.deleted_item_ids || [],
    };
    setSaving(true);
    apiFetch(`/api/closures/update/${id}/`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    })
      .then(res => res.json())
      .then(data => {
        if (data.status === 'success') {
          if (typeof data.saldo_cassa === 'number') setSaldoCassa(data.saldo_cassa);
          refreshDashboardData();
          setEditingId(null);
        }
        else alert('Errore durante il salvataggio: ' + data.error);
      })
      .catch(() => alert('Errore di rete durante il salvataggio.'))
      .finally(() => setSaving(false));
  };

  const handleDelete = (id) => {
    if (!window.confirm("Sei sicuro di voler eliminare questa chiusura? L'operazione è irreversibile.")) return;
    apiFetch(`/api/closures/delete/${id}/`, { method: 'DELETE' })
      .then(res => res.json())
      .then(data => {
        if (data.status === 'success') { refreshDashboardData(); if (expandedId === id) setExpandedId(null); }
        else alert("Errore durante l'eliminazione: " + data.error);
      })
      .catch(() => alert("Errore di rete durante l'eliminazione."));
  };

  const handleUploadClosureImages = (closureId, fileList) => {
    if (!fileList?.length) return;
    const fd = new FormData();
    Array.from(fileList).forEach((file, index) => fd.append(`file${index}`, file));
    apiFetch(`/api/closures/${closureId}/images/upload/`, { method: 'POST', body: fd })
      .then(res => res.json())
      .then(data => {
        if (data.status === 'success') refreshDashboardData();
        else alert("Errore caricamento immagini: " + data.error);
      })
      .catch(() => alert("Errore di rete durante il caricamento immagini."));
  };

  const handleDeleteClosureImage = (imageId) => {
    if (!window.confirm("Eliminare questa immagine dall'incasso?")) return;
    apiFetch(`/api/closure-images/${imageId}/delete/`, { method: 'DELETE' })
      .then(res => res.json())
      .then(data => {
        if (data.status === 'success') refreshDashboardData();
        else alert("Errore eliminazione immagine: " + data.error);
      })
      .catch(() => alert("Errore di rete durante l'eliminazione immagine."));
  };

  const navigate = (view) => {
    setCurrentView(view);
    setIsMobileMenuOpen(false);
    if (view !== 'versamenti') setVersamentoEditId(null);
    if (view !== 'movimenti') setMovimentoEditId(null);
    if (view === 'dashboard' || view === 'chiusure') refreshDashboardData();
  };

  const openVersamentoEdit = (id) => {
    setVersamentoEditId(id);
    setMovimentoEditId(null);
    setCurrentView('versamenti');
    setIsMobileMenuOpen(false);
  };

  const openMovimentoEdit = (id) => {
    setMovimentoEditId(id);
    setVersamentoEditId(null);
    setCurrentView('movimenti');
    setIsMobileMenuOpen(false);
  };

  const goHome = () => {
    navigate(navItems[0]?.id || 'acquisisci-ai');
  };

  useLandscapeOnMobile(currentView === 'versamenti' || currentView === 'movimenti' || currentView === 'fondo-cassa');

  return (
    <div className="app-container">
      <div className={`sidebar-overlay ${isMobileMenuOpen ? 'show' : ''}`} onClick={() => setIsMobileMenuOpen(false)} />

      <aside className={`sidebar ${isMobileMenuOpen ? 'open' : ''}`}>
        <div className="sidebar-header">
          <MyTabBrand onClick={goHome} />
        </div>

        <nav className="nav-links">
          {navItems.map(item => {
            const Icon = item.icon;
            if (item.id === 'impostazioni') {
              const settingsActive = currentView === 'impostazioni';
              return (
                <div key={item.id} style={item.pushToBottom ? { marginTop: 'auto' } : undefined}>
                  <div
                    className={`nav-item ${settingsActive ? 'active' : ''}`}
                    onClick={() => setSettingsOpen(o => !o)}
                  >
                    <Icon size={20} /><span>{item.label}</span>
                    {settingsOpen
                      ? <ChevronDown size={16} style={{ marginLeft: 'auto' }} />
                      : <ChevronRight size={16} style={{ marginLeft: 'auto' }} />}
                  </div>
                  {settingsOpen && (
                    <div className="nav-subitems">
                      {settingsSubsections.map(sub => (
                        <div
                          key={sub.id}
                          className={`nav-item nav-subitem ${settingsActive && settingsSection === sub.id ? 'active' : ''}`}
                          onClick={() => { setSettingsSection(sub.id); setCurrentView('impostazioni'); setIsMobileMenuOpen(false); }}
                        >
                          <span>{sub.label}</span>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              );
            }
            if (item.id === 'ordini') {
              const ordiniActive = currentView === 'ordini';
              return (
                <div key={item.id}>
                  <div
                    className={`nav-item ${ordiniActive ? 'active' : ''}`}
                    onClick={() => setOrdiniOpen(o => !o)}
                  >
                    <Icon size={20} /><span>{item.label}</span>
                    {ordiniOpen
                      ? <ChevronDown size={16} style={{ marginLeft: 'auto' }} />
                      : <ChevronRight size={16} style={{ marginLeft: 'auto' }} />}
                  </div>
                  {ordiniOpen && (
                    <div className="nav-subitems">
                      {ordiniSubsections.map(sub => (
                        <div
                          key={sub.id}
                          className={`nav-item nav-subitem ${ordiniActive && ordiniSection === sub.id ? 'active' : ''}`}
                          onClick={() => {
                            setOrdiniSection(sub.id);
                            setCurrentView('ordini');
                            setIsMobileMenuOpen(false);
                          }}
                        >
                          <span>{sub.label}</span>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              );
            }
            if (item.id === 'statistiche') {
              const statisticheActive = currentView === 'statistiche';
              return (
                <div key={item.id}>
                  <div
                    className={`nav-item ${statisticheActive ? 'active' : ''}`}
                    onClick={() => setStatisticheOpen(o => !o)}
                  >
                    <Icon size={20} /><span>{item.label}</span>
                    {statisticheOpen
                      ? <ChevronDown size={16} style={{ marginLeft: 'auto' }} />
                      : <ChevronRight size={16} style={{ marginLeft: 'auto' }} />}
                  </div>
                  {statisticheOpen && (
                    <div className="nav-subitems">
                      {statisticheSubsections.map(sub => (
                        <div
                          key={sub.id}
                          className={`nav-item nav-subitem ${statisticheActive && statisticheSection === sub.id ? 'active' : ''}`}
                          onClick={() => {
                            setStatisticheSection(sub.id);
                            setCurrentView('statistiche');
                            setIsMobileMenuOpen(false);
                          }}
                        >
                          <span>{sub.label}</span>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              );
            }
            if (item.id === 'ricevute') {
              const ricevuteActive = currentView === 'ricevute';
              return (
                <div key={item.id}>
                  <div
                    className={`nav-item ${ricevuteActive ? 'active' : ''}`}
                    onClick={() => setRicevuteOpen(o => !o)}
                  >
                    <Icon size={20} /><span>{item.label}</span>
                    {ricevuteOpen
                      ? <ChevronDown size={16} style={{ marginLeft: 'auto' }} />
                      : <ChevronRight size={16} style={{ marginLeft: 'auto' }} />}
                  </div>
                  {ricevuteOpen && (
                    <div className="nav-subitems">
                      {ricevuteSubsections.map(sub => (
                        <div
                          key={sub.id}
                          className={`nav-item nav-subitem ${ricevuteActive && ricevuteSection === sub.id ? 'active' : ''}`}
                          onClick={() => {
                            setRicevuteSection(sub.id);
                            setCurrentView('ricevute');
                            setIsMobileMenuOpen(false);
                          }}
                        >
                          <span>{sub.label}</span>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              );
            }
            return (
              <div
                key={item.id}
                className={`nav-item ${currentView === item.id ? 'active' : ''}`}
                onClick={() => navigate(item.id)}
                style={item.pushToBottom ? { marginTop: 'auto' } : undefined}
              >
                <Icon size={20} /><span>{item.label}</span>
              </div>
            );
          })}
        </nav>

        {/* Footer sidebar: utente loggato + logout */}
        <div className="sidebar-footer">
          <div style={{ fontSize: '0.8rem', color: 'var(--text-muted)', marginBottom: '0.5rem' }}>
            Connesso come <strong style={{ color: 'var(--text-main)' }}>{user?.username}</strong>
          </div>
          {!isAdmin && user?.assigned_company && (
            <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)', marginBottom: '0.5rem' }}>
              Azienda: <strong style={{ color: 'var(--text-main)' }}>{user.assigned_company.denominazione}</strong>
            </div>
          )}
          {isAdmin && user?.can_switch_company && (user?.companies?.length ?? 0) > 0 && (
            <div style={{ marginBottom: '0.5rem' }}>
              <label style={{ display: 'block', fontSize: '0.72rem', color: 'var(--text-muted)', marginBottom: '0.25rem' }}>
                Azienda attiva
              </label>
              <select
                value={user.company?.id || ''}
                onChange={(e) => switchCompany(e.target.value)}
                style={{
                  width: '100%',
                  padding: '0.45rem 0.55rem',
                  background: 'var(--bg-elevated)',
                  border: '1px solid var(--border)',
                  color: 'white',
                  borderRadius: '6px',
                  fontSize: '0.82rem',
                }}
              >
                {user.companies.map(c => (
                  <option key={c.id} value={c.id}>{c.denominazione || `Azienda #${c.id}`}</option>
                ))}
              </select>
            </div>
          )}
          <PushNotifyButton />
          <button onClick={logout} style={{ display: 'flex', alignItems: 'center', gap: '0.4rem', width: '100%', padding: '0.5rem 0.6rem', background: 'transparent', border: '1px solid var(--border)', color: 'var(--text-muted)', borderRadius: '6px', cursor: 'pointer', fontSize: '0.85rem' }}>
            <LogOut size={15} /> Esci
          </button>
        </div>
      </aside>

      <main className="main-content">
        <div className="mobile-header">
          <button className="menu-button" onClick={() => setIsMobileMenuOpen(true)} aria-label="Apri menu">
            <Menu size={22} />
          </button>
          <MyTabBrand onClick={goHome} className="mytab-brand--mobile" />
        </div>

        {(currentView === 'versamenti' || currentView === 'movimenti') && (
          <div className="landscape-hint" role="status">
            Ruota il dispositivo in orizzontale per visualizzare meglio le tabelle.
          </div>
        )}

        <InstallPwa />

        <WebPushSetup enabled={Boolean(user)} />

        {currentView === 'acquisisci' ? (
          <AcquisisciChiusure onBack={() => { navigate('dashboard'); refreshDashboardData(); }} />
        ) : currentView === 'acquisisci-ai' ? (
          <AcquisisciChiusureAI onBack={() => { navigate(isAdmin ? 'dashboard' : 'acquisisci-ai'); refreshDashboardData(); }} />
        ) : currentView === 'impostazioni' ? (
          settingsSection === 'reparti' ? (
            <RepartiManager />
          ) : settingsSection === 'utenti' ? (
            <GestioneUtenti />
          ) : settingsSection === 'credenziali' ? (
            <CredenzialiPortali />
          ) : (
            <Impostazioni section={settingsSection} />
          )
        ) : currentView === 'ricevute' ? (
          <Ricevute section={ricevuteSection} />
        ) : currentView === 'versamenti' ? (
          <Versamenti
            initialEditId={versamentoEditId}
            onEditConsumed={() => setVersamentoEditId(null)}
            onDataChange={refreshDashboardData}
          />
        ) : currentView === 'movimenti' ? (
          <Movimenti
            initialEditId={movimentoEditId}
            onEditConsumed={() => setMovimentoEditId(null)}
            onDataChange={refreshDashboardData}
          />
        ) : currentView === 'fondo-cassa' ? (
          <FondoCassa />
        ) : currentView === 'ordini' ? (
          ordiniSection === 'tabacchi' ? <OrdineTabacchi /> : <OrdineGratta />
        ) : currentView === 'statistiche' ? (
          statisticheSection === 'incassi' ? <IncassiOggi /> : <StatisticheGiacenze />
        ) : (
          <>
            <h1>{currentView === 'chiusure' ? 'Chiusure Cassa' : 'Panoramica'}</h1>

            {currentView === 'dashboard' && (
              <div className="stats-grid">
                <div className="stat-card stat-card-shortcut" role="button" tabIndex={0} onClick={() => navigate('versamenti')} onKeyDown={(e) => e.key === 'Enter' && navigate('versamenti')}>
                  <div className="stat-title">Contanti in Cassa</div>
                  <div className={`stat-value ${totalContanti >= 0 ? 'success' : 'danger'}`}>€ {totalContanti.toFixed(2)}</div>
                </div>
                <div className="stat-card stat-card-shortcut" role="button" tabIndex={0} onClick={() => navigate('fondo-cassa')} onKeyDown={(e) => e.key === 'Enter' && navigate('fondo-cassa')}>
                  <div className="stat-title">Fondo Cassa</div>
                  <div className="stat-value" style={{ color: '#f59e0b' }}>€ {fondoCassa.toFixed(2)}</div>
                </div>
                <div className="stat-card">
                  <div className="stat-title">Utile mese</div>
                  <div className="stat-value success">€ {utileMese.toFixed(2)}</div>
                </div>
                {hasPromemoriaVersamenti ? (
                  <PromemoriaDashboardCard
                    versamenti={versamenti}
                    onSelect={openVersamentoEdit}
                  />
                ) : (
                  <div className="stat-card stat-card-shortcut" role="button" tabIndex={0} onClick={() => navigate('chiusure')} onKeyDown={(e) => e.key === 'Enter' && navigate('chiusure')}>
                    <div className="stat-title">Chiusure Ricevute</div>
                    <div className="stat-value">{closures.length}</div>
                  </div>
                )}
                {hasPromemoriaMovimenti && (
                  <PromemoriaMovimentiDashboardCard
                    movimenti={movimentiCassa}
                    onSelect={openMovimentoEdit}
                  />
                )}
              </div>
            )}

            {currentView === 'dashboard' && (
              <IncassatoDashboardSection closures={closures} />
            )}

            {currentView === 'dashboard' && (
              <UtileDashboardSection closures={closures} />
            )}

            {currentView === 'dashboard' && (
              <RepartiTrendCharts closures={closures} />
            )}

            {currentView === 'dashboard' && (
              <DashboardBriefingCard />
            )}

            {currentView === 'chiusure' && (
              <>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '1rem', flexWrap: 'wrap', marginBottom: '1rem' }}>
                  <p style={{ color: 'var(--text-muted)', fontSize: '0.9rem', margin: 0 }}>
                    {canEditClosures
                      ? 'Consulta e modifica le chiusure cassa registrate.'
                      : 'Consulta le chiusure cassa registrate.'}
                  </p>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '0.55rem', flexWrap: 'wrap' }}>
                    <label style={{ color: 'var(--text-muted)', fontSize: '0.8rem', fontWeight: 600 }}>Periodo</label>
                    <select
                      value={closuresFilter}
                      onChange={(e) => setClosuresFilter(e.target.value)}
                      style={{ padding: '0.55rem 0.75rem', background: 'var(--bg-card)', border: '1px solid var(--border)', color: 'var(--text-main)', borderRadius: '9px', fontSize: '0.9rem' }}
                    >
                      <option value="week">Settimana corrente</option>
                      <option value="month">Mese corrente</option>
                      <option value="three">Tre mesi</option>
                      <option value="all">Tutti</option>
                    </select>
                  </div>
                </div>

                <div className="table-container">
              {loading ? (
                <div style={{ padding: '2rem', textAlign: 'center', color: 'var(--text-muted)' }}>Caricamento dati in corso...</div>
              ) : filteredClosures.length === 0 ? (
                <div style={{ padding: '2rem', textAlign: 'center', color: 'var(--text-muted)' }}>Nessuna chiusura presente.</div>
              ) : (
                <div className="table-responsive-wrapper">
                  <table className="closures-table">
                    <thead>
                      <tr>
                        <th></th>
                        <th className="desktop-closure-col">Foto</th>
                        <th>Data</th>
                        <th className="desktop-closure-col">Contanti</th>
                        <th className="desktop-closure-col">POS</th>
                        <th className="desktop-closure-col">Distributore</th>
                        <th className="desktop-closure-col">Cassa automatica</th>
                        <th className="desktop-closure-col">Totale Generale</th>
                        <th className="mobile-closure-col">Totale cassetto</th>
                        <th>Differenza</th>
                        {canEditClosures && <th>Azioni</th>}
                      </tr>
                    </thead>
                    <tbody>
                      {filteredClosures.map(closure => (
                        <React.Fragment key={closure.id}>
                          <tr onClick={() => toggleRow(closure.id)} className={expandedId === closure.id ? 'expanded-row' : ''}>
                            <td style={{ width: '40px' }}>
                              {expandedId === closure.id ? <ChevronDown size={18} /> : <ChevronRight size={18} />}
                            </td>
                            <td className="desktop-closure-col" title={closure.image_count > 0 ? `${closure.image_count} immagini associate` : 'Nessuna immagine associata'}>
                              <ImageIcon size={17} color={closure.image_count > 0 ? 'var(--success)' : 'var(--text-subtle)'} />
                            </td>
                            <td>
                              {closure.date}
                              {closure.tabauno_verifiche && (
                                closure.tabauno_verifiche.pos_piu_contanti_ok === false
                                || closure.tabauno_verifiche.pagamenti_uguale_conto === false
                                || closure.tabauno_verifiche.chiusura_eseguita === false
                                || (closure.tabauno_verifiche.codici_sconosciuti || []).length > 0
                                || (closure.tabauno_verifiche.tipi_pagamento_sconosciuti || []).length > 0
                              ) && (
                                <span title={closure.tabauno_verifiche.messaggio || 'Controlli TabaUno non superati'} style={{ marginLeft: '0.35rem', color: 'var(--danger)', fontWeight: 700 }}>!</span>
                              )}
                            </td>
                            <td className="desktop-closure-col">€ {closure.summary.contanti.toFixed(2)}</td>
                            <td className="desktop-closure-col">€ {closure.summary.pag_pos.toFixed(2)}</td>
                            <td className="desktop-closure-col">€ {closure.summary.distrib.toFixed(2)}</td>
                            <td className="desktop-closure-col">€ {closure.summary.cassa_auto.toFixed(2)}</td>
                            <td className="desktop-closure-col" style={{ fontWeight: 'bold', color: 'var(--accent)' }}>€ {closure.summary.totale.toFixed(2)}</td>
                            <td className="mobile-closure-col" style={{ fontWeight: 700, color: 'var(--accent)' }}>€ {closure.summary.totale_cassetto.toFixed(2)}</td>
                            <td className="closure-highlight-col">
                              {(() => {
                                const diffVal = editingId === closure.id
                                  ? (editFormData.differenza ?? closure.summary.differenza)
                                  : closure.summary.differenza;
                                return (
                              <span className={`closure-chip ${diffVal > 0 ? 'closure-chip--positive' : diffVal < 0 ? 'closure-chip--negative' : 'closure-chip--neutral'}`}>
                                {diffVal >= 0 ? '+' : ''}€ {Number(diffVal).toFixed(2)}
                              </span>
                                );
                              })()}
                            </td>
                            {canEditClosures && (
                            <td>
                              <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
                                <button onClick={(e) => { e.stopPropagation(); setExpandedId(closure.id); handleEditClick(closure); }} title="Modifica"
                                  style={{ background: 'transparent', border: 'none', cursor: 'pointer', display: 'flex', alignItems: 'center' }}>
                                  <Edit2 size={16} color="var(--accent)" />
                                </button>
                                <button onClick={(e) => { e.stopPropagation(); handleDelete(closure.id); }} title="Elimina"
                                  style={{ background: 'transparent', border: 'none', cursor: 'pointer', display: 'flex', alignItems: 'center' }}>
                                  <Trash2 size={16} color="var(--danger)" />
                                </button>
                              </div>
                            </td>
                            )}
                          </tr>

                          {expandedId === closure.id && (
                            <tr>
                              <td colSpan={canEditClosures ? 11 : 10} style={{ padding: 0, borderBottom: 'none' }}>
                                <div className="expanded-content">
                                  <div className="summary-section" style={{ marginBottom: '2rem', padding: '1.25rem', background: 'var(--bg-card)', borderRadius: '14px', border: '1px solid var(--border)' }}>
                                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '1rem' }}>
                                      <h2 style={{ fontSize: '1rem', margin: 0, display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
                                        <Calculator size={16} color="var(--accent)" /> Riepilogo Totali
                                      </h2>
                                      {editingId === closure.id && (
                                        <div style={{ display: 'flex', gap: '0.5rem' }}>
                                          <button onClick={() => handleSaveEdit(closure.id)} disabled={saving}
                                            style={{ display: 'flex', alignItems: 'center', gap: '0.25rem', padding: '0.25rem 0.75rem', background: 'var(--success)', color: 'white', border: 'none', borderRadius: '4px', cursor: 'pointer' }}>
                                            <Save size={14} /> {saving ? 'Salvataggio...' : 'Salva'}
                                          </button>
                                          <button onClick={handleCancelEdit} disabled={saving}
                                            style={{ display: 'flex', alignItems: 'center', gap: '0.25rem', padding: '0.25rem 0.75rem', background: 'transparent', color: 'var(--text-muted)', border: '1px solid var(--border)', borderRadius: '4px', cursor: 'pointer' }}>
                                            <X size={14} /> Annulla
                                          </button>
                                        </div>
                                      )}
                                    </div>
                                    <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(150px, 1fr))', gap: '1rem' }}>
                                      {Object.entries(closure.summary).map(([key, value]) => {
                                        const label = key.replace(/_/g, ' ');
                                        const editVal = editingId === closure.id ? (editFormData[key] ?? value) : value;
                                        const isDiff = key === 'differenza';
                                        return (
                                          <div key={key}>
                                            <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)', textTransform: 'capitalize', marginBottom: '0.25rem' }}>
                                              {label}
                                            </div>
                                            {isDiff ? (
                                              <div style={{ fontWeight: '700', color: editVal > 0 ? 'var(--success)' : editVal < 0 ? 'var(--danger)' : 'var(--text-muted)' }}>
                                                {editVal >= 0 ? '+' : ''}€ {Number(editVal).toFixed(2)}
                                              </div>
                                            ) : editingId === closure.id ? (
                                              <input type="number" name={key} value={editFormData[key] === 0 ? '' : editFormData[key]} onChange={handleInputChange}
                                                style={{ width: '100%', padding: '0.25rem 0.5rem', background: 'var(--bg-card)', border: '1px solid var(--accent)', color: 'var(--text-main)', borderRadius: '4px' }}
                                                placeholder={value} />
                                            ) : (
                                              <div style={{ fontWeight: '600' }}>€ {value.toFixed(2)}</div>
                                            )}
                                          </div>
                                        );
                                      })}
                                    </div>
                                    {editingId === closure.id && (
                                      <p style={{ color: 'var(--text-muted)', fontSize: '0.75rem', margin: '0.75rem 0 0' }}>
                                        {editFormData.with_reports
                                          ? 'Differenza ricalcolata: Totale − somma saldi reparti'
                                          : 'Differenza ricalcolata: Totale scassettato − (Totale − Pag.Pos − Distrib. − Resi)'}
                                      </p>
                                    )}
                                  </div>

                                  <div style={{ marginBottom: '2rem', padding: '1.25rem', background: 'var(--bg-card)', borderRadius: '14px', border: '1px solid var(--border)' }}>
                                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '1rem', flexWrap: 'wrap', marginBottom: '1rem' }}>
                                      <h2 style={{ fontSize: '1rem', margin: 0, display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
                                        <ImageIcon size={16} color="var(--accent)" /> Immagini Incasso
                                      </h2>
                                      {canEditClosures && (
                                      <label style={{ display: 'flex', alignItems: 'center', gap: '0.35rem', padding: '0.45rem 0.75rem', background: 'rgba(79,141,247,0.12)', color: 'var(--accent)', border: '1px solid var(--accent)', borderRadius: '8px', cursor: 'pointer', fontSize: '0.85rem', fontWeight: 700 }}>
                                        <Upload size={15} /> Aggiungi foto
                                        <input
                                          type="file"
                                          accept="image/*"
                                          multiple
                                          onChange={(e) => { handleUploadClosureImages(closure.id, e.target.files); e.target.value = ''; }}
                                          style={{ display: 'none' }}
                                        />
                                      </label>
                                      )}
                                    </div>
                                    {closure.images?.length > 0 ? (
                                      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(120px, 1fr))', gap: '0.75rem' }}>
                                        {closure.images.map(image => (
                                          <div key={image.id} style={{ border: '1px solid var(--border)', borderRadius: '10px', overflow: 'hidden', background: 'var(--bg-dark)' }}>
                                            <a href={image.url} target="_blank" rel="noreferrer">
                                              <img src={image.url} alt="Foto incasso" style={{ width: '100%', height: '110px', objectFit: 'cover', display: 'block' }} />
                                            </a>
                                            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', padding: '0.45rem 0.55rem', fontSize: '0.75rem', color: 'var(--text-muted)' }}>
                                              <span>{image.source || 'foto'}</span>
                                              {canEditClosures && (
                                              <button onClick={() => handleDeleteClosureImage(image.id)} style={{ background: 'transparent', border: 'none', color: 'var(--danger)', cursor: 'pointer', padding: '0.15rem' }}>
                                                <Trash2 size={14} />
                                              </button>
                                              )}
                                            </div>
                                          </div>
                                        ))}
                                      </div>
                                    ) : (
                                      <div style={{ color: 'var(--text-muted)', fontSize: '0.9rem' }}>Nessuna immagine associata a questo incasso.</div>
                                    )}
                                  </div>

                                  <h2 style={{ fontSize: '1rem', marginBottom: '0.5rem', display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
                                    <Euro size={16} color="var(--accent)" /> Dettaglio Reparti
                                  </h2>
                                  <table className="inner-table">
                                    <thead>
                                      <tr>
                                        <th>Descrizione</th><th>Entrate</th><th>Uscite</th><th>Saldo</th>{editingId === closure.id && <th>Azioni</th>}
                                      </tr>
                                    </thead>
                                    <tbody>
                                      {(() => {
                                        const editItems = editingId === closure.id ? (editFormData.items || []) : closure.items;
                                        const repartiTotals = editingId === closure.id
                                          ? calcTotalsReparti(editItems)
                                          : calcTotalsReparti(closure.items);
                                        const rows = editingId === closure.id ? editItems : closure.items;
                                        return (
                                          <>
                                      {rows.length > 0 ? rows.map(item => {
                                        const editItem = editingId === closure.id ? item : item;
                                        const displayItem = editingId === closure.id ? editItem : item;
                                        const rowSaldo = editingId === closure.id ? calcItemSaldo(displayItem) : displayItem.saldo;
                                        return (
                                          <tr key={item.id} style={{ cursor: 'default' }}>
                                            <td>{editingId === closure.id ? <input type="text" value={displayItem?.descrizione || ''} onChange={(e) => handleItemInputChange(item.id, 'descrizione', e.target.value)} style={{ width: '100%', minWidth: '120px', padding: '0.25rem 0.5rem', background: 'var(--bg-card)', border: '1px solid var(--accent)', color: 'var(--text-main)', borderRadius: '4px' }} /> : item.descrizione}</td>
                                            <td>{editingId === closure.id ? <input type="number" value={displayItem?.entrate === 0 ? '' : displayItem?.entrate} onChange={(e) => handleItemInputChange(item.id, 'entrate', e.target.value)} style={{ width: '80px', padding: '0.25rem 0.5rem', background: 'var(--bg-card)', border: '1px solid var(--accent)', color: 'var(--text-main)', borderRadius: '4px' }} /> : <span style={{ color: item.entrate > 0 ? 'var(--success)' : 'inherit' }}>€ {item.entrate.toFixed(2)}</span>}</td>
                                            <td>{editingId === closure.id ? <input type="number" value={displayItem?.uscite === 0 ? '' : displayItem?.uscite} onChange={(e) => handleItemInputChange(item.id, 'uscite', e.target.value)} style={{ width: '80px', padding: '0.25rem 0.5rem', background: 'var(--bg-card)', border: '1px solid var(--accent)', color: 'var(--text-main)', borderRadius: '4px' }} /> : <span style={{ color: item.uscite > 0 ? 'var(--danger)' : 'inherit' }}>€ {item.uscite.toFixed(2)}</span>}</td>
                                            <td>
                                              {editingId === closure.id ? (
                                                <span style={{
                                                  display: 'inline-block',
                                                  minWidth: '80px',
                                                  padding: '0.25rem 0.5rem',
                                                  fontWeight: 600,
                                                  color: rowSaldo > 0 ? 'var(--success)' : rowSaldo < 0 ? 'var(--danger)' : 'var(--text-muted)',
                                                }}>
                                                  {rowSaldo.toFixed(2)}
                                                </span>
                                              ) : (
                                                <span style={{
                                                  color: item.saldo > 0 ? 'var(--success)' : item.saldo < 0 ? 'var(--danger)' : 'inherit',
                                                  fontWeight: item.saldo < 0 ? 600 : undefined,
                                                }}>
                                                  € {item.saldo.toFixed(2)}
                                                </span>
                                              )}
                                            </td>
                                            {editingId === closure.id && (
                                              <td>
                                                <button
                                                  onClick={() => handleRemoveItem(item.id)}
                                                  title="Elimina incasso"
                                                  style={{ background: 'transparent', border: 'none', color: 'var(--danger)', cursor: 'pointer', padding: '0.25rem' }}
                                                >
                                                  <Trash2 size={15} />
                                                </button>
                                              </td>
                                            )}
                                          </tr>
                                        );
                                      }) : (
                                        <tr><td colSpan={editingId === closure.id ? 5 : 4} style={{ textAlign: 'center' }}>Nessuna voce trovata</td></tr>
                                      )}
                                      {rows.length > 0 && editingId === closure.id && (
                                        <tr className="acq-total-row">
                                          <td>Totale</td>
                                          <td>
                                            <span className={repartiTotals.entrate > 0 ? 'success' : ''}>
                                              {repartiTotals.entrate.toFixed(2)}
                                            </span>
                                          </td>
                                          <td>
                                            <span className={repartiTotals.uscite > 0 ? 'danger' : ''}>
                                              {repartiTotals.uscite.toFixed(2)}
                                            </span>
                                          </td>
                                          <td>
                                            <span className={repartiTotals.saldo > 0 ? 'success' : repartiTotals.saldo < 0 ? 'danger' : ''}>
                                              {repartiTotals.saldo.toFixed(2)}
                                            </span>
                                          </td>
                                          <td></td>
                                        </tr>
                                      )}
                                          </>
                                        );
                                      })()}
                                    </tbody>
                                  </table>
                                </div>
                              </td>
                            </tr>
                          )}
                        </React.Fragment>
                      ))}
                    </tbody>
                    <tfoot>
                      <tr className="closures-total-row">
                        <td></td>
                        <td className="desktop-closure-col"></td>
                        <td style={{ fontWeight: 700 }}>Totali ({filteredClosures.length})</td>
                        <td className="desktop-closure-col" style={{ fontWeight: 700 }}>€ {closuresTotals.contanti.toFixed(2)}</td>
                        <td className="desktop-closure-col" style={{ fontWeight: 700 }}>€ {closuresTotals.pag_pos.toFixed(2)}</td>
                        <td className="desktop-closure-col" style={{ fontWeight: 700 }}>€ {closuresTotals.distrib.toFixed(2)}</td>
                        <td className="desktop-closure-col" style={{ fontWeight: 700 }}>€ {closuresTotals.cassa_auto.toFixed(2)}</td>
                        <td className="desktop-closure-col" style={{ fontWeight: 700, color: 'var(--accent)' }}>€ {closuresTotals.totale.toFixed(2)}</td>
                        <td className="mobile-closure-col" style={{ fontWeight: 700, color: 'var(--accent)' }}>€ {closuresTotals.totale_cassetto.toFixed(2)}</td>
                        <td className="closure-highlight-col">
                          <span className={`closure-chip ${closuresTotals.differenza > 0 ? 'closure-chip--positive' : closuresTotals.differenza < 0 ? 'closure-chip--negative' : 'closure-chip--neutral'}`}>
                            {closuresTotals.differenza >= 0 ? '+' : ''}€ {closuresTotals.differenza.toFixed(2)}
                          </span>
                        </td>
                        {canEditClosures && <td></td>}
                      </tr>
                    </tfoot>
                  </table>
                </div>
              )}
                </div>
              </>
            )}
          </>
        )}
      </main>
    </div>
  );
}

export default function App() {
  const { user } = useAuth();

  if (user === undefined) {
    return (
      <div style={{ minHeight: '100vh', background: 'var(--bg-dark)', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
        <Loader2 size={36} className="spin" color="var(--accent)" />
      </div>
    );
  }

  if (user === null) return <Login />;

  return <AppShell />;
}

