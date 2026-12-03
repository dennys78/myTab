import { useState, useEffect } from 'react';
import { Save, Loader2, CheckCircle, AlertCircle, Eye, EyeOff, Zap, Wallet, PiggyBank, Send, RotateCcw, Trash2, Building2, Plus, Pencil, Mail, Wifi } from 'lucide-react';
import { apiFetch } from './api';
import { useAuth } from './auth';
import PushNotificheCard from './PushNotificheCard';

export default function Impostazioni({ section = 'generali' }) {
  const { user } = useAuth();
  const isAdmin = user?.role === 'amministratore';
  const showAzienda = section === 'azienda';
  const showRettifiche = section === 'rettifiche';
  const showParametriPosta = section === 'parametri-posta';
  const showGenerali = section === 'generali';

  const sectionTitle = showAzienda
    ? 'Azienda e portale'
    : showRettifiche
      ? 'Rettifiche'
      : showParametriPosta
        ? 'Parametri posta'
        : 'IA ed assistenti';
  const sectionHint = showAzienda
    ? 'Ragione sociale, acquisizione automatica Lotto/Premi dal portale, archivi e cancellazione dati.'
    : showRettifiche
      ? 'Allinea i valori di cassa alla situazione reale del punto vendita.'
      : showParametriPosta
        ? 'Registra indirizzo email mittente e parametri SMTP direttamente nella webapp.'
      : isAdmin
        ? 'Configura modelli IA, chiavi API e assistente Telegram.'
        : 'Consulta il modello IA impostato dall’amministratore per l’acquisizione chiusure.';
  const [groqKey, setGroqKey] = useState('');
  const [keyConfigured, setKeyConfigured] = useState(false);
  const [showKey, setShowKey] = useState(false);
  const [geminiKey, setGeminiKey] = useState('');
  const [geminiConfigured, setGeminiConfigured] = useState(false);
  const [showGeminiKey, setShowGeminiKey] = useState(false);
  const [aiProvider, setAiProvider] = useState('groq');
  const [telegramToken, setTelegramToken] = useState('');
  const [telegramConfigured, setTelegramConfigured] = useState(false);
  const [showTelegramToken, setShowTelegramToken] = useState(false);
  const [savingTelegram, setSavingTelegram] = useState(false);
  const [telegramSaved, setTelegramSaved] = useState(false);
  const [resettingTelegram, setResettingTelegram] = useState(false);
  const [telegramResetResult, setTelegramResetResult] = useState(null);
  const [restartingTelegramBot, setRestartingTelegramBot] = useState(false);
  const [telegramBotRestarted, setTelegramBotRestarted] = useState(false);
  const [smtpHost, setSmtpHost] = useState('');
  const [smtpPort, setSmtpPort] = useState('587');
  const [smtpUsername, setSmtpUsername] = useState('');
  const [smtpPassword, setSmtpPassword] = useState('');
  const [smtpPasswordConfigured, setSmtpPasswordConfigured] = useState(false);
  const [smtpFromEmail, setSmtpFromEmail] = useState('');
  const [smtpUseTls, setSmtpUseTls] = useState(true);
  const [smtpUseSsl, setSmtpUseSsl] = useState(false);
  const [savingSmtp, setSavingSmtp] = useState(false);
  const [smtpSaved, setSmtpSaved] = useState(false);
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const [savingUserModel, setSavingUserModel] = useState(false);
  const [userModelSaved, setUserModelSaved] = useState(false);
  const [tabaunoToken, setTabaunoToken] = useState('');
  const [savingTabaunoToken, setSavingTabaunoToken] = useState(false);
  const [tabaunoAgentOnline, setTabaunoAgentOnline] = useState(null);
  const [restartingTabaunoAgent, setRestartingTabaunoAgent] = useState(false);
  const [tabaunoRestartMsg, setTabaunoRestartMsg] = useState(null);
  const [error, setError] = useState(null);
  const [saldoCassa, setSaldoCassa] = useState('');
  const [fondoCassa, setFondoCassa] = useState('');
  const [ricevuteCounter, setRicevuteCounter] = useState('0');
  const [savingBalances, setSavingBalances] = useState(false);
  const [balancesSaved, setBalancesSaved] = useState(false);
  const [savingRicevuteCounter, setSavingRicevuteCounter] = useState(false);
  const [ricevuteCounterSaved, setRicevuteCounterSaved] = useState(false);
  const [imagePurgeScope, setImagePurgeScope] = useState('month');
  const [imagePurgeMonth, setImagePurgeMonth] = useState(() => new Date().toISOString().slice(0, 7));
  const [purgingImages, setPurgingImages] = useState(false);
  const [imagePurgeResult, setImagePurgeResult] = useState(null);
  const [purgingCompanyData, setPurgingCompanyData] = useState(false);
  const [companyPurgeResult, setCompanyPurgeResult] = useState(null);

  const [denominazione, setDenominazione] = useState('');
  const [indirizzo, setIndirizzo] = useState('');
  const [piva, setPiva] = useState('');
  const [aiAcquisitionFileMode, setAiAcquisitionFileMode] = useState('five_files');
  const [portaleAutoSuChiusura, setPortaleAutoSuChiusura] = useState(false);
  const [companies, setCompanies] = useState([]);
  const [activeCompanyId, setActiveCompanyId] = useState(null);
  const [selectedCompanyId, setSelectedCompanyId] = useState(null);
  const [companyMode, setCompanyMode] = useState(null); // null | 'new' | 'edit'
  const [savingCompany, setSavingCompany] = useState(false);
  const [companySaved, setCompanySaved] = useState(false);
  const [savingAcquisitionMode, setSavingAcquisitionMode] = useState(false);
  const [acquisitionModeSaved, setAcquisitionModeSaved] = useState(false);

  const loadCompanyIntoForm = (company) => {
    if (!company) {
      setDenominazione('');
      setIndirizzo('');
      setPiva('');
      setAiAcquisitionFileMode('five_files');
      setPortaleAutoSuChiusura(false);
      return;
    }
    setDenominazione(company.denominazione || '');
    setIndirizzo(company.indirizzo || '');
    setPiva(company.piva || '');
    setAiAcquisitionFileMode(company.ai_acquisition_file_mode || 'five_files');
    setPortaleAutoSuChiusura(Boolean(company.portale_auto_su_chiusura));
  };

  const applyCompaniesFromSettings = (data) => {
    const list = data.companies || [];
    setCompanies(list);
    setActiveCompanyId(data.active_company_id || null);
    const activeId = data.active_company_id;
    const active = list.find(c => c.id === activeId) || list[0];
    if (active) {
      setSelectedCompanyId(active.id);
      loadCompanyIntoForm(active);
    }
  };

  const formEditable = companyMode === 'new' || companyMode === 'edit';
  const activeCompanyName = companies.find(c => c.id === activeCompanyId)?.denominazione || 'Azienda attiva';

  useEffect(() => {
    apiFetch('/api/acquisition/ai-provider/')
      .then(r => r.json())
      .then(d => {
        if (d.status === 'success') {
          setAiProvider(d.data.provider || 'groq');
          setKeyConfigured(d.data.groq_configured);
          setGeminiConfigured(d.data.gemini_configured);
        }
      })
      .catch(() => {});

    if (!isAdmin) return;

    apiFetch('/api/settings/')
      .then(r => r.json())
      .then(d => {
        if (d.status === 'success') {
          setTelegramConfigured(d.data.telegram_token_configured);
          setSmtpHost(d.data.smtp_host || '');
          setSmtpPort(String(d.data.smtp_port || '587'));
          setSmtpUsername(d.data.smtp_username || '');
          setSmtpFromEmail(d.data.smtp_from_email || '');
          setSmtpUseTls(Boolean(d.data.smtp_use_tls ?? true));
          setSmtpUseSsl(Boolean(d.data.smtp_use_ssl ?? false));
          setSmtpPasswordConfigured(Boolean(d.data.smtp_password_configured));
          setSaldoCassa(Number(d.data.saldo_cassa ?? 0).toFixed(2));
          setFondoCassa(Number(d.data.fondo_cassa ?? 0).toFixed(2));
          setRicevuteCounter(String(Math.max(0, Number(d.data.ricevute_progressive_counter ?? 0) || 0)));
          applyCompaniesFromSettings(d.data);
        }
      })
      .catch(() => {});
  }, [isAdmin]);

  const handleSelectCompany = (company) => {
    setSelectedCompanyId(company.id);
    loadCompanyIntoForm(company);
    setCompanyMode(null);
    setCompanySaved(false);
  };

  const handleNuovoCompany = () => {
    setCompanyMode('new');
    setSelectedCompanyId(null);
    loadCompanyIntoForm(null);
    setCompanySaved(false);
    setError(null);
  };

  const handleModificaCompany = () => {
    if (!selectedCompanyId) return;
    setCompanyMode('edit');
    setCompanySaved(false);
    setError(null);
  };

  const handleSalvaCompany = () => {
    if (!denominazione.trim()) {
      setError('La denominazione aziendale è obbligatoria.');
      return;
    }
    setSavingCompany(true);
    setError(null);
    setCompanySaved(false);

    const payload = {
      denominazione: denominazione.trim(),
      indirizzo: indirizzo.trim(),
      piva: piva.trim(),
      ai_acquisition_file_mode: aiAcquisitionFileMode,
      portale_auto_su_chiusura: portaleAutoSuChiusura,
    };

    const url = companyMode === 'new'
      ? '/api/companies/create/'
      : `/api/companies/${selectedCompanyId}/update/`;

    const wasNew = companyMode === 'new';

    apiFetch(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    })
      .then(r => r.json())
      .then(d => {
        if (d.status === 'success') {
          setCompanies(d.companies || []);
          setActiveCompanyId(d.active_company_id ?? activeCompanyId);
          const saved = d.data;
          setSelectedCompanyId(saved.id);
          loadCompanyIntoForm(saved);
          setCompanyMode(null);
          setCompanySaved(true);
          setTimeout(() => setCompanySaved(false), 3000);
          if (wasNew) {
            window.location.reload();
          }
        } else {
          setError(d.error || 'Errore salvataggio dati azienda.');
        }
      })
      .catch(() => setError('Errore di rete.'))
      .finally(() => setSavingCompany(false));
  };

  const handleSaveAcquisitionMode = () => {
    if (!selectedCompanyId || companyMode === 'new') return;
    setSavingAcquisitionMode(true);
    setError(null);
    setAcquisitionModeSaved(false);

    apiFetch(`/api/companies/${selectedCompanyId}/update/`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        denominazione: denominazione.trim(),
        indirizzo: indirizzo.trim(),
        piva: piva.trim(),
        ai_acquisition_file_mode: aiAcquisitionFileMode,
        portale_auto_su_chiusura: portaleAutoSuChiusura,
      }),
    })
      .then(r => r.json())
      .then(d => {
        if (d.status === 'success') {
          setCompanies(d.companies || []);
          loadCompanyIntoForm(d.data);
          setAcquisitionModeSaved(true);
          setTimeout(() => setAcquisitionModeSaved(false), 3000);
        } else {
          setError(d.error || 'Errore salvataggio protocollo acquisizione.');
        }
      })
      .catch(() => setError('Errore di rete.'))
      .finally(() => setSavingAcquisitionMode(false));
  };

  const handleAttivaCompany = (companyId) => {
    if (!companyId || Number(companyId) === Number(activeCompanyId)) return;
    setError(null);
    apiFetch('/api/companies/switch/', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ company_id: Number(companyId) }),
    })
      .then(r => r.json())
      .then(d => {
        if (d.status === 'success') {
          window.location.reload();
        } else {
          setError(d.error || 'Errore cambio azienda.');
        }
      })
      .catch(() => setError('Errore di rete.'));
  };

  const handleSaveCompanyModel = () => {
    if (!isAdmin) return;
    if (aiProvider === 'gemini' && !geminiConfigured) {
      setError('Salva prima la chiave API Gemini nella sezione «Chiavi API IA».');
      return;
    }
    if (aiProvider === 'groq' && !keyConfigured) {
      setError('Salva prima la chiave API Groq nella sezione «Chiavi API IA».');
      return;
    }
    setSavingUserModel(true);
    setError(null);
    setUserModelSaved(false);

    apiFetch('/api/acquisition/ai-provider/', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ ai_acquisition_provider: aiProvider }),
    })
      .then(r => r.json())
      .then(d => {
        if (d.status === 'success') {
          setAiProvider(d.data.provider || aiProvider);
          setKeyConfigured(d.data.groq_configured);
          setGeminiConfigured(d.data.gemini_configured);
          setUserModelSaved(true);
          setTimeout(() => setUserModelSaved(false), 3000);
        } else {
          setError(d.error || 'Errore durante il salvataggio del modello.');
        }
      })
      .catch(() => setError('Errore di rete.'))
      .finally(() => setSavingUserModel(false));
  };

  const regenerateTabaunoToken = () => {
    setSavingTabaunoToken(true);
    setError(null);
    apiFetch('/api/tabauno/agent/token/', { method: 'POST' })
      .then(r => r.json())
      .then(d => {
        if (d.status === 'success' && d.token) setTabaunoToken(d.token);
        else setError(d.error || 'Impossibile generare il token.');
      })
      .catch(() => setError('Errore di rete.'))
      .finally(() => setSavingTabaunoToken(false));
  };

  useEffect(() => {
    if (!showGenerali || !isAdmin) return undefined;
    let cancelled = false;
    const poll = () => {
      apiFetch('/api/tabauno/status/')
        .then(r => r.json())
        .then(d => {
          if (!cancelled && d.status === 'success') setTabaunoAgentOnline(!!d.agent_online);
        })
        .catch(() => {});
    };
    poll();
    const id = setInterval(poll, 15000);
    return () => {
      cancelled = true;
      clearInterval(id);
    };
  }, [showGenerali, isAdmin]);

  const restartTabaunoAgent = async () => {
    if (!window.confirm('Riavviare il servizio TabaUnoAgent sul PC negozio dell’azienda attiva?')) return;
    setRestartingTabaunoAgent(true);
    setTabaunoRestartMsg(null);
    setError(null);
    try {
      const res = await apiFetch('/api/tabauno/agent/restart/', { method: 'POST' });
      const data = await res.json();
      if (!data.id) {
        throw new Error(data.error || 'Impossibile accodare il riavvio.');
      }
      const wasOnline = !!data.agent_online;
      setTabaunoAgentOnline(wasOnline);
      if (!wasOnline) {
        setTabaunoRestartMsg('Riavvio in coda: riparte quando l’agente torna online.');
      }
      const deadline = Date.now() + 60000;
      let final = data;
      while (
        Date.now() < deadline
        && final.status !== 'done'
        && final.status !== 'error'
        && final.status !== 'expired'
      ) {
        await new Promise(r => setTimeout(r, 1500));
        const pollRes = await apiFetch(`/api/tabauno/requests/${data.id}/`);
        final = await pollRes.json();
        if (final.agent_online !== undefined) setTabaunoAgentOnline(!!final.agent_online);
      }
      if (final.status === 'done') {
        setTabaunoRestartMsg('Riavvio confermato sul PC negozio.');
      } else if (final.status === 'error') {
        throw new Error(final.error || 'Riavvio fallito sul PC negozio.');
      } else if (final.status === 'expired') {
        throw new Error('Richiesta scaduta: l’agente non ha risposto in tempo.');
      } else if (!wasOnline && (final.status === 'pending' || final.status === 'processing')) {
        setTabaunoRestartMsg('Riavvio in coda: riparte quando l’agente torna online.');
      } else {
        throw new Error('Timeout: l’agente non ha confermato il riavvio entro 60 secondi.');
      }
    } catch (err) {
      setError(err.message || 'Errore di rete.');
      setTabaunoRestartMsg(null);
    } finally {
      setRestartingTabaunoAgent(false);
    }
  };

  const handleSaveApiKeys = () => {
    if (!isAdmin) return;
    setSaving(true);
    setError(null);
    setSaved(false);

    const payload = {};
    if (groqKey.trim()) payload.groq_api_key = groqKey.trim();
    if (geminiKey.trim()) payload.gemini_api_key = geminiKey.trim();
    if (!Object.keys(payload).length) {
      setError('Inserisci almeno una chiave API da salvare.');
      setSaving(false);
      return;
    }

    apiFetch('/api/settings/save/', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    })
      .then(r => r.json())
      .then(d => {
        if (d.status === 'success') {
          setSaved(true);
          const savedGemini = Boolean(geminiKey.trim());
          const savedGroq = Boolean(groqKey.trim());
          if (savedGroq) setKeyConfigured(true);
          if (savedGemini) setGeminiConfigured(true);
          setGroqKey('');
          setGeminiKey('');
          setTimeout(() => setSaved(false), 3000);
          // Allinea stato provider dopo salvataggio chiavi (non forza Gemini)
          return apiFetch('/api/acquisition/ai-provider/').then(r => r.json()).then((prov) => {
            if (prov.status === 'success') {
              setKeyConfigured(prov.data.groq_configured);
              setGeminiConfigured(prov.data.gemini_configured);
              setAiProvider(prov.data.provider || aiProvider);
            }
          });
        }
        setError(d.error || 'Errore durante il salvataggio.');
      })
      .catch(() => setError('Errore di rete.'))
      .finally(() => setSaving(false));
  };

  const handleSaveTelegram = () => {
    if (!telegramToken.trim()) return;
    setSavingTelegram(true);
    setError(null);
    setTelegramSaved(false);

    apiFetch('/api/settings/save/', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ telegram_bot_token: telegramToken.trim() }),
    })
      .then(r => r.json())
      .then(d => {
        if (d.status === 'success') {
          setTelegramSaved(true);
          setTelegramConfigured(true);
          setTelegramToken('');
          setTimeout(() => setTelegramSaved(false), 3000);
        } else {
          setError(d.error || 'Errore durante il salvataggio del token Telegram.');
        }
      })
      .catch(() => setError('Errore di rete.'))
      .finally(() => setSavingTelegram(false));
  };

  const handleSaveSmtp = () => {
    if (!smtpHost.trim() || !smtpUsername.trim() || !smtpFromEmail.trim()) {
      setError('Compila host SMTP, username e mittente.');
      return;
    }
    setSavingSmtp(true);
    setError(null);
    setSmtpSaved(false);

    const payload = {
      smtp_host: smtpHost.trim(),
      smtp_port: String(smtpPort || '587').trim(),
      smtp_username: smtpUsername.trim(),
      smtp_from_email: smtpFromEmail.trim(),
      smtp_use_tls: smtpUseTls,
      smtp_use_ssl: smtpUseSsl,
    };
    if (smtpPassword.trim()) payload.smtp_password = smtpPassword.trim();

    apiFetch('/api/settings/save/', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    })
      .then(r => r.json())
      .then(d => {
        if (d.status === 'success') {
          setSmtpHost(d.data.smtp_host || payload.smtp_host);
          setSmtpPort(String(d.data.smtp_port || payload.smtp_port));
          setSmtpUsername(d.data.smtp_username || payload.smtp_username);
          setSmtpFromEmail(d.data.smtp_from_email || payload.smtp_from_email);
          setSmtpUseTls(Boolean(d.data.smtp_use_tls ?? payload.smtp_use_tls));
          setSmtpUseSsl(Boolean(d.data.smtp_use_ssl ?? payload.smtp_use_ssl));
          setSmtpPassword('');
          setSmtpPasswordConfigured(Boolean(d.data.smtp_password_configured || smtpPassword.trim()));
          setSmtpSaved(true);
          setTimeout(() => setSmtpSaved(false), 3000);
        } else {
          setError(d.error || 'Errore durante il salvataggio SMTP.');
        }
      })
      .catch(() => setError('Errore di rete.'))
      .finally(() => setSavingSmtp(false));
  };

  const handleResetTelegramSessions = () => {
    setResettingTelegram(true);
    setTelegramResetResult(null);
    setError(null);

    apiFetch('/api/settings/telegram/reset-sessions/', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({}),
    })
      .then(r => r.json())
      .then(d => {
        if (d.status === 'success') {
          setTelegramResetResult(d.data);
          setTimeout(() => setTelegramResetResult(null), 6000);
        } else {
          setError(d.error || 'Errore durante il reset delle sessioni Telegram.');
        }
      })
      .catch(() => setError('Errore di rete.'))
      .finally(() => setResettingTelegram(false));
  };

  const handleRestartTelegramBot = () => {
    setRestartingTelegramBot(true);
    setTelegramBotRestarted(false);
    setError(null);

    apiFetch('/api/settings/telegram/restart-bot/', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({}),
    })
      .then(r => r.json())
      .then(d => {
        if (d.status === 'success') {
          setTelegramBotRestarted(true);
          setTimeout(() => setTelegramBotRestarted(false), 6000);
        } else {
          setError(d.error || 'Errore durante il riavvio del bot Telegram.');
        }
      })
      .catch(() => setError('Errore di rete.'))
      .finally(() => setRestartingTelegramBot(false));
  };

  const handleSaveBalances = () => {
    setSavingBalances(true);
    setError(null);
    setBalancesSaved(false);

    apiFetch('/api/settings/save/', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        saldo_cassa: parseFloat(saldoCassa) || 0,
        fondo_cassa: parseFloat(fondoCassa) || 0,
      }),
    })
      .then(r => r.json())
      .then(d => {
        if (d.status === 'success') {
          setSaldoCassa(Number(d.data.saldo_cassa ?? 0).toFixed(2));
          setFondoCassa(Number(d.data.fondo_cassa ?? 0).toFixed(2));
          setBalancesSaved(true);
          setTimeout(() => setBalancesSaved(false), 3000);
        } else {
          setError(d.error || 'Errore durante il salvataggio dei valori.');
        }
      })
      .catch(() => setError('Errore di rete.'))
      .finally(() => setSavingBalances(false));
  };

  const handleSaveRicevuteCounter = () => {
    const next = Number.parseInt(ricevuteCounter, 10);
    if (!Number.isFinite(next) || next < 0) {
      setError('Il contatore ricevute deve essere un numero intero maggiore o uguale a 0.');
      return;
    }
    setSavingRicevuteCounter(true);
    setError(null);
    setRicevuteCounterSaved(false);

    apiFetch('/api/settings/save/', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ ricevute_progressive_counter: next }),
    })
      .then(r => r.json())
      .then(d => {
        if (d.status === 'success') {
          setRicevuteCounter(String(Math.max(0, Number(d.data.ricevute_progressive_counter ?? next) || 0)));
          setRicevuteCounterSaved(true);
          setTimeout(() => setRicevuteCounterSaved(false), 3000);
        } else {
          setError(d.error || 'Errore durante il salvataggio del contatore ricevute.');
        }
      })
      .catch(() => setError('Errore di rete.'))
      .finally(() => setSavingRicevuteCounter(false));
  };

  const handleResetRicevuteCounter = () => {
    setRicevuteCounter('0');
    setRicevuteCounterSaved(false);
  };

  const handlePurgeImages = () => {
    const label = imagePurgeScope === 'all' ? 'tutte le immagini archiviate' : `le immagini del mese ${imagePurgeMonth}`;
    if (!window.confirm(`Eliminare ${label}? L'operazione non è reversibile.`)) return;
    setPurgingImages(true);
    setImagePurgeResult(null);
    setError(null);

    apiFetch('/api/settings/images/purge/', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ scope: imagePurgeScope, month: imagePurgeMonth }),
    })
      .then(r => r.json())
      .then(d => {
        if (d.status === 'success') {
          setImagePurgeResult(d.data);
          setTimeout(() => setImagePurgeResult(null), 8000);
        } else {
          setError(d.error || 'Errore durante eliminazione immagini.');
        }
      })
      .catch(() => setError('Errore di rete.'))
      .finally(() => setPurgingImages(false));
  };

  const handlePurgeCompanyData = () => {
    if (!activeCompanyId) {
      setError('Nessuna azienda attiva selezionata.');
      return;
    }
    const message = `Confermi l'eliminazione di tutti i dati dell'azienda "${activeCompanyName}"?\n\nQuesta azione è irreversibile.`;
    if (!window.confirm(message)) return;

    setPurgingCompanyData(true);
    setCompanyPurgeResult(null);
    setError(null);

    apiFetch('/api/settings/company/purge/', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ confirm_company_name: activeCompanyName }),
    })
      .then(r => r.json())
      .then(d => {
        if (d.status === 'success') {
          setCompanyPurgeResult(d.data);
          setTimeout(() => setCompanyPurgeResult(null), 10000);
        } else {
          setError(d.error || 'Errore durante eliminazione dati azienda.');
        }
      })
      .catch(() => setError('Errore di rete.'))
      .finally(() => setPurgingCompanyData(false));
  };

  const inputStyle = {
    flex: 1,
    padding: '0.6rem 0.75rem',
    background: 'var(--bg-elevated)',
    border: '1px solid var(--border)',
    color: 'white',
    borderRadius: '10px',
    fontSize: '0.9rem',
    fontFamily: 'monospace',
  };

  return (
    <div style={{ maxWidth: '760px', margin: '0 auto' }}>
      <h1 style={{ marginBottom: '0.5rem' }}>Impostazioni · {sectionTitle}</h1>
      <p style={{ color: 'var(--text-muted)', marginBottom: '2rem', fontSize: '0.9rem' }}>
        {sectionHint}
      </p>

      {error && (
        <div style={{ background: 'rgba(239,68,68,0.1)', border: '1px solid var(--danger)', padding: '0.6rem 0.9rem', borderRadius: '6px', color: 'var(--danger)', marginBottom: '1.5rem', display: 'flex', alignItems: 'center', gap: '0.5rem', fontSize: '0.85rem' }}>
          <AlertCircle size={15} /> {error}
        </div>
      )}

      {showGenerali && (
        <PushNotificheCard />
      )}

      {showParametriPosta && (
      <div style={{ background: 'var(--bg-card)', border: '1px solid var(--border)', borderRadius: '16px', padding: '1.5rem', marginBottom: '1.5rem' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: '0.6rem', marginBottom: '0.5rem' }}>
          <Mail size={20} color="var(--accent)" />
          <h2 style={{ margin: 0, fontSize: '1.1rem' }}>Parametri posta</h2>
          {smtpPasswordConfigured && (
            <span style={{ marginLeft: 'auto', display: 'flex', alignItems: 'center', gap: '0.3rem', color: '#22c55e', fontSize: '0.8rem', fontWeight: 600 }}>
              <CheckCircle size={14} /> Configurato
            </span>
          )}
        </div>
        <p style={{ color: 'var(--text-muted)', fontSize: '0.85rem', marginBottom: '1.25rem' }}>
          Registra qui l&apos;indirizzo mittente dell&apos;app e i parametri SMTP per inviare la ricevuta PDF alla mail del cliente.
        </p>

        {smtpSaved && (
          <div style={{ background: 'rgba(34,197,94,0.1)', border: '1px solid #22c55e', padding: '0.6rem 0.9rem', borderRadius: '6px', color: '#22c55e', marginBottom: '1rem', display: 'flex', alignItems: 'center', gap: '0.5rem', fontSize: '0.85rem' }}>
            <CheckCircle size={15} /> Parametri SMTP salvati.
          </div>
        )}

        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: '0.75rem', marginBottom: '0.9rem' }}>
          <input placeholder="Host SMTP (es. smtp.gmail.com)" value={smtpHost} onChange={(e) => setSmtpHost(e.target.value)} style={{ ...inputStyle, fontFamily: 'inherit' }} />
          <input placeholder="Porta (es. 587)" value={smtpPort} onChange={(e) => setSmtpPort(e.target.value)} style={{ ...inputStyle, fontFamily: 'inherit' }} />
          <input placeholder="Username" value={smtpUsername} onChange={(e) => setSmtpUsername(e.target.value)} style={{ ...inputStyle, fontFamily: 'inherit' }} />
          <input placeholder="Email mittente" value={smtpFromEmail} onChange={(e) => setSmtpFromEmail(e.target.value)} style={{ ...inputStyle, fontFamily: 'inherit' }} />
          <input type="password" placeholder={smtpPasswordConfigured ? 'Password SMTP (lascia vuoto per non cambiarla)' : 'Password SMTP'} value={smtpPassword} onChange={(e) => setSmtpPassword(e.target.value)} style={{ ...inputStyle, fontFamily: 'inherit' }} />
        </div>
        <div style={{ display: 'flex', alignItems: 'center', gap: '1rem', flexWrap: 'wrap', marginBottom: '1rem' }}>
          <label style={{ display: 'flex', alignItems: 'center', gap: '0.35rem', fontSize: '0.85rem', color: 'var(--text-muted)' }}>
            <input type="checkbox" checked={smtpUseTls} onChange={(e) => setSmtpUseTls(e.target.checked)} />
            Usa TLS
          </label>
          <label style={{ display: 'flex', alignItems: 'center', gap: '0.35rem', fontSize: '0.85rem', color: 'var(--text-muted)' }}>
            <input type="checkbox" checked={smtpUseSsl} onChange={(e) => setSmtpUseSsl(e.target.checked)} />
            Usa SSL
          </label>
        </div>

        <button
          onClick={handleSaveSmtp}
          disabled={savingSmtp}
          style={{ display: 'flex', alignItems: 'center', gap: '0.4rem', padding: '0.6rem 1.1rem', background: 'var(--accent)', color: 'white', border: 'none', borderRadius: '6px', cursor: 'pointer', fontWeight: 600, fontSize: '0.9rem' }}
        >
          {savingSmtp ? <Loader2 size={16} className="spin" /> : <Save size={16} />}
          Salva SMTP
        </button>
      </div>
      )}

      {showGenerali && (
      <div style={{ background: 'var(--bg-card)', border: '1px solid var(--border)', borderRadius: '16px', padding: '1.5rem', marginBottom: '1.5rem' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: '0.6rem', marginBottom: '0.5rem' }}>
          <Zap size={20} color="var(--accent)" />
          <h2 style={{ margin: 0, fontSize: '1.1rem' }}>Modello IA acquisizione</h2>
          <span style={{ marginLeft: 'auto', color: 'var(--accent)', fontSize: '0.8rem', fontWeight: 600 }}>
            {aiProvider === 'gemini' ? 'Gemini' : 'Groq'}
          </span>
        </div>
        <p style={{ color: 'var(--text-muted)', fontSize: '0.85rem', marginBottom: '1rem' }}>
          {isAdmin
            ? (
              <>
                Scelta valida per <strong>tutti gli operatori</strong> dell’azienda attiva.
                {' '}<strong>Gemini</strong> (consigliato per 5/6 foto): una sola analisi multi-immagine → XML → regole in locale.
                Groq resta opzionale per prove o 2 file.
              </>
            )
            : (
              <>
                Motore usato da tutti gli operatori: <strong>{aiProvider === 'gemini' ? 'Gemini' : 'Groq'}</strong>.
                Solo l’amministratore può modificarlo.
              </>
            )}
        </p>

        {userModelSaved && (
          <div style={{ background: 'rgba(34,197,94,0.1)', border: '1px solid #22c55e', padding: '0.6rem 0.9rem', borderRadius: '6px', color: '#22c55e', marginBottom: '1rem', display: 'flex', alignItems: 'center', gap: '0.5rem', fontSize: '0.85rem' }}>
            <CheckCircle size={15} /> Modello salvato per tutta l’azienda.
          </div>
        )}

        {isAdmin ? (
          <>
            <div style={{ marginBottom: '1rem' }}>
              <label style={{ display: 'block', fontSize: '0.8rem', color: 'var(--text-muted)', marginBottom: '0.5rem' }}>
                Motore per Acquisisci con IA
              </label>
              <select
                value={aiProvider}
                onChange={e => setAiProvider(e.target.value)}
                style={{ ...inputStyle, width: '100%', maxWidth: '360px', fontFamily: 'inherit' }}
              >
                <option value="gemini">
                  Gemini (consigliato — XML unificato){!geminiConfigured ? ' — chiave assente' : ''}
                </option>
                <option value="groq">
                  Groq (alternativa){!keyConfigured ? ' — chiave assente' : ''}
                </option>
              </select>
              {!geminiConfigured && aiProvider === 'gemini' && (
                <p style={{ color: 'var(--warning)', fontSize: '0.8rem', margin: '0.55rem 0 0' }}>
                  Inserisci e salva la chiave API Gemini nella sezione «Chiavi API IA» qui sotto, poi riprova.
                </p>
              )}
              {!keyConfigured && aiProvider === 'groq' && (
                <p style={{ color: 'var(--warning)', fontSize: '0.8rem', margin: '0.55rem 0 0' }}>
                  Inserisci e salva la chiave API Groq nella sezione «Chiavi API IA» qui sotto.
                </p>
              )}
            </div>

            <button
              type="button"
              onClick={handleSaveCompanyModel}
              disabled={savingUserModel || (aiProvider === 'gemini' && !geminiConfigured) || (aiProvider === 'groq' && !keyConfigured)}
              style={{ display: 'flex', alignItems: 'center', gap: '0.4rem', padding: '0.6rem 1.1rem', background: 'var(--accent)', color: 'white', border: 'none', borderRadius: '6px', cursor: 'pointer', fontWeight: 600, fontSize: '0.9rem', opacity: (aiProvider === 'gemini' && !geminiConfigured) || (aiProvider === 'groq' && !keyConfigured) ? 0.55 : 1 }}
            >
              {savingUserModel ? <Loader2 size={16} className="spin" /> : <Save size={16} />}
              Salva per tutti
            </button>
          </>
        ) : null}
      </div>
      )}

      {showGenerali && isAdmin && (
      <div style={{ background: 'var(--bg-card)', border: '1px solid var(--border)', borderRadius: '16px', padding: '1.5rem', marginBottom: '1.5rem' }}>
        <h2 style={{ margin: '0 0 0.5rem', fontSize: '1.1rem' }}>PC negozio TabaUno</h2>
        <p style={{ color: 'var(--text-muted)', fontSize: '0.85rem', marginBottom: '1rem' }}>
          Genera il token dell&apos;agente Windows. Viene mostrato una sola volta: copialo in config.json come agent_token.
          Il riavvio riparte il servizio sul PC legato all&apos;azienda attiva.
        </p>
        <div style={{
          display: 'flex',
          alignItems: 'center',
          gap: '0.5rem',
          marginBottom: '1rem',
          fontSize: '0.85rem',
          color: tabaunoAgentOnline ? 'var(--success, #22c55e)' : 'var(--text-muted)',
        }}>
          <Wifi size={16} aria-hidden="true" />
          {tabaunoAgentOnline === null
            ? 'PC negozio …'
            : tabaunoAgentOnline
              ? 'PC negozio online'
              : 'PC negozio offline'}
        </div>
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.55rem' }}>
          <button type="button" onClick={regenerateTabaunoToken} disabled={savingTabaunoToken}
            style={{ display: 'flex', alignItems: 'center', gap: '0.4rem', padding: '0.6rem 1.1rem', background: 'var(--accent)', color: 'white', border: 'none', borderRadius: '6px', cursor: 'pointer', fontWeight: 600 }}>
            {savingTabaunoToken ? 'Generazione…' : 'Genera token agente'}
          </button>
          <button
            type="button"
            onClick={restartTabaunoAgent}
            disabled={restartingTabaunoAgent}
            style={{
              display: 'flex',
              alignItems: 'center',
              gap: '0.4rem',
              padding: '0.6rem 1.1rem',
              background: 'var(--bg-elevated)',
              color: 'var(--text-main)',
              border: '1px solid var(--border)',
              borderRadius: '6px',
              cursor: restartingTabaunoAgent ? 'wait' : 'pointer',
              fontWeight: 600,
              opacity: restartingTabaunoAgent ? 0.7 : 1,
            }}
          >
            {restartingTabaunoAgent ? <Loader2 size={16} className="spin" /> : <RotateCcw size={16} />}
            {restartingTabaunoAgent ? 'Riavvio…' : 'Riavvia servizio TabaUnoAgent'}
          </button>
        </div>
        {tabaunoToken && (
          <p style={{ marginTop: '0.8rem', fontFamily: 'ui-monospace, monospace', fontSize: '0.85rem', wordBreak: 'break-all' }}>{tabaunoToken}</p>
        )}
        {tabaunoRestartMsg && (
          <p style={{ marginTop: '0.8rem', color: 'var(--success, #22c55e)', fontSize: '0.85rem', display: 'flex', alignItems: 'center', gap: '0.35rem' }}>
            <CheckCircle size={16} /> {tabaunoRestartMsg}
          </p>
        )}
      </div>
      )}

      {isAdmin && (
      <>
      {showAzienda && (
      <>
      <div style={{ background: 'var(--bg-card)', border: '1px solid var(--border)', borderRadius: '16px', padding: '1.5rem', marginBottom: '1.5rem' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: '0.6rem', marginBottom: '0.5rem' }}>
          <Building2 size={20} color="var(--accent)" />
          <h2 style={{ margin: 0, fontSize: '1.1rem' }}>Dati aziendali</h2>
        </div>
        <p style={{ color: 'var(--text-muted)', fontSize: '0.85rem', marginBottom: '1.25rem' }}>
          Seleziona un&apos;azienda dall&apos;elenco per visualizzarla e modificarla, oppure creane una nuova.
        </p>

        {companies.length > 0 && (
          <div style={{ marginBottom: '1.25rem' }}>
            <label style={{ display: 'block', fontSize: '0.8rem', color: 'var(--text-muted)', marginBottom: '0.5rem' }}>Aziende registrate</label>
            <ul style={{ listStyle: 'none', margin: 0, padding: 0, border: '1px solid var(--border)', borderRadius: '10px', overflow: 'hidden', maxHeight: '200px', overflowY: 'auto' }}>
              {companies.map(c => {
                const selected = c.id === selectedCompanyId;
                const active = c.id === activeCompanyId;
                return (
                  <li key={c.id}>
                    <button
                      type="button"
                      onClick={() => handleSelectCompany(c)}
                      style={{
                        width: '100%',
                        textAlign: 'left',
                        padding: '0.65rem 0.85rem',
                        border: 'none',
                        borderBottom: '1px solid var(--border)',
                        background: selected ? 'rgba(79,141,247,0.12)' : 'var(--bg-elevated)',
                        color: 'var(--text-main)',
                        cursor: 'pointer',
                        display: 'flex',
                        alignItems: 'center',
                        gap: '0.5rem',
                        fontSize: '0.9rem',
                      }}
                    >
                      <span style={{ flex: 1, fontWeight: selected ? 600 : 400 }}>
                        {c.denominazione || `Azienda #${c.id}`}
                      </span>
                      {active && (
                        <span style={{ fontSize: '0.7rem', fontWeight: 700, color: 'var(--accent)', background: 'rgba(79,141,247,0.15)', padding: '0.15rem 0.45rem', borderRadius: '4px' }}>
                          Attiva
                        </span>
                      )}
                      {!active && selected && (
                        <span
                          role="button"
                          tabIndex={0}
                          onClick={(e) => { e.stopPropagation(); handleAttivaCompany(c.id); }}
                          onKeyDown={(e) => { if (e.key === 'Enter') { e.stopPropagation(); handleAttivaCompany(c.id); } }}
                          style={{ fontSize: '0.72rem', color: 'var(--accent)', textDecoration: 'underline', cursor: 'pointer' }}
                        >
                          Rendi attiva
                        </span>
                      )}
                    </button>
                  </li>
                );
              })}
            </ul>
          </div>
        )}

        {selectedCompanyId && companyMode !== 'new' && (
          <>
          <div style={{
            marginBottom: '1.25rem',
            padding: '1rem 1.1rem',
            borderRadius: '12px',
            border: '1px solid rgba(34,197,94,0.4)',
            background: 'rgba(34,197,94,0.08)',
          }}>
            <label style={{ display: 'block', fontSize: '0.95rem', fontWeight: 700, color: 'var(--text-main)', marginBottom: '0.35rem' }}>
              🎱 Portale Lotterie
            </label>
            <p style={{ color: 'var(--text-muted)', fontSize: '0.8rem', marginTop: 0, marginBottom: '0.85rem', lineHeight: 1.45 }}>
              Contabile Lotto e Premi Gratta letti automaticamente insieme a «Importa da TabaUno».
              Default: attivo per D3 Solution, disattivo per le altre aziende.
            </p>
            <label style={{
              display: 'flex',
              alignItems: 'flex-start',
              gap: '0.65rem',
              padding: '0.75rem 0.85rem',
              borderRadius: '10px',
              border: '1px solid var(--border)',
              background: 'var(--bg-elevated)',
              cursor: 'pointer',
              marginBottom: '0.75rem',
            }}>
              <input
                type="checkbox"
                checked={portaleAutoSuChiusura}
                onChange={e => setPortaleAutoSuChiusura(e.target.checked)}
                style={{ marginTop: '0.2rem', width: '1.05rem', height: '1.05rem' }}
              />
              <span>
                <span style={{ display: 'block', fontWeight: 700, fontSize: '0.9rem', color: 'var(--text-main)' }}>
                  Acquisizione automatica Contabile Lotto / Premi Gratta
                </span>
                <span style={{ display: 'block', fontSize: '0.78rem', color: 'var(--text-muted)', marginTop: '0.25rem', lineHeight: 1.4 }}>
                  Azienda selezionata: <strong style={{ color: 'var(--text-main)' }}>{denominazione || '—'}</strong>
                </span>
              </span>
            </label>
            <button
              type="button"
              onClick={handleSaveAcquisitionMode}
              disabled={savingAcquisitionMode}
              style={{ display: 'flex', alignItems: 'center', gap: '0.35rem', padding: '0.55rem 1rem', background: 'var(--accent)', color: 'white', border: 'none', borderRadius: '6px', cursor: 'pointer', fontWeight: 600, fontSize: '0.88rem' }}
            >
              {savingAcquisitionMode ? <Loader2 size={16} className="spin" /> : <Save size={16} />}
              Salva impostazione portale
            </button>
            {acquisitionModeSaved && (
              <p style={{ color: '#22c55e', fontSize: '0.8rem', marginTop: '0.65rem', marginBottom: 0, display: 'flex', alignItems: 'center', gap: '0.35rem' }}>
                <CheckCircle size={14} /> Impostazione salvata.
              </p>
            )}
          </div>

          <div style={{
            marginBottom: '1.25rem',
            padding: '1rem 1.1rem',
            borderRadius: '12px',
            border: '1px solid rgba(79,141,247,0.45)',
            background: 'rgba(79,141,247,0.08)',
          }}>
            <label style={{ display: 'block', fontSize: '0.85rem', fontWeight: 700, color: 'var(--text-main)', marginBottom: '0.5rem' }}>
              Protocollo acquisizione chiusure (IA)
            </label>
            <p style={{ color: 'var(--text-muted)', fontSize: '0.78rem', marginTop: 0, marginBottom: '0.75rem', lineHeight: 1.45 }}>
              D3 Solution: 5/6 file, inserimenti Lottomatica, Mooney, Sisal e Gratta e Vinci. L&apos;altra azienda: 2–7 file, gli stessi inserimenti più LIS.
            </p>
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.65rem', alignItems: 'center' }}>
              <select
                value={aiAcquisitionFileMode}
                onChange={e => setAiAcquisitionFileMode(e.target.value)}
                style={{ ...inputStyle, flex: '1 1 260px', minWidth: '220px', fontFamily: 'inherit' }}
              >
                <option value="two_files">Altra azienda — stessi inserimenti di D3 + LIS</option>
                <option value="five_files">D3 Solution — Lottomatica, Mooney, Sisal, Gratta e Vinci</option>
              </select>
              <button
                type="button"
                onClick={handleSaveAcquisitionMode}
                disabled={savingAcquisitionMode}
                style={{ display: 'flex', alignItems: 'center', gap: '0.35rem', padding: '0.55rem 1rem', background: 'var(--accent)', color: 'white', border: 'none', borderRadius: '6px', cursor: 'pointer', fontWeight: 600, fontSize: '0.88rem' }}
              >
                {savingAcquisitionMode ? <Loader2 size={16} className="spin" /> : <Save size={16} />}
                Salva protocollo
              </button>
            </div>
          </div>
          </>
        )}

        <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.5rem', marginBottom: '1.25rem' }}>
          <button
            type="button"
            onClick={handleNuovoCompany}
            disabled={savingCompany || companyMode === 'new'}
            style={{ display: 'flex', alignItems: 'center', gap: '0.35rem', padding: '0.55rem 1rem', background: companyMode === 'new' ? 'var(--accent)' : 'transparent', color: companyMode === 'new' ? 'white' : 'var(--text-main)', border: '1px solid var(--border)', borderRadius: '6px', cursor: savingCompany ? 'not-allowed' : 'pointer', fontWeight: 600, fontSize: '0.88rem' }}
          >
            <Plus size={16} /> Nuovo
          </button>
          <button
            type="button"
            onClick={handleModificaCompany}
            disabled={savingCompany || !selectedCompanyId || companyMode === 'new'}
            style={{ display: 'flex', alignItems: 'center', gap: '0.35rem', padding: '0.55rem 1rem', background: companyMode === 'edit' ? 'var(--accent)' : 'transparent', color: companyMode === 'edit' ? 'white' : 'var(--text-main)', border: '1px solid var(--border)', borderRadius: '6px', cursor: (!selectedCompanyId || companyMode === 'new') ? 'not-allowed' : 'pointer', fontWeight: 600, fontSize: '0.88rem', opacity: (!selectedCompanyId || companyMode === 'new') ? 0.5 : 1 }}
          >
            <Pencil size={16} /> Modifica
          </button>
          {formEditable && (
            <button
              type="button"
              onClick={handleSalvaCompany}
              disabled={savingCompany}
              style={{ display: 'flex', alignItems: 'center', gap: '0.35rem', padding: '0.55rem 1rem', background: 'var(--accent)', color: 'white', border: 'none', borderRadius: '6px', cursor: 'pointer', fontWeight: 600, fontSize: '0.88rem' }}
            >
              {savingCompany ? <Loader2 size={16} className="spin" /> : <Save size={16} />}
              Salva
            </button>
          )}
        </div>

        {companyMode === 'new' && (
          <p style={{ color: 'var(--accent)', fontSize: '0.82rem', marginBottom: '1rem', marginTop: '-0.5rem' }}>
            Inserisci i dati della nuova azienda e premi Salva.
          </p>
        )}
        {companyMode === 'edit' && (
          <p style={{ color: 'var(--accent)', fontSize: '0.82rem', marginBottom: '1rem', marginTop: '-0.5rem' }}>
            Modifica i campi e premi Salva.
          </p>
        )}

        <div style={{ display: 'grid', gap: '1rem', marginBottom: '1rem' }}>
          <div>
            <label style={{ display: 'block', fontSize: '0.8rem', color: 'var(--text-muted)', marginBottom: '0.5rem' }}>Denominazione *</label>
            <input type="text" value={denominazione} onChange={e => setDenominazione(e.target.value)} disabled={!formEditable} style={{ ...inputStyle, fontFamily: 'inherit', width: '100%', opacity: formEditable ? 1 : 0.7 }} placeholder="es. Tabaccheria Rossi" />
          </div>
          <div>
            <label style={{ display: 'block', fontSize: '0.8rem', color: 'var(--text-muted)', marginBottom: '0.5rem' }}>Indirizzo</label>
            <textarea value={indirizzo} onChange={e => setIndirizzo(e.target.value)} disabled={!formEditable} rows={2} style={{ ...inputStyle, fontFamily: 'inherit', width: '100%', resize: 'vertical', opacity: formEditable ? 1 : 0.7 }} placeholder="Via, CAP, Città" />
          </div>
          <div>
            <label style={{ display: 'block', fontSize: '0.8rem', color: 'var(--text-muted)', marginBottom: '0.5rem' }}>PIVA</label>
            <input type="text" value={piva} onChange={e => setPiva(e.target.value)} disabled={!formEditable} style={{ ...inputStyle, fontFamily: 'inherit', width: '100%', maxWidth: '280px', opacity: formEditable ? 1 : 0.7 }} placeholder="IT12345678901" />
          </div>
          {companyMode === 'new' && (
            <div>
              <label style={{ display: 'block', fontSize: '0.8rem', color: 'var(--text-muted)', marginBottom: '0.5rem' }}>Protocollo acquisizione chiusure (IA)</label>
              <select
                value={aiAcquisitionFileMode}
                onChange={e => setAiAcquisitionFileMode(e.target.value)}
                style={{ ...inputStyle, width: '100%', maxWidth: '420px', fontFamily: 'inherit' }}
              >
                <option value="two_files">Altra azienda — stessi inserimenti di D3 + LIS</option>
                <option value="five_files">D3 Solution — Lottomatica, Mooney, Sisal, Gratta e Vinci</option>
              </select>
            </div>
          )}
        </div>

        {companySaved && (
          <div style={{ background: 'rgba(34,197,94,0.1)', border: '1px solid #22c55e', padding: '0.6rem 0.9rem', borderRadius: '6px', color: '#22c55e', display: 'flex', alignItems: 'center', gap: '0.5rem', fontSize: '0.85rem' }}>
            <CheckCircle size={15} /> Dati aziendali salvati.
          </div>
        )}
      </div>

      <div style={{ background: 'var(--bg-card)', border: '1px solid var(--border)', borderRadius: '16px', padding: '1.5rem', marginBottom: '1.5rem' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: '0.6rem', marginBottom: '0.5rem' }}>
          <Trash2 size={20} color="var(--danger)" />
          <h2 style={{ margin: 0, fontSize: '1.1rem' }}>Archivio Immagini Incassi</h2>
        </div>
        <p style={{ color: 'var(--text-muted)', fontSize: '0.85rem', marginBottom: '1.25rem' }}>
          Elimina immagini archiviate su disco. I dati contabili restano salvati, ma le foto associate non saranno più disponibili.
        </p>

        {imagePurgeResult && (
          <div style={{ background: 'rgba(34,197,94,0.1)', border: '1px solid #22c55e', padding: '0.6rem 0.9rem', borderRadius: '8px', color: '#22c55e', marginBottom: '1rem', display: 'flex', alignItems: 'center', gap: '0.5rem', fontSize: '0.85rem' }}>
            <CheckCircle size={15} /> Eliminate {imagePurgeResult.total_deleted} immagini.
          </div>
        )}

        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(180px, 1fr))', gap: '0.75rem', alignItems: 'end', marginBottom: '1rem' }}>
          <div>
            <label style={{ display: 'block', fontSize: '0.8rem', color: 'var(--text-muted)', marginBottom: '0.5rem' }}>Ambito</label>
            <select value={imagePurgeScope} onChange={e => setImagePurgeScope(e.target.value)} style={{ ...inputStyle, width: '100%', fontFamily: 'inherit' }}>
              <option value="month">Un mese specifico</option>
              <option value="all">Tutte le immagini</option>
            </select>
          </div>
          {imagePurgeScope === 'month' && (
            <div>
              <label style={{ display: 'block', fontSize: '0.8rem', color: 'var(--text-muted)', marginBottom: '0.5rem' }}>Mese</label>
              <input type="month" value={imagePurgeMonth} onChange={e => setImagePurgeMonth(e.target.value)} style={{ ...inputStyle, width: '100%', fontFamily: 'inherit' }} />
            </div>
          )}
        </div>

        <button
          onClick={handlePurgeImages}
          disabled={purgingImages || (imagePurgeScope === 'month' && !imagePurgeMonth)}
          style={{ display: 'flex', alignItems: 'center', gap: '0.4rem', padding: '0.7rem 1.15rem', background: 'transparent', color: 'var(--danger)', border: '1px solid var(--danger)', borderRadius: '10px', cursor: 'pointer', fontWeight: 700, fontSize: '0.9rem' }}
        >
          {purgingImages ? <Loader2 size={16} className="spin" /> : <Trash2 size={16} />}
          Elimina immagini
        </button>
      </div>

      <div style={{ background: 'var(--bg-card)', border: '1px solid rgba(239,68,68,0.4)', borderRadius: '16px', padding: '1.5rem', marginBottom: '1.5rem' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: '0.6rem', marginBottom: '0.5rem' }}>
          <Trash2 size={20} color="var(--danger)" />
          <h2 style={{ margin: 0, fontSize: '1.1rem' }}>Elimina Dati Azienda Attiva</h2>
        </div>
        <p style={{ color: 'var(--text-muted)', fontSize: '0.85rem', marginBottom: '0.9rem' }}>
          Questa azione elimina chiusure, reparti, bozze, versamenti, movimenti e impostazioni dell&apos;azienda attiva.
        </p>
        <p style={{ color: 'var(--danger)', fontSize: '0.82rem', marginTop: 0, marginBottom: '1rem', fontWeight: 600 }}>
          Azienda coinvolta: {activeCompanyName}
        </p>

        {companyPurgeResult && (
          <div style={{ background: 'rgba(34,197,94,0.1)', border: '1px solid #22c55e', padding: '0.6rem 0.9rem', borderRadius: '8px', color: '#22c55e', marginBottom: '1rem', display: 'flex', alignItems: 'center', gap: '0.5rem', fontSize: '0.85rem' }}>
            <CheckCircle size={15} />
            Dati eliminati per "{companyPurgeResult.company_name}".
          </div>
        )}

        <button
          onClick={handlePurgeCompanyData}
          disabled={purgingCompanyData || !activeCompanyId}
          style={{ display: 'flex', alignItems: 'center', gap: '0.4rem', padding: '0.7rem 1.15rem', background: 'transparent', color: 'var(--danger)', border: '1px solid var(--danger)', borderRadius: '10px', cursor: 'pointer', fontWeight: 700, fontSize: '0.9rem' }}
        >
          {purgingCompanyData ? <Loader2 size={16} className="spin" /> : <Trash2 size={16} />}
          Elimina tutti i dati azienda attiva
        </button>
      </div>
      </>
      )}

      {showGenerali && isAdmin && (
      <div style={{ background: 'var(--bg-card)', border: '1px solid var(--border)', borderRadius: '16px', padding: '1.5rem', marginBottom: '1.5rem' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: '0.6rem', marginBottom: '0.5rem' }}>
          <Zap size={20} color="var(--accent)" />
          <h2 style={{ margin: 0, fontSize: '1.1rem' }}>Chiavi API IA (tutte le aziende)</h2>
        </div>
        <p style={{ color: 'var(--text-muted)', fontSize: '0.85rem', marginBottom: '1.25rem' }}>
          Configura entrambe le chiavi: Groq è il motore primario; Gemini resta disponibile con failover automatico.
        </p>

        {saved && (
          <div style={{ background: 'rgba(34,197,94,0.1)', border: '1px solid #22c55e', padding: '0.6rem 0.9rem', borderRadius: '6px', color: '#22c55e', marginBottom: '1rem', display: 'flex', alignItems: 'center', gap: '0.5rem', fontSize: '0.85rem' }}>
            <CheckCircle size={15} /> Chiavi API salvate per tutte le aziende.
          </div>
        )}

        <label style={{ display: 'block', fontSize: '0.8rem', color: 'var(--text-muted)', marginBottom: '0.5rem' }}>
          {keyConfigured ? 'Chiave API Groq configurata - inseriscine una nuova per sostituirla' : 'Chiave API Groq'}
        </label>
        <div style={{ display: 'flex', gap: '0.5rem', alignItems: 'center', marginBottom: '0.9rem' }}>
          <input
            type={showKey ? 'text' : 'password'}
            value={groqKey}
            onChange={e => setGroqKey(e.target.value)}
            onKeyDown={e => e.key === 'Enter' && handleSaveApiKeys()}
            placeholder="gsk_..."
            style={inputStyle}
          />
          <button
            onClick={() => setShowKey(v => !v)}
            title={showKey ? 'Nascondi' : 'Mostra'}
            style={{ background: 'transparent', border: '1px solid var(--border)', color: 'var(--text-muted)', borderRadius: '6px', padding: '0.6rem', cursor: 'pointer', display: 'flex', alignItems: 'center' }}
          >
            {showKey ? <EyeOff size={17} /> : <Eye size={17} />}
          </button>
          {keyConfigured && (
            <span style={{ display: 'flex', alignItems: 'center', gap: '0.3rem', color: '#22c55e', fontSize: '0.8rem', fontWeight: 600 }}>
              <CheckCircle size={14} /> Configurata
            </span>
          )}
        </div>

        <label style={{ display: 'block', fontSize: '0.8rem', color: 'var(--text-muted)', marginBottom: '0.5rem' }}>
          {geminiConfigured ? 'Chiave API Gemini configurata - inseriscine una nuova per sostituirla' : 'Chiave API Gemini'}
        </label>
        <div style={{ display: 'flex', gap: '0.5rem', alignItems: 'center', marginBottom: '1rem' }}>
          <input
            type={showGeminiKey ? 'text' : 'password'}
            value={geminiKey}
            onChange={e => setGeminiKey(e.target.value)}
            onKeyDown={e => e.key === 'Enter' && handleSaveApiKeys()}
            placeholder="AIza..."
            style={inputStyle}
          />
          <button
            onClick={() => setShowGeminiKey(v => !v)}
            title={showGeminiKey ? 'Nascondi' : 'Mostra'}
            style={{ background: 'transparent', border: '1px solid var(--border)', color: 'var(--text-muted)', borderRadius: '6px', padding: '0.6rem', cursor: 'pointer', display: 'flex', alignItems: 'center' }}
          >
            {showGeminiKey ? <EyeOff size={17} /> : <Eye size={17} />}
          </button>
          {geminiConfigured && (
            <span style={{ display: 'flex', alignItems: 'center', gap: '0.3rem', color: '#22c55e', fontSize: '0.8rem', fontWeight: 600 }}>
              <CheckCircle size={14} /> Configurata
            </span>
          )}
        </div>

        <div>
          <button
            onClick={handleSaveApiKeys}
            disabled={saving}
            style={{ display: 'flex', alignItems: 'center', gap: '0.4rem', padding: '0.6rem 1.1rem', background: 'var(--accent)', color: 'white', border: 'none', borderRadius: '6px', cursor: 'pointer', fontWeight: 600, fontSize: '0.9rem' }}
          >
            {saving ? <Loader2 size={16} className="spin" /> : <Save size={16} />}
            Salva chiavi API
          </button>
        </div>

        <div style={{ marginTop: '1rem', padding: '1rem', borderRadius: '12px', border: '1px solid var(--border)', background: 'rgba(8,17,31,0.35)' }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', gap: '1rem', alignItems: 'center', flexWrap: 'wrap' }}>
            <div>
              <div style={{ fontWeight: 700, marginBottom: '0.2rem' }}>Reset sessioni Telegram</div>
              <p style={{ color: 'var(--text-muted)', fontSize: '0.82rem', margin: 0 }}>
                Azzera eventuali acquisizioni rimaste in sospeso nel bot. Le bozze già create in myTab non vengono eliminate.
              </p>
            </div>
            <button
              onClick={handleResetTelegramSessions}
              disabled={resettingTelegram || !telegramConfigured}
              style={{ display: 'flex', alignItems: 'center', gap: '0.4rem', padding: '0.65rem 1rem', background: telegramConfigured ? 'rgba(245,158,11,0.14)' : 'var(--bg-dark)', color: telegramConfigured ? 'var(--warning)' : 'var(--text-muted)', border: `1px solid ${telegramConfigured ? 'var(--warning)' : 'var(--border)'}`, borderRadius: '10px', cursor: telegramConfigured ? 'pointer' : 'not-allowed', fontWeight: 700, fontSize: '0.88rem' }}
            >
              {resettingTelegram ? <Loader2 size={16} className="spin" /> : <RotateCcw size={16} />}
              Reset sessioni
            </button>
          </div>
          {telegramResetResult && (
            <div style={{ marginTop: '0.85rem', background: 'rgba(34,197,94,0.1)', border: '1px solid #22c55e', padding: '0.6rem 0.9rem', borderRadius: '8px', color: '#22c55e', display: 'flex', alignItems: 'center', gap: '0.5rem', fontSize: '0.85rem' }}>
              <CheckCircle size={15} />
              Sessioni azzerate. Conferme Telegram inviate: {telegramResetResult.telegram_messages_sent}/{telegramResetResult.known_chats}.
            </div>
          )}
        </div>
      </div>
      )}

      {showGenerali && (
      <div style={{ background: 'var(--bg-card)', border: '1px solid var(--border)', borderRadius: '16px', padding: '1.5rem', marginBottom: '1.5rem' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: '0.6rem', marginBottom: '0.5rem' }}>
          <Send size={20} color="var(--accent)" />
          <h2 style={{ margin: 0, fontSize: '1.1rem' }}>Telegram Bot</h2>
          {telegramConfigured && (
            <span style={{ marginLeft: 'auto', display: 'flex', alignItems: 'center', gap: '0.3rem', color: '#22c55e', fontSize: '0.8rem', fontWeight: 600 }}>
              <CheckCircle size={14} /> Configurato
            </span>
          )}
        </div>
        <p style={{ color: 'var(--text-muted)', fontSize: '0.85rem', marginBottom: '1.25rem' }}>
          Token del bot Telegram usato per acquisire chiusure cassa tramite foto. Il valore non viene mostrato dopo il salvataggio.
        </p>

        {telegramSaved && (
          <div style={{ background: 'rgba(34,197,94,0.1)', border: '1px solid #22c55e', padding: '0.6rem 0.9rem', borderRadius: '6px', color: '#22c55e', marginBottom: '1rem', display: 'flex', alignItems: 'center', gap: '0.5rem', fontSize: '0.85rem' }}>
            <CheckCircle size={15} /> Token Telegram salvato correttamente.
          </div>
        )}
        {telegramBotRestarted && (
          <div style={{ background: 'rgba(34,197,94,0.1)', border: '1px solid #22c55e', padding: '0.6rem 0.9rem', borderRadius: '6px', color: '#22c55e', marginBottom: '1rem', display: 'flex', alignItems: 'center', gap: '0.5rem', fontSize: '0.85rem' }}>
            <CheckCircle size={15} /> Riavvio bot richiesto. Il servizio Docker ripartirà con il token aggiornato.
          </div>
        )}

        <label style={{ display: 'block', fontSize: '0.8rem', color: 'var(--text-muted)', marginBottom: '0.5rem' }}>
          {telegramConfigured ? 'Inserisci un nuovo token per sostituire quello esistente' : 'Token bot Telegram'}
        </label>
        <div style={{ display: 'flex', gap: '0.5rem', alignItems: 'center' }}>
          <input
            type={showTelegramToken ? 'text' : 'password'}
            value={telegramToken}
            onChange={e => setTelegramToken(e.target.value)}
            onKeyDown={e => e.key === 'Enter' && handleSaveTelegram()}
            placeholder="1234567890:AA..."
            style={inputStyle}
          />
          <button
            onClick={() => setShowTelegramToken(v => !v)}
            title={showTelegramToken ? 'Nascondi' : 'Mostra'}
            style={{ background: 'transparent', border: '1px solid var(--border)', color: 'var(--text-muted)', borderRadius: '6px', padding: '0.6rem', cursor: 'pointer', display: 'flex', alignItems: 'center' }}
          >
            {showTelegramToken ? <EyeOff size={17} /> : <Eye size={17} />}
          </button>
          <button
            onClick={handleSaveTelegram}
            disabled={savingTelegram || !telegramToken.trim()}
            style={{ display: 'flex', alignItems: 'center', gap: '0.4rem', padding: '0.6rem 1.1rem', background: telegramToken.trim() ? 'var(--accent)' : 'var(--bg-dark)', color: telegramToken.trim() ? 'white' : 'var(--text-muted)', border: 'none', borderRadius: '6px', cursor: telegramToken.trim() ? 'pointer' : 'not-allowed', fontWeight: 600, fontSize: '0.9rem' }}
          >
            {savingTelegram ? <Loader2 size={16} className="spin" /> : <Save size={16} />}
            Salva
          </button>
        </div>

        <div style={{ marginTop: '1rem', padding: '1rem', borderRadius: '12px', border: '1px solid var(--border)', background: 'rgba(8,17,31,0.35)' }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', gap: '1rem', alignItems: 'center', flexWrap: 'wrap' }}>
            <div>
              <div style={{ fontWeight: 700, marginBottom: '0.2rem' }}>Riavvia bot Telegram</div>
              <p style={{ color: 'var(--text-muted)', fontSize: '0.82rem', margin: 0 }}>
                Usa questo comando dopo aver sostituito il token. Il bot Docker si riavvia e legge la nuova configurazione.
              </p>
            </div>
            <button
              onClick={handleRestartTelegramBot}
              disabled={restartingTelegramBot || !telegramConfigured}
              style={{ display: 'flex', alignItems: 'center', gap: '0.4rem', padding: '0.65rem 1rem', background: telegramConfigured ? 'rgba(79,141,247,0.14)' : 'var(--bg-dark)', color: telegramConfigured ? 'var(--accent)' : 'var(--text-muted)', border: `1px solid ${telegramConfigured ? 'var(--accent)' : 'var(--border)'}`, borderRadius: '10px', cursor: telegramConfigured ? 'pointer' : 'not-allowed', fontWeight: 700, fontSize: '0.88rem' }}
            >
              {restartingTelegramBot ? <Loader2 size={16} className="spin" /> : <RotateCcw size={16} />}
              Riavvia bot
            </button>
          </div>
        </div>
      </div>
      )}

      {showRettifiche && (
      <div style={{ background: 'var(--bg-card)', border: '1px solid var(--border)', borderRadius: '16px', padding: '1.5rem' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: '0.6rem', marginBottom: '0.5rem' }}>
          <Wallet size={20} color="var(--accent)" />
          <h2 style={{ margin: 0, fontSize: '1.1rem' }}>Rettifiche Cassa</h2>
        </div>
        <p style={{ color: 'var(--text-muted)', fontSize: '0.85rem', marginBottom: '1.25rem' }}>
          Modifica questi valori solo per allineare myTab alla cassa reale. Le rettifiche sono riservate agli amministratori.
        </p>

        {balancesSaved && (
          <div style={{ background: 'rgba(34,197,94,0.1)', border: '1px solid #22c55e', padding: '0.6rem 0.9rem', borderRadius: '8px', color: '#22c55e', marginBottom: '1rem', display: 'flex', alignItems: 'center', gap: '0.5rem', fontSize: '0.85rem' }}>
            <CheckCircle size={15} /> Valori cassa aggiornati correttamente.
          </div>
        )}

        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: '1rem', marginBottom: '1rem' }}>
          <div>
            <label style={{ display: 'flex', alignItems: 'center', gap: '0.35rem', fontSize: '0.8rem', color: 'var(--text-muted)', marginBottom: '0.5rem' }}>
              <Wallet size={14} /> Contanti in Cassa
            </label>
            <input
              type="number"
              step="0.01"
              value={saldoCassa}
              onChange={e => setSaldoCassa(e.target.value)}
              style={{ ...inputStyle, width: '100%' }}
            />
          </div>
          <div>
            <label style={{ display: 'flex', alignItems: 'center', gap: '0.35rem', fontSize: '0.8rem', color: 'var(--text-muted)', marginBottom: '0.5rem' }}>
              <PiggyBank size={14} /> Fondo Cassa
            </label>
            <input
              type="number"
              step="0.01"
              value={fondoCassa}
              onChange={e => setFondoCassa(e.target.value)}
              style={{ ...inputStyle, width: '100%' }}
            />
          </div>
        </div>

        <button
          onClick={handleSaveBalances}
          disabled={savingBalances}
          style={{ display: 'flex', alignItems: 'center', gap: '0.4rem', padding: '0.7rem 1.15rem', background: 'var(--accent)', color: 'white', border: 'none', borderRadius: '10px', cursor: 'pointer', fontWeight: 600, fontSize: '0.9rem' }}
        >
          {savingBalances ? <Loader2 size={16} className="spin" /> : <Save size={16} />}
          Salva Rettifiche
        </button>
      </div>
      )}

      {showRettifiche && (
      <div style={{ background: 'var(--bg-card)', border: '1px solid var(--border)', borderRadius: '16px', padding: '1.5rem', marginTop: '1.5rem' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: '0.6rem', marginBottom: '0.5rem' }}>
          <RotateCcw size={20} color="var(--accent)" />
          <h2 style={{ margin: 0, fontSize: '1.1rem' }}>Contatore ricevute</h2>
        </div>
        <p style={{ color: 'var(--text-muted)', fontSize: '0.85rem', marginBottom: '1rem' }}>
          Imposta il progressivo da cui partiranno le prossime ricevute emesse. Se inserisci 0, la prossima ricevuta avra numero 1.
        </p>

        {ricevuteCounterSaved && (
          <div style={{ background: 'rgba(34,197,94,0.1)', border: '1px solid #22c55e', padding: '0.6rem 0.9rem', borderRadius: '8px', color: '#22c55e', marginBottom: '1rem', display: 'flex', alignItems: 'center', gap: '0.5rem', fontSize: '0.85rem' }}>
            <CheckCircle size={15} /> Contatore ricevute aggiornato.
          </div>
        )}

        <div style={{ display: 'flex', gap: '0.6rem', alignItems: 'end', flexWrap: 'wrap' }}>
          <div style={{ minWidth: '210px' }}>
            <label style={{ display: 'block', fontSize: '0.8rem', color: 'var(--text-muted)', marginBottom: '0.5rem' }}>
              Numero progressivo corrente
            </label>
            <input
              type="number"
              min="0"
              step="1"
              value={ricevuteCounter}
              onChange={e => setRicevuteCounter(e.target.value)}
              style={{ ...inputStyle, width: '100%' }}
            />
          </div>
          <button
            onClick={handleSaveRicevuteCounter}
            disabled={savingRicevuteCounter}
            style={{ display: 'flex', alignItems: 'center', gap: '0.4rem', padding: '0.7rem 1.15rem', background: 'var(--accent)', color: 'white', border: 'none', borderRadius: '10px', cursor: 'pointer', fontWeight: 600, fontSize: '0.9rem' }}
          >
            {savingRicevuteCounter ? <Loader2 size={16} className="spin" /> : <Save size={16} />}
            Salva contatore
          </button>
          <button
            onClick={handleResetRicevuteCounter}
            disabled={savingRicevuteCounter}
            style={{ display: 'flex', alignItems: 'center', gap: '0.4rem', padding: '0.7rem 1.15rem', background: 'transparent', color: 'var(--text-main)', border: '1px solid var(--border)', borderRadius: '10px', cursor: 'pointer', fontWeight: 600, fontSize: '0.9rem' }}
          >
            <RotateCcw size={16} />
            Azzera campo
          </button>
        </div>
      </div>
      )}
      </>
      )}
    </div>
  );
}
