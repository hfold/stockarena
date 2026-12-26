// ORDINI eToro DEMO DOPO L'APERTURA (01/12/2026). eToro esegue molti titoli anche fuori orario e non accetta ordini
// programmati per l'apertura: inviati col giro notturno si comprava in pre-market con spread largo (l'1/12 CIEN pagata
// +4% sulla chiusura e subito -1.5%). Questa funzione avvia su GitHub il giro "solo eToro" (mode=etoro, ~1 minuto)
// 10-40 minuti dopo l'apertura NYSE.
// Gira alle 13:45 e alle 14:45 UTC perche' l'ora legale americana sposta l'apertura (13:30 UTC d'estate, 14:30
// d'inverno): l'orario vero di oggi lo legge dal calendario NYSE che il sito pubblica (data_status.json, dalla libreria
// exchange_calendars: festivi e chiusure anticipate inclusi); dei due avvii parte solo quello nella finestra.
// Il codice Python ricontrolla comunque la finestra di mercato prima di ogni invio (src/execute/etoro_demo.py).
// repo dove gira il workflow (26/12: il codice pubblico; i dati restano nel repo privato): GITHUB_REPO su Netlify
const REPO = process.env.GITHUB_REPO || "hfold/stock_arena";
const WORKFLOW = "daily.yml";
const SITE = process.env.URL || "https://stockarena.netlify.app";
const MIN_AFTER = 10, MAX_AFTER = 40;               // minuti dall'apertura

export default async () => {
  const now = new Date();
  let cal = [];
  try {
    const st = await (await fetch(`${SITE}/data_status.json?v=${now.getTime()}`)).json();
    cal = st.calendar || [];
  } catch (e) {
    console.log(`data_status.json non letto: ${e}`);
    return new Response("no calendar", { status: 502 });
  }
  const today = now.toISOString().slice(0, 10);
  const s = cal.find(x => (x.open || "").slice(0, 10) === today);
  if (!s) {
    console.log(`${today}: nessuna seduta NYSE, niente ordini`);
    return new Response("no session");
  }
  const mins = (now - new Date(s.open)) / 60000;
  if (mins < MIN_AFTER || mins > MAX_AFTER) {
    console.log(`${today}: apertura ${s.open}, ${mins.toFixed(0)} minuti -> fuori finestra (l'altro avvio di oggi)`);
    return new Response("outside window");
  }
  const token = process.env.GITHUB_KEY;
  if (!token) {
    console.log("GITHUB_KEY mancante: nessun avvio");
    return new Response("missing GITHUB_KEY", { status: 500 });
  }
  const r = await fetch(`https://api.github.com/repos/${REPO}/actions/workflows/${WORKFLOW}/dispatches`, {
    method: "POST",
    headers: { Authorization: `Bearer ${token}`, Accept: "application/vnd.github+json",
               "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "stockarena-dispatch" },
    body: JSON.stringify({ ref: "main", inputs: { mode: "etoro" } }),
  });
  const txt = r.status === 204 ? "" : await r.text();
  console.log(`dispatch etoro (apertura ${s.open}, +${mins.toFixed(0)} min): HTTP ${r.status} ${txt.slice(0, 300)}`);
  return new Response(`dispatch etoro: ${r.status}`, { status: r.status === 204 ? 200 : 502 });
};

export const config = { schedule: "45 13,14 * * 1-5" };
