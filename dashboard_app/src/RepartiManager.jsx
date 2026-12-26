import { useState, useEffect, useRef } from 'react';
import { Plus, Edit2, Save, X, Trash2, Loader2, AlertCircle, Tag } from 'lucide-react';
import { apiFetch } from './api';

function parsePct(value) {
  const text = String(value ?? '').trim().replace(',', '.');
  if (!text) return 0;
  const pct = Number(text);
  if (!Number.isFinite(pct)) return null;
  return pct;
}

export default function RepartiManager() {
  const [departments, setDepartments] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [newName, setNewName] = useState('');
  const [newPct, setNewPct] = useState('');
  const [adding, setAdding] = useState(false);
  const [editingId, setEditingId] = useState(null);
  const [editName, setEditName] = useState('');
  const [pctDraft, setPctDraft] = useState({});
  const [savingPctId, setSavingPctId] = useState(null);
  const pctTimers = useRef({});

  const fetchDepts = () => {
    apiFetch('/api/departments/')
      .then(r => r.json())
      .then(d => {
        if (d.status === 'success') {
          setDepartments(d.data);
          setPctDraft({});
        }
      })
      .catch(() => setError('Errore di rete.'))
      .finally(() => setLoading(false));
  };

  useEffect(() => { fetchDepts(); }, []);

  const handleAdd = () => {
    const name = newName.trim().toUpperCase();
    if (!name) return;
    const utilePct = parsePct(newPct);
    if (utilePct == null || utilePct < 0 || utilePct > 100) {
      setError('La percentuale utile deve essere tra 0 e 100.');
      return;
    }
    setAdding(true);
    apiFetch('/api/departments/create/', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name, utile_pct: utilePct }),
    })
      .then(r => r.json())
      .then(d => {
        if (d.status === 'success') {
          setNewName('');
          setNewPct('');
          fetchDepts();
        } else setError(d.error);
      })
      .catch(() => setError('Errore di rete.'))
      .finally(() => setAdding(false));
  };

  const handleSaveEdit = (id) => {
    const name = editName.trim().toUpperCase();
    if (!name) return;
    apiFetch(`/api/departments/update/${id}/`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name }),
    })
      .then(r => r.json())
      .then(d => { if (d.status === 'success') { setEditingId(null); fetchDepts(); } else setError(d.error); })
      .catch(() => setError('Errore di rete.'));
  };

  const handleSavePct = (dept, rawValue) => {
    const raw = rawValue ?? pctDraft[dept.id];
    if (raw == null) return;
    const utilePct = parsePct(raw);
    if (utilePct == null || utilePct < 0 || utilePct > 100) {
      setError('La percentuale utile deve essere tra 0 e 100.');
      setPctDraft((prev) => {
        const next = { ...prev };
        delete next[dept.id];
        return next;
      });
      return;
    }
    if (Number(dept.utile_pct || 0) === utilePct) {
      setPctDraft((prev) => {
        const next = { ...prev };
        delete next[dept.id];
        return next;
      });
      return;
    }
    if (pctTimers.current[dept.id]) {
      clearTimeout(pctTimers.current[dept.id]);
      delete pctTimers.current[dept.id];
    }
    setSavingPctId(dept.id);
    apiFetch(`/api/departments/update/${dept.id}/`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ utile_pct: utilePct }),
    })
      .then(r => r.json())
      .then(d => {
        if (d.status === 'success') fetchDepts();
        else setError(d.error);
      })
      .catch(() => setError('Errore di rete.'))
      .finally(() => setSavingPctId(null));
  };

  const handleDelete = (id, name) => {
    if (!window.confirm(`Eliminare il reparto "${name}"?`)) return;
    apiFetch(`/api/departments/delete/${id}/`, { method: 'DELETE' })
      .then(r => r.json())
      .then(d => { if (d.status === 'success') fetchDepts(); else setError(d.error); })
      .catch(() => setError('Errore di rete.'));
  };

  const inputStyle = {
    padding: '0.5rem 0.75rem',
    background: 'var(--bg-dark)',
    border: '1px solid var(--border)',
    color: 'white',
    borderRadius: '6px',
    fontSize: '0.9rem',
  };

  const btnStyle = (variant = 'primary') => ({
    display: 'flex', alignItems: 'center', gap: '0.35rem',
    padding: '0.5rem 1rem',
    background: variant === 'primary' ? 'var(--accent)' : variant === 'danger' ? 'transparent' : 'transparent',
    color: variant === 'danger' ? 'var(--danger)' : variant === 'primary' ? 'white' : 'var(--accent)',
    border: variant === 'primary' ? 'none' : `1px solid ${variant === 'danger' ? 'var(--danger)' : 'var(--accent)'}`,
    borderRadius: '6px', cursor: 'pointer', fontSize: '0.85rem', fontWeight: '600',
  });

  return (
    <div style={{ maxWidth: '760px', margin: '0 auto' }}>
      <h1 style={{ marginBottom: '0.5rem' }}>Gestione Reparti</h1>
      <p style={{ color: 'var(--text-muted)', marginBottom: '2rem', fontSize: '0.9rem' }}>
        I reparti vengono aggiunti automaticamente ad ogni acquisizione. Imposta la % di utile: in dashboard l&apos;utile è il venduto del reparto moltiplicato per questa percentuale.
      </p>

      {error && (
        <div style={{ background: 'rgba(239,68,68,0.1)', border: '1px solid var(--danger)', padding: '0.75rem 1rem', borderRadius: '8px', color: 'var(--danger)', marginBottom: '1.5rem', display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
          <AlertCircle size={18} /> {error}
          <button onClick={() => setError(null)} style={{ marginLeft: 'auto', background: 'transparent', border: 'none', color: 'var(--danger)', cursor: 'pointer' }}><X size={16} /></button>
        </div>
      )}

      <div className="reparti-add-row">
        <input
          style={{ ...inputStyle, flex: 1 }}
          placeholder="Nome nuovo reparto (es. TABACCHI)"
          value={newName}
          onChange={e => setNewName(e.target.value.toUpperCase())}
          onKeyDown={e => e.key === 'Enter' && handleAdd()}
        />
        <label className="reparti-pct-field">
          <input
            style={{ ...inputStyle, width: '5.5rem' }}
            inputMode="decimal"
            placeholder="0"
            aria-label="Percentuale utile nuovo reparto"
            value={newPct}
            onChange={e => setNewPct(e.target.value)}
            onKeyDown={e => e.key === 'Enter' && handleAdd()}
          />
          <span>% utile</span>
        </label>
        <button onClick={handleAdd} disabled={adding || !newName.trim()} style={btnStyle()}>
          {adding ? <Loader2 size={16} className="spin" /> : <Plus size={16} />}
          Aggiungi
        </button>
      </div>

      <div style={{ background: 'var(--bg-card)', border: '1px solid var(--border)', borderRadius: '12px', overflow: 'hidden' }}>
        {loading ? (
          <div style={{ padding: '2rem', textAlign: 'center', color: 'var(--text-muted)' }}>Caricamento…</div>
        ) : departments.length === 0 ? (
          <div style={{ padding: '2rem', textAlign: 'center', color: 'var(--text-muted)' }}>
            Nessun reparto. Aggiungine uno sopra.
          </div>
        ) : (
          <>
            <div className="reparti-list-head">
              <span>Reparto</span>
              <span>% Utile</span>
            </div>
            {departments.map((dept, i) => (
              <div
                key={dept.id}
                className="reparti-list-row"
                style={{
                  borderBottom: i < departments.length - 1 ? '1px solid var(--border)' : 'none',
                }}
              >
                <Tag size={16} color="var(--accent)" style={{ flexShrink: 0 }} />

                {editingId === dept.id ? (
                  <>
                    <input
                      style={{ ...inputStyle, flex: 1 }}
                      value={editName}
                      onChange={e => setEditName(e.target.value.toUpperCase())}
                      onKeyDown={e => { if (e.key === 'Enter') handleSaveEdit(dept.id); if (e.key === 'Escape') setEditingId(null); }}
                      autoFocus
                    />
                    <button onClick={() => handleSaveEdit(dept.id)} style={btnStyle('secondary')}>
                      <Save size={15} /> Salva
                    </button>
                    <button onClick={() => setEditingId(null)} style={{ background: 'transparent', border: 'none', color: 'var(--text-muted)', cursor: 'pointer' }}>
                      <X size={18} />
                    </button>
                  </>
                ) : (
                  <>
                    <span className="reparti-list-name">{dept.name}</span>
                    <label className="reparti-pct-field">
                      <input
                        style={{ ...inputStyle, width: '5.5rem' }}
                        inputMode="decimal"
                        aria-label={`Percentuale utile ${dept.name}`}
                        value={pctDraft[dept.id] ?? String(Number(dept.utile_pct || 0))}
                        onChange={e => {
                          const value = e.target.value;
                          setPctDraft((prev) => ({ ...prev, [dept.id]: value }));
                          if (pctTimers.current[dept.id]) clearTimeout(pctTimers.current[dept.id]);
                          pctTimers.current[dept.id] = setTimeout(() => handleSavePct(dept, value), 450);
                        }}
                        onBlur={(e) => handleSavePct(dept, e.target.value)}
                        onKeyDown={e => { if (e.key === 'Enter') e.currentTarget.blur(); }}
                        disabled={savingPctId === dept.id}
                      />
                      <span>%</span>
                    </label>
                    <button onClick={() => { setEditingId(dept.id); setEditName(dept.name); }} style={{ background: 'transparent', border: 'none', color: 'var(--text-muted)', cursor: 'pointer' }}>
                      <Edit2 size={16} />
                    </button>
                    <button onClick={() => handleDelete(dept.id, dept.name)} style={{ background: 'transparent', border: 'none', color: 'var(--danger)', cursor: 'pointer' }}>
                      <Trash2 size={16} />
                    </button>
                  </>
                )}
              </div>
            ))}
          </>
        )}
      </div>

      <p style={{ color: 'var(--text-muted)', fontSize: '0.8rem', marginTop: '1rem' }}>
        {departments.length} reparti in archivio
      </p>
    </div>
  );
}
