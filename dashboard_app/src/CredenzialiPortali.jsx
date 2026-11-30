import React, { useCallback, useEffect, useState } from 'react';
import { Eye, EyeOff, KeyRound, Loader2, RefreshCw } from 'lucide-react';
import { apiFetch } from './api';

const PORTALI = [
  { id: 'logista', label: 'Logista (WebT)' },
  { id: 'lotterie', label: 'Portale lotterie' },
];

function formatQuando(iso) {
  if (!iso) return null;
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return String(iso).replace('T', ' ').slice(0, 19);
  return d.toLocaleString('it-IT', {
    day: '2-digit',
    month: '2-digit',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
}

const emptyForm = {
  utente: '',
  password: '',
  password_mytaba: '',
  showPwd: false,
  showMytaba: false,
};

export default function CredenzialiPortali() {
  const [portali, setPortali] = useState(null);
  const [carico, setCarico] = useState(true);
  const [errore, setErrore] = useState('');
  const [editing, setEditing] = useState(null);
  const [form, setForm] = useState(emptyForm);
  const [salvando, setSalvando] = useState(false);
  const [esito, setEsito] = useState(null);

  const carica = useCallback(async () => {
    setErrore('');
    try {
      const response = await apiFetch('/api/credenziali-portali/');
      const data = await response.json();
      if (data.status !== 'success') {
        setErrore(data.error || 'Impossibile caricare lo stato.');
        return;
      }
      setPortali(data.portali);
    } catch {
      setErrore('Errore di rete.');
    } finally {
      setCarico(false);
    }
  }, []);

  useEffect(() => {
    carica();
  }, [carica]);

  const apriForm = (id) => {
    const info = portali?.[id];
    setEditing(id);
    setEsito(null);
    setErrore('');
    setForm({
      ...emptyForm,
      utente: info?.utente || '',
    });
  };

  const chiudiForm = () => {
    setEditing(null);
    setForm(emptyForm);
    setSalvando(false);
  };

  const salva = async (e) => {
    e.preventDefault();
    if (!editing || salvando) return;
    setSalvando(true);
    setEsito(null);
    setErrore('');
    const body = {
      password_mytaba: form.password_mytaba,
    };
    if (form.utente.trim()) body.utente = form.utente.trim();
    if (form.password) body.password = form.password;
    try {
      const response = await apiFetch(`/api/credenziali-portali/${editing}/`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      });
      const data = await response.json();
      setForm(prev => ({ ...prev, password: '', password_mytaba: '', showPwd: false, showMytaba: false }));
      if (data.status === 'success' && data.loggato) {
        setEsito({ ok: true, messaggio: data.messaggio || 'Accesso riuscito, credenziali salvate.' });
        await carica();
        setEditing(null);
        return;
      }
      setEsito({
        ok: false,
        messaggio: data.messaggio || data.error || 'Accesso non riuscito: credenziali precedenti ripristinate.',
      });
      await carica();
    } catch {
      setForm(prev => ({ ...prev, password: '', password_mytaba: '' }));
      setEsito({ ok: false, messaggio: 'Errore di rete durante la verifica.' });
    } finally {
      setSalvando(false);
    }
  };

  return (
    <div className="tab-page cred-page">
      <header className="tab-header">
        <div>
          <h1>Credenziali portali</h1>
          <p className="tab-sub">
            Aggiorna utente e password di Logista e del portale lotterie. myTaba non salva le password:
            le invia al Mac mini e prova l’accesso (anche OTP, fino a 2 minuti).
          </p>
        </div>
        <button type="button" className="tab-btn" onClick={() => { setCarico(true); carica(); }} disabled={carico || salvando}>
          <RefreshCw size={16} aria-hidden="true" />
          Aggiorna stato
        </button>
      </header>

      {errore && <div className="tab-error">{errore}</div>}
      {esito && (
        <div className={esito.ok ? 'tab-ok' : 'tab-error'}>
          {esito.ok ? '✅ ' : '❌ '}
          {esito.messaggio}
        </div>
      )}

      {carico && !portali ? (
        <p className="tab-empty">Carico stato servizi…</p>
      ) : (
        <div className="cred-grid">
          {PORTALI.map(item => {
            const info = portali?.[item.id] || {};
            const online = !!info.raggiungibile;
            const aperto = editing === item.id;
            return (
              <section key={item.id} className="cred-card">
                <div className="cred-card-head">
                  <KeyRound size={18} aria-hidden="true" />
                  <strong>{item.label}</strong>
                  <span className={`cred-status ${online ? 'is-on' : 'is-off'}`}>
                    {online ? 'Online' : 'Offline'}
                  </span>
                </div>
                <dl className="cred-meta">
                  <div>
                    <dt>Utente</dt>
                    <dd>{info.utente || '—'}</dd>
                  </div>
                  <div>
                    <dt>Password impostata il</dt>
                    <dd>{formatQuando(info.aggiornato_il) || '—'}</dd>
                  </div>
                </dl>
                {!online && info.errore && (
                  <p className="cred-hint">{info.errore}</p>
                )}
                {!aperto ? (
                  <button
                    type="button"
                    className="tab-btn primary"
                    disabled={!online || salvando}
                    onClick={() => apriForm(item.id)}
                  >
                    Cambia credenziali
                  </button>
                ) : (
                  <form className="cred-form" onSubmit={salva}>
                    {salvando && (
                      <p className="cred-wait">
                        <Loader2 size={16} className="cred-spin" aria-hidden="true" />
                        Verifico l’accesso al portale… può richiedere fino a 2 minuti.
                      </p>
                    )}
                    <label>
                      <span>Utente</span>
                      <input
                        type="text"
                        autoComplete="username"
                        value={form.utente}
                        disabled={salvando}
                        onChange={e => setForm(prev => ({ ...prev, utente: e.target.value }))}
                      />
                    </label>
                    <label>
                      <span>Nuova password</span>
                      <div className="cred-pwd">
                        <input
                          type={form.showPwd ? 'text' : 'password'}
                          autoComplete="new-password"
                          value={form.password}
                          disabled={salvando}
                          onChange={e => setForm(prev => ({ ...prev, password: e.target.value }))}
                        />
                        <button
                          type="button"
                          disabled={salvando}
                          onClick={() => setForm(prev => ({ ...prev, showPwd: !prev.showPwd }))}
                          aria-label={form.showPwd ? 'Nascondi password' : 'Mostra password'}
                        >
                          {form.showPwd ? <EyeOff size={17} /> : <Eye size={17} />}
                        </button>
                      </div>
                    </label>
                    <label>
                      <span>Tua password myTaba</span>
                      <div className="cred-pwd">
                        <input
                          type={form.showMytaba ? 'text' : 'password'}
                          autoComplete="current-password"
                          value={form.password_mytaba}
                          disabled={salvando}
                          required
                          onChange={e => setForm(prev => ({ ...prev, password_mytaba: e.target.value }))}
                        />
                        <button
                          type="button"
                          disabled={salvando}
                          onClick={() => setForm(prev => ({ ...prev, showMytaba: !prev.showMytaba }))}
                          aria-label={form.showMytaba ? 'Nascondi password myTaba' : 'Mostra password myTaba'}
                        >
                          {form.showMytaba ? <EyeOff size={17} /> : <Eye size={17} />}
                        </button>
                      </div>
                    </label>
                    <div className="cred-actions">
                      <button type="button" className="tab-btn" disabled={salvando} onClick={chiudiForm}>
                        Annulla
                      </button>
                      <button
                        type="submit"
                        className="tab-btn primary"
                        disabled={salvando || (!form.utente.trim() && !form.password) || !form.password_mytaba}
                      >
                        {salvando ? 'Verifico…' : 'Salva e prova'}
                      </button>
                    </div>
                  </form>
                )}
              </section>
            );
          })}
        </div>
      )}
    </div>
  );
}
