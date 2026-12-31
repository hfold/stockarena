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

// 31/12 VALUTAZIONI DI CLAUDE SUL PC (chiesto dall'utente: sapere dopo le 13 se il giro e' andato). run_eval.ps1 manda
// un battito alla funzione del bot (?evalbeat=1): started all'inizio, ok / fail alla fine. Nei giorni del task (lun-ven,
// ora di Roma): dalle 14 avvisa se il giro del pomeriggio non e' partito (PC spento o sospeso), dalle 15 se e' partito ma
// non e' finito. Un avviso per tipo al giorno; ok e fail li comunica gia' il PC (messaggio o avviso).
const EVAL_FROM = "2027-01-01";     // primo giorno col battito (il giro del 31/12 e' partito prima che esistesse)
export function evalCheck(beat, now = new Date()) {
  const p = Object.fromEntries(new Intl.DateTimeFormat("en-CA", { timeZone: "Europe/Rome", year: "numeric",
    month: "2-digit", day: "2-digit", hour: "2-digit", hour12: false, weekday: "short" })
    .formatToParts(now).map(x => [x.type, x.value]));
  const day = `${p.year}-${p.month}-${p.day}`, hour = Number(p.hour) % 24;
  if (day < EVAL_FROM || ["Sat", "Sun"].includes(p.weekday) || hour < 14) return null;
  const pm = beat && beat.day === day && beat.slot === "pm";
  if (!pm) return { day, kind: "missing", text: `⚠️ <b>Claude evaluations</b>: the 13:00 run on the PC did not start today `
    + `(${day}). Is the PC on? Signals not rated before the next open stay empty.` };
  if (beat.status === "started" && hour >= 15) return { day, kind: "stuck", text: `⚠️ <b>Claude evaluations</b>: the 13:00 `
    + `run started but has not finished after 2 hours (${day}). Check the PC or the log in stock_arena_eval_logs.` };
  return null;
}

async function evalWatch(state) {
  const e = evalCheck(await state.get("claude-eval", { type: "json" }));
  if (!e) return null;
  const sent = (await state.get("claude-eval-alert", { type: "json" })) || {};
  if (sent[e.kind] === e.day) return null;
  await state.setJSON("claude-eval-alert", { ...sent, [e.kind]: e.day });
  return e.text;
}

async function send(text) {
  const chats = await adminChats();
  let n = 0;
  for (const chat of chats) {
    const r = await api("sendMessage", { chat_id: chat, text, parse_mode: "HTML", disable_web_page_preview: true });
    if (r.ok) n++; else console.log(`chat ${chat}: ${JSON.stringify(r).slice(0, 200)}`);
  }
  return [n, chats.length];
}

export default async () => {
  if (!TOKEN) return new Response("TELEGRAM_KEY missing", { status: 500 });
  try {
    const t = await evalWatch(getStore({ name: "telegram-alerts", consistency: "strong" }));
    if (t) console.log(`valutazioni di Claude: avviso a ${(await send(t)).join("/")} chat`);
  } catch (e) {
    console.log(`controllo delle valutazioni non riuscito: ${e}`);
  }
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
  const [n, nchats] = await send(text);
  await state.setJSON("stale", c.stale ? { expected: c.expected, sent: new Date().toISOString() } : {});
  console.log(`${c.stale ? "stale" : "back"}: ${n}/${nchats} chat`);
  return new Response(`sent ${n}`);
};

export const config = { schedule: "20 * * * *" };
