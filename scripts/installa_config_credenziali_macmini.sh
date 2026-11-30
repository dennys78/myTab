#!/bin/bash
# Installa GET|POST /config/credenziali su portale (3500) e logista (3501).
# Sul Mac mini:
#   bash ~/installa_config_credenziali.sh
# oppure copia questo file in ~/assistente-browser e avvialo da lì.
set -euo pipefail
DIR="${HOME}/assistente-browser"
cd "$DIR"
TS=$(date +%Y%m%d-%H%M%S)
cp server.js "server.js.bak-cred-$TS"
cp logista.js "logista.js.bak-cred-$TS"
echo "Backup: server.js.bak-cred-$TS  logista.js.bak-cred-$TS"

# ---------- modulo ----------
cat > config_credenziali.js << 'EOF'
'use strict';
const fs = require('fs');

function leggiEnv(envPath) {
  const out = {};
  if (!fs.existsSync(envPath)) return out;
  for (const l of fs.readFileSync(envPath, 'utf8').split(/\r?\n/)) {
    const m = l.match(/^\s*([A-Z0-9_]+)\s*=\s*(.*?)\s*$/);
    if (m) out[m[1]] = m[2].replace(/^["']|["']$/g, '');
  }
  return out;
}

function scriviEnvChiavi(envPath, aggiornamenti) {
  const raw = fs.existsSync(envPath) ? fs.readFileSync(envPath, 'utf8') : '';
  const linee = raw.length ? raw.split(/\r?\n/) : [];
  const visti = new Set();
  const out = linee.map((l) => {
    const m = l.match(/^\s*([A-Z0-9_]+)\s*=/);
    if (!m) return l;
    const k = m[1];
    if (!(k in aggiornamenti)) return l;
    visti.add(k);
    return `${k}=${aggiornamenti[k]}`;
  });
  for (const [k, v] of Object.entries(aggiornamenti)) {
    if (!visti.has(k)) out.push(`${k}=${v}`);
  }
  let testo = out.join('\n');
  if (!testo.endsWith('\n')) testo += '\n';
  fs.writeFileSync(envPath, testo, 'utf8');
}

function isoOra() {
  const d = new Date();
  const pad = (n) => String(n).padStart(2, '0');
  const off = -d.getTimezoneOffset();
  const sign = off >= 0 ? '+' : '-';
  const oh = pad(Math.floor(Math.abs(off) / 60));
  const om = pad(Math.abs(off) % 60);
  return (
    `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}` +
    `T${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}` +
    `${sign}${oh}:${om}`
  );
}

function creaGestori(opts) {
  const {
    envPath, userKey, passKey, metaKey, getEnv, onRuntime, resetSessione, provaLogin,
  } = opts;

  async function getHandler() {
    const e = getEnv();
    const file = leggiEnv(envPath);
    return {
      utente: String(e[userKey] || file[userKey] || '').trim(),
      aggiornato_il: file[metaKey] || null,
    };
  }

  async function postHandler(body) {
    const b = body && typeof body === 'object' ? body : {};
    const filePrima = leggiEnv(envPath);
    const e = getEnv();
    const userPrima = String(e[userKey] || filePrima[userKey] || '');
    const passPrima = String(e[passKey] || filePrima[passKey] || '');
    const metaPrima = filePrima[metaKey] || '';

    const hasUser = b.utente != null && String(b.utente).trim() !== '';
    const hasPass = b.password != null && String(b.password) !== '';
    if (!hasUser && !hasPass) {
      return { ok: false, errore: 'Indica almeno utente o password.' };
    }

    const userNuovo = hasUser ? String(b.utente).trim() : userPrima;
    const passNuovo = hasPass ? String(b.password) : passPrima;
    if (!userNuovo || !passNuovo) {
      return { ok: false, errore: 'Utente e password devono essere entrambi impostati.' };
    }

    const quando = isoOra();
    try {
      scriviEnvChiavi(envPath, {
        [userKey]: userNuovo,
        [passKey]: passNuovo,
        [metaKey]: quando,
      });
      e[userKey] = userNuovo;
      e[passKey] = passNuovo;
      if (typeof onRuntime === 'function') onRuntime(userNuovo, passNuovo);
      if (typeof resetSessione === 'function') await resetSessione();
      const ok = await provaLogin();
      if (ok) {
        return { ok: true, loggato: true, utente: userNuovo, aggiornato_il: quando };
      }
      scriviEnvChiavi(envPath, {
        [userKey]: userPrima,
        [passKey]: passPrima,
        [metaKey]: metaPrima,
      });
      e[userKey] = userPrima;
      e[passKey] = passPrima;
      if (typeof onRuntime === 'function') onRuntime(userPrima, passPrima);
      if (typeof resetSessione === 'function') await resetSessione();
      return {
        ok: true,
        loggato: false,
        utente: userPrima,
        aggiornato_il: metaPrima || null,
        errore: 'Accesso non riuscito: credenziali precedenti ripristinate.',
      };
    } catch (err) {
      try {
        scriviEnvChiavi(envPath, {
          [userKey]: userPrima,
          [passKey]: passPrima,
          [metaKey]: metaPrima,
        });
        e[userKey] = userPrima;
        e[passKey] = passPrima;
        if (typeof onRuntime === 'function') onRuntime(userPrima, passPrima);
        if (typeof resetSessione === 'function') await resetSessione();
      } catch (_) {}
      return {
        ok: false,
        errore: String(err && err.message ? err.message : err).slice(0, 300),
        utente: userPrima,
        aggiornato_il: metaPrima || null,
      };
    }
  }

  return { getHandler, postHandler };
}

module.exports = { creaGestori, leggiEnv, scriviEnvChiavi, isoOra };
EOF
node --check config_credenziali.js
echo "OK config_credenziali.js"

# ---------- patch server.js + logista.js ----------
node << 'PATCH'
const fs = require('fs');

function fail(msg) { console.error('ERRORE:', msg); process.exit(1); }

// ===== server.js =====
{
  let s = fs.readFileSync('server.js', 'utf8');
  if (s.includes("require('./config_credenziali')")) {
    console.log('server.js: già patchato, salto');
  } else {
    const oldUser = 'const USER = env.PORTALE_USER, PASS = env.PORTALE_PASS, OTP_URL = env.OTP_URL;';
    if (!s.includes(oldUser)) fail('riga USER/PASS non trovata in server.js');
    s = s.replace(oldUser,
      "let USER = env.PORTALE_USER, PASS = env.PORTALE_PASS;\n" +
      "const OTP_URL = env.OTP_URL;\n" +
      "const { creaGestori: creaGestoriCred } = require('./config_credenziali');\n" +
      "let gestoriCred;"
    );

    const anchor = 'http.createServer(async (req, res) => {';
    if (!s.includes(anchor)) fail('http.createServer non trovato in server.js');
    if ((s.match(/http\.createServer/g) || []).length !== 1) fail('più di un createServer in server.js');

    const init = `
gestoriCred = creaGestoriCred({
  envPath: path.join(__dirname, '.env'),
  userKey: 'PORTALE_USER',
  passKey: 'PORTALE_PASS',
  metaKey: 'PORTALE_CREDENZIALI_AGGIORNATO_IL',
  getEnv: () => env,
  onRuntime: (u, p) => { USER = u; PASS = p; env.PORTALE_USER = u; env.PORTALE_PASS = p; },
  resetSessione: async () => {
    try { if (ctx) await ctx.close(); } catch (e) {}
    ctx = null; page = null;
  },
  provaLogin: async () => {
    const p = await assicuraAccesso();
    return !!p;
  },
});

`;
    s = s.replace(anchor, init + anchor);

    const routes = `    if (req.method === 'GET' && url === '/config/credenziali') return send(200, await gestoriCred.getHandler());
    if (req.method === 'POST' && url === '/config/credenziali') return send(200, await inFila(() => gestoriCred.postHandler(dati)));
`;
    const marker = "    send(404, { errore: 'percorso' });";
    if (!s.includes(marker)) fail('marker 404 percorso non trovato');
    s = s.replace(marker, routes + marker);

    fs.writeFileSync('server.js', s);
    console.log('OK patch server.js');
  }
}

// ===== logista.js =====
{
  let s = fs.readFileSync('logista.js', 'utf8');
  if (s.includes("require('./config_credenziali')")) {
    console.log('logista.js: già patchato, salto');
  } else {
    const afterApi = 'const API_KEY = env.API_KEY;';
    if (!s.includes(afterApi)) fail('API_KEY non trovata in logista.js');
    s = s.replace(afterApi,
      afterApi + "\n" +
      "const { creaGestori: creaGestoriCred } = require('./config_credenziali');\n" +
      "let gestoriCred;"
    );

    const anchor = 'function rispondi(res, code, obj) {';
    if (!s.includes(anchor)) fail('rispondi() non trovata in logista.js');
    const init = `
gestoriCred = creaGestoriCred({
  envPath: path.join(DIR, '.env'),
  userKey: 'LOGISTA_USER',
  passKey: 'LOGISTA_PASS',
  metaKey: 'LOGISTA_CREDENZIALI_AGGIORNATO_IL',
  getEnv: () => env,
  onRuntime: (u, p) => { env.LOGISTA_USER = u; env.LOGISTA_PASS = p; },
  resetSessione: async () => {
    try { if (ctx) await ctx.close(); } catch (e) {}
    ctx = null; page = null;
  },
  provaLogin: async () => {
    try { await assicuraAccesso(); return true; }
    catch (e) { log('prova login fallita', e.message); return false; }
  },
});

`;
    s = s.replace(anchor, init + anchor);

    const oldRotte = `    const rotte = {
      'GET /logista/stato': stato,
      'POST /logista/carica': () => carica(body),
      'POST /logista/svuota': svuotaProposta,
      'POST /logista/riepilogo': riepilogo,
      'POST /logista/invia': () => invia(body),
    };`;
    const newRotte = `    const rotte = {
      'GET /logista/stato': stato,
      'POST /logista/carica': () => carica(body),
      'POST /logista/svuota': svuotaProposta,
      'POST /logista/riepilogo': riepilogo,
      'POST /logista/invia': () => invia(body),
      'GET /config/credenziali': () => gestoriCred.getHandler(),
      'POST /config/credenziali': () => gestoriCred.postHandler(body),
    };`;
    if (!s.includes(oldRotte)) fail('blocco rotte non trovato in logista.js');
    s = s.replace(oldRotte, newRotte);

    fs.writeFileSync('logista.js', s);
    console.log('OK patch logista.js');
  }
}

require('child_process').execSync('node --check server.js', { stdio: 'inherit' });
require('child_process').execSync('node --check logista.js', { stdio: 'inherit' });
console.log('OK node --check');
PATCH

# ---------- riavvio ----------
echo "Riavvio servizi…"
restarted=0
shopt -s nullglob
for plist in \
  "$HOME/Library/LaunchAgents/"*assistente* \
  "$HOME/Library/LaunchAgents/"*portale* \
  "$HOME/Library/LaunchAgents/"*logista* \
  "$HOME/Library/LaunchAgents/"*browser*
do
  [ -f "$plist" ] || continue
  label=$(basename "$plist" .plist)
  echo "launchctl kickstart -k gui/$(id -u)/$label"
  launchctl kickstart -k "gui/$(id -u)/$label" 2>/dev/null && restarted=1 || true
done
shopt -u nullglob

if [ "$restarted" -eq 0 ]; then
  echo "Nessun LaunchAgent trovato: riavvio manuale dei processi node."
  mkdir -p log
  for port in 3500 3501; do
    pid=$(lsof -nP -iTCP:$port -sTCP:LISTEN -t 2>/dev/null | head -1 || true)
    if [ -n "${pid:-}" ]; then
      echo "kill $pid (porta $port)"
      kill "$pid" || true
    fi
  done
  sleep 1
  nohup node server.js >> log/server.log 2>&1 &
  echo "server.js PID $!"
  nohup node logista.js >> log/logista.log 2>&1 &
  echo "logista.js PID $!"
fi

sleep 2
KEY=$(grep -E '^API_KEY=' .env | head -1 | cut -d= -f2- | tr -d '"' | tr -d "'")
echo "Test GET…"
curl -sS -m 10 -H "x-api-key: $KEY" http://127.0.0.1:3501/config/credenziali; echo
curl -sS -m 10 -H "x-api-key: $KEY" http://127.0.0.1:3500/config/credenziali; echo
echo "Fatto. Se vedi utente/aggiornato_il (non 404), in myTaba premi Aggiorna stato."
