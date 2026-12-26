// DATI NON AGGIORNATI -> TELEGRAM (18/12/2026, chiesto dall'utente: niente banner rosso sul sito, un avviso sul bot).
// Ogni ora legge data_status.json dal sito e rifa' lo stesso controllo che faceva il banner (web/data_status.js): una
// seduta NYSE chiusa manca nei prezzi e mancano meno di 2 ore alla prossima apertura (o e' gia' passata), quindi gli
// ordini di quell'apertura sarebbero decisi su prezzi vecchi. Non serve il giro su GitHub: se i giri sono fermi e' proprio
// questa funzione ad accorgersene.
// Destinatari: le chat che hanno attivato /gapsalert (stesso elenco degli avvisi eToro e dei buchi).
// Un avviso per seduta mancante, e un messaggio quando i dati tornano a posto. Stato in Netlify Blobs ("telegram-alerts").
import { getStore } from "@netlify/blobs";

const SITE = process.env.URL || "https://stockarena.netlify.app";
const TOKEN = process.env.TELEGRAM_KEY;
const H2 = 2 * 3600e3;

// stessa regola del banner: -> {stale, last, expected, missing, generated, next}
export function staleCheck(s, now = Date.now()) {
  const out = { stale: s.status === "stale", last: s.last_session, expected: s.expected_session || null,
                missing: 0, generated: (s.generated || "").slice(0, 16).replace("T", " "), next: s.next_open || null };
  if (!out.stale && Array.isArray(s.calendar) && s.last_session) {
    const done = s.calendar.filter(c => Date.parse(c.ready) <= now);
    const exp = done.length ? done[done.length - 1] : null;
    const nxt = exp && s.calendar.find(c => c.s > exp.s);
    if (exp && exp.s > s.last_session && (!nxt || now >= Date.parse(nxt.open) - H2)) {
      out.stale = true; out.expected = exp.s; out.next = nxt ? nxt.s : out.next;
      out.missing = s.calendar.filter(c => c.s > s.last_session && c.s <= exp.s).length;
    }
  }
  return out;
}

const api = (method, body) => fetch(`https://api.telegram.org/bot${TOKEN}/${method}`, {
  method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body),
}).then(r => r.json());

async function adminChats() {
  const store = getStore({ name: "telegram", consistency: "strong" });
  const chats = [];
  const { blobs } = await store.list();
  for (const b of blobs) {
    const v = await store.get(b.key, { type: "json" });
    if (v && v.gaps) chats.push(b.key);
  }
  return chats;
}

export default async () => {
  if (!TOKEN) return new Response("TELEGRAM_KEY missing", { status: 500 });
  let s;
  try {
    s = await (await fetch(`${SITE}/data_status.json?v=${Date.now()}`)).json();
  } catch (e) {
    console.log(`data_status.json non letto: ${e}`);
    return new Response("no status", { status: 502 });
  }
  const c = staleCheck(s);
  const state = getStore({ name: "telegram-alerts", consistency: "strong" });
  const prev = (await state.get("stale", { type: "json" })) || {};
  let text = null;
  if (c.stale && prev.expected !== c.expected) {
    const miss = c.missing ? ` (${c.missing} session${c.missing > 1 ? "s" : ""} behind)` : "";
    text = `⚠️ <b>DATA NOT UPDATED</b>\nPrices stop at the close of ${c.last}, the session of ${c.expected} is missing${miss}. `
      + `The daily run has not updated the site since ${c.generated} UTC.\n`
      + `Portfolios and the orders for the next open${c.next ? " (" + c.next + ")" : ""} are NOT valid.`;
  } else if (!c.stale && prev.expected) {
    text = `✅ <b>Data updated again</b>: prices now reach the close of ${c.last}.`;
  }
  if (!text) return new Response(c.stale ? "stale, already sent" : "ok");
  const chats = await adminChats();
  let n = 0;
  for (const chat of chats) {
    const r = await api("sendMessage", { chat_id: chat, text, parse_mode: "HTML", disable_web_page_preview: true });
    if (r.ok) n++; else console.log(`chat ${chat}: ${JSON.stringify(r).slice(0, 200)}`);
  }
  await state.setJSON("stale", c.stale ? { expected: c.expected, sent: new Date().toISOString() } : {});
  console.log(`${c.stale ? "stale" : "back"}: ${n}/${chats.length} chat`);
  return new Response(`sent ${n}`);
};

export const config = { schedule: "20 * * * *" };
