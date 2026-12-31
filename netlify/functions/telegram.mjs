// BOT TELEGRAM @stockarena_bot (29/11/2026): webhook di Telegram su una Netlify Function, cosi' i comandi hanno
// risposta subito senza un server sempre acceso. Gli iscritti stanno in Netlify Blobs: {chat_id: {pids: [...]}}.
//   Telegram -> POST (header X-Telegram-Bot-Api-Secret-Token)   comandi e pulsanti
//   giro notturno (src/notify/telegram_notify.py) -> GET ?subs=1 / POST ?subs=1 (header X-Secret)   iscritti / rimozioni
//   valutazioni di Claude sul PC (run_eval.ps1)   -> POST ?evalbeat=1 (header X-Secret)  battito, letto da stale-watch
// La chiave segreta e' derivata dal token (sha256), quindi non serve una seconda variabile: basta TELEGRAM_KEY
// nelle variabili d'ambiente di Netlify. Di ogni utente si salva solo l'id della chat e i portafogli scelti.
import { getStore } from "@netlify/blobs";
import { createHash } from "node:crypto";

const TOKEN = process.env.TELEGRAM_KEY;
const SECRET = () => createHash("sha256").update("stockarena:" + TOKEN).digest("hex").slice(0, 40);
const api = (method, body) => fetch(`https://api.telegram.org/bot${TOKEN}/${method}`, {
  method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body),
}).then(r => r.json());
const esc = s => String(s ?? "").replace(/[&<>]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" }[c]));

async function sitePortfolios(origin) {
  const r = await fetch(`${origin}/portfolios.json?v=${Date.now()}`);
  const j = await r.json();
  return j.portfolios.map(p => ({ id: p.id, name: p.name.split(" — ")[0], pending: p.pending || null,
    holdings: p.holdings || [], live: (p.live || []).slice(-6), start: (p.live || [])[0]?.date, perf: p.perf_live || {} }));
}

async function getSubs(store, chat) {
  return (await store.get(String(chat), { type: "json" })) || { pids: [] };
}

function keyboard(pfs, pids) {
  const rows = [];
  for (let i = 0; i < pfs.length; i += 2) {
    rows.push(pfs.slice(i, i + 2).map(p => ({
      text: (pids.includes(p.id) ? "✅ " : "") + p.name, callback_data: "t:" + p.id,
    })));
  }
  return { inline_keyboard: rows };
}

function findPf(pfs, q) {
  q = (q || "").trim().toLowerCase();
  if (!q) return null;
  return pfs.find(p => p.id.toLowerCase() === q) || pfs.find(p => p.name.toLowerCase() === q)
    || pfs.find(p => p.name.toLowerCase().includes(q)) || null;
}

function ordersText(pfs, pids, status) {
  const mine = pfs.filter(p => pids.includes(p.id));
  if (!mine.length) return "You are not following any portfolio yet: tap /portfolios.";
  const lines = [];
  if (status && status.status === "stale") lines.push(`⚠️ <b>DATA NOT UPDATED</b>: prices stop at ${esc(status.last_session)}. Orders are NOT valid for the next open.\n`);
  const asof = mine.map(p => p.pending?.asof).find(Boolean) || status?.last_session;
  const next = mine.map(p => p.pending?.date).find(Boolean) || status?.next_open;
  lines.push(`<b>Next open ${esc(next)}</b> · signals at the close of ${esc(asof)}`);
  for (const p of mine) {
    const b = (p.pending?.buy || []).map(x => x.ticker), s = (p.pending?.sell || []).map(x => x.ticker);
    lines.push(`\n<b>${esc(p.name)}</b>` + (b.length || s.length
      ? (b.length ? `\n  BUY ${esc(b.join(", "))}` : "") + (s.length ? `\n  SELL ${esc(s.join(", "))}` : "")
      : "\n  no orders"));
  }
  return lines.join("\n");
}

const pct = v => v == null || isNaN(v) ? "-" : `${v >= 0 ? "+" : ""}${(+v).toFixed(1)}%`;

function holdingsText(pfs, pids) {
  const mine = pfs.filter(p => pids.includes(p.id));
  if (!mine.length) return "You are not following any portfolio yet: tap /portfolios.";
  return mine.map(p => {
    const h = [...p.holdings].sort((a, b) => (b.value || 0) - (a.value || 0));
    const tot = h.reduce((s, x) => s + (x.value || 0), 0) || 1;
    const rows = h.map(x => `  ${esc(x.ticker)} ${pct(x.ret_live)} · ${Math.round((x.value || 0) / tot * 100)}% · since ${esc((x.buy_date || "").slice(5))}`);
    return `<b>${esc(p.name)}</b> · ${h.length} position${h.length === 1 ? "" : "s"}\n` + (rows.join("\n") || "  all in cash");
  }).join("\n\n") + "\n\n<i>return since purchase · weight · purchase date</i>";
}

function perfText(pfs, pids) {
  const mine = pfs.filter(p => pids.includes(p.id));
  if (!mine.length) return "You are not following any portfolio yet: tap /portfolios.";
  return mine.map(p => {
    const L = p.live, last = L[L.length - 1];
    if (!last) return `<b>${esc(p.name)}</b>\n  no data yet`;
    const w0 = L.length >= 6 ? L[L.length - 6] : null;
    const wk = k => (w0 && w0[k] ? (last[k] / w0[k] - 1) * 100 : null);
    return `<b>${esc(p.name)}</b>\n`
      + `  last session (${esc(last.date.slice(5))}) ${pct(last.day_port)} · SPY ${pct(last.day_bench)}\n`
      + `  last week ${pct(wk("port"))} · SPY ${pct(wk("bench"))}\n`
      + `  since start (${esc((p.start || "").slice(5))}) ${pct(p.perf.real)} · SPY ${pct(p.perf.bench)}`
      + (p.perf.trades ? `\n  trades: ${p.perf.trades.n}${p.perf.trades.open ? ` (${p.perf.trades.open} open)` : ""} avg ${pct(p.perf.trades.avg)} · SPY same days ${pct(p.perf.trades.bench)}` : "");
  }).join("\n\n");
}

// INDICATORI DI BILANCIO (04/12): il testo lo scrive il giro notturno in data_status.json (gaps_message,
// src/orchestrate/data_status.py), lo stesso che arriva con l'avviso notturno a chi ha attivato /gapsalert
// alert=true: i soli buchi APERTI (gaps_alert, quello dell'avviso notturno; null = nessuno)
async function gapsText(origin, alert = false) {
  try {
    const s = await (await fetch(`${origin}/data_status.json?v=${Date.now()}`)).json();
    if (alert && "gaps_alert" in s) return s.gaps_alert
      || "No open gaps on the financial indicators and every session saved in the input history right now.";
    if (!alert && s.gaps_message) return s.gaps_message;
  } catch (e) { /* sotto */ }
  return "Financial indicators not available right now: try again after the next daily run.";
}

const HELP = "I send you, before the US open, the orders of the portfolios you follow.\n\n"
  + "/portfolios - pick the portfolios to follow (tap to follow / unfollow)\n"
  + "/mine - what you follow\n/orders - next-open orders of your portfolios, now\n"
  + "/holdings - open positions of your portfolios\n/perf - last session, last week and since start vs SPY\n"
  + "/follow NAME, /unfollow NAME - same as the buttons";

async function handle(upd, store, origin) {
  if (upd.callback_query) {
    const q = upd.callback_query, chat = q.message.chat.id;
    const pfs = await sitePortfolios(origin);
    const pid = (q.data || "").replace(/^t:/, "");
    const sub = await getSubs(store, chat);
    const on = !sub.pids.includes(pid);
    sub.pids = on ? [...sub.pids, pid] : sub.pids.filter(x => x !== pid);
    await store.setJSON(String(chat), sub);
    const p = pfs.find(x => x.id === pid);
    await api("answerCallbackQuery", { callback_query_id: q.id, text: `${on ? "Following" : "Stopped"} ${p ? p.name : pid}` });
    await api("editMessageReplyMarkup", { chat_id: chat, message_id: q.message.message_id, reply_markup: keyboard(pfs, sub.pids) });
    return;
  }
  const m = upd.message;
  if (!m || !m.text) return;
  const chat = m.chat.id;
  const [cmd0, ...rest] = m.text.trim().split(/\s+/);
  const cmd = cmd0.toLowerCase().replace(/@.*$/, "");
  const arg = rest.join(" ");
  const send = (text, extra = {}) => api("sendMessage", { chat_id: chat, text, parse_mode: "HTML", disable_web_page_preview: true, ...extra });
  const pfs = await sitePortfolios(origin);
  const sub = await getSubs(store, chat);
  if (cmd === "/start") {
    const p = findPf(pfs, arg.replace(/_/g, " "));      // t.me/stockarena_bot?start=<id portafoglio>
    if (p && !sub.pids.includes(p.id)) { sub.pids.push(p.id); await store.setJSON(String(chat), sub); }
    await send((p ? `Following <b>${esc(p.name)}</b>.\n\n` : "Welcome to Stock Arena.\n\n") + HELP);
    await send("Tap the portfolios to follow:", { reply_markup: keyboard(pfs, sub.pids) });
  } else if (cmd === "/portfolios" || cmd === "/portafogli") {
    await send("Tap the portfolios to follow (✅ = followed):", { reply_markup: keyboard(pfs, sub.pids) });
  } else if (cmd === "/mine" || cmd === "/miei") {
    const names = pfs.filter(p => sub.pids.includes(p.id)).map(p => p.name);
    await send(names.length ? "You follow:\n• " + names.map(esc).join("\n• ") : "You are not following any portfolio yet: tap /portfolios.");
  } else if (cmd === "/orders" || cmd === "/ordini") {
    let status = null;
    try { status = await (await fetch(`${origin}/data_status.json?v=${Date.now()}`)).json(); } catch (e) { /* senza stato */ }
    await send(ordersText(pfs, sub.pids, status));
  } else if (cmd === "/holdings" || cmd === "/posizioni") {
    await send(holdingsText(pfs, sub.pids));
  } else if (cmd === "/perf" || cmd === "/rendimento") {
    await send(perfText(pfs, sub.pids));
  } else if (cmd === "/gaps" || cmd === "/buchi") {
    // /gaps e /gapsalert NASCOSTI (04/12, utente): fuori dal menu (setMyCommands) e da HELP, funzionano se scritti
    await send(await gapsText(origin));
  } else if (["/gapsalert", "/gaps_alert", "/avvisibuchi", "/avvisi_buchi"].includes(cmd)) {
    // AVVISO NOTTURNO DEI BUCHI (04/12): interruttore per chat; il giro notturno lo legge da ?gapsubs=1
    sub.gaps = !sub.gaps;
    await store.setJSON(String(chat), sub);
    await send(sub.gaps
      ? "Alert on the financial indicators not computed and on the input history not saved: <b>ON</b>. "
        + "It comes with the morning run on trading days, only when something is open "
        + "(/gaps also lists the values replaced automatically). Send /gapsalert again to turn it off. Now:"
      : "Alert on the financial indicators not computed and on the input history not saved: <b>OFF</b>.");
    if (sub.gaps) await send(await gapsText(origin, true));
  } else if (cmd === "/follow" || cmd === "/segui" || cmd === "/unfollow" || cmd === "/smetti") {
    const p = findPf(pfs, arg);
    if (!p) { await send("Portfolio not found. Tap /portfolios to pick it from the list."); return; }
    const on = cmd === "/follow" || cmd === "/segui";
    sub.pids = on ? [...new Set([...sub.pids, p.id])] : sub.pids.filter(x => x !== p.id);
    await store.setJSON(String(chat), sub);
    await send(`${on ? "Following" : "Stopped following"} <b>${esc(p.name)}</b>.`);
  } else {
    await send(HELP);
  }
}

export default async (req) => {
  if (!TOKEN) return new Response("TELEGRAM_KEY missing", { status: 500 });
  const url = new URL(req.url);
  // LETTURE FORTI (29/11): di default Blobs e' "eventually consistent" e per qualche secondo dopo una scrittura puo'
  // rileggere il valore vecchio. Due tocchi ravvicinati sui pulsanti (togli A, poi togli B) rileggevano la lista
  // prima del primo tocco e rimettevano A. Con "strong" si legge sempre l'ultima scrittura.
  const store = getStore({ name: "telegram", consistency: "strong" });
  if (url.searchParams.has("gapsubs")) {                    // giro notturno: chi ha attivato /gapsalert
    if (req.headers.get("x-secret") !== SECRET()) return new Response("forbidden", { status: 403 });
    const chats = [];
    const { blobs } = await store.list();
    for (const b of blobs) {
      const v = await store.get(b.key, { type: "json" });
      if (v && v.gaps) chats.push(b.key);
    }
    return Response.json(chats);
  }
  // 31/12 BATTITO DELLE VALUTAZIONI DI CLAUDE (chiesto dall'utente: sapere dopo le 13 se il giro sul PC e' andato):
  // run_eval.ps1 lo manda all'inizio (started) e alla fine (ok / fail); stale-watch avvisa se manca. Nello store degli
  // avvisi, non in "telegram" (li' ogni chiave e' una chat).
  if (url.searchParams.has("evalbeat")) {
    if (req.method !== "POST" || req.headers.get("x-secret") !== SECRET()) return new Response("forbidden", { status: 403 });
    const b = await req.json();
    const st = getStore({ name: "telegram-alerts", consistency: "strong" });
    await st.setJSON("claude-eval", { status: String(b.status || ""), slot: String(b.slot || ""), day: String(b.day || ""),
      at: new Date().toISOString() });
    return Response.json({ ok: true });
  }
  if (url.searchParams.has("subs")) {                       // giro notturno: elenco iscritti / rimozioni
    if (req.headers.get("x-secret") !== SECRET()) return new Response("forbidden", { status: 403 });
    if (req.method === "POST") {
      const { drop = [] } = await req.json();
      for (const c of drop) await store.delete(String(c));
      return Response.json({ ok: true, dropped: drop.length });
    }
    const out = {};
    const { blobs } = await store.list();
    for (const b of blobs) {
      const v = await store.get(b.key, { type: "json" });
      if (v && v.pids && v.pids.length) out[b.key] = v.pids;
    }
    return Response.json(out);
  }
  if (req.method !== "POST" || req.headers.get("x-telegram-bot-api-secret-token") !== SECRET()) {
    return new Response("forbidden", { status: 403 });
  }
  const upd = await req.json();
  try { await handle(upd, store, url.origin); } catch (e) { console.error("telegram", e); }
  return new Response("ok");                                // sempre 200: Telegram altrimenti riprova all'infinito
};
