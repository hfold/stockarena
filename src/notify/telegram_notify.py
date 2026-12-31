"""
telegram_notify.py — Notifiche Telegram degli ordini della prossima apertura (bot @stockarena_bot, 29/11/2026).

Gli iscritti scelgono i portafogli dal bot (/portfolios): i comandi li gestisce la Netlify Function
netlify/functions/telegram.mjs (webhook, risposta immediata) e gli iscritti stanno in Netlify Blobs. Qui, alla fine
del giro notturno (dopo i controlli sui dati), si legge l'elenco degli iscritti dalla funzione e a ogni chat si
manda UN messaggio con gli ordini dei portafogli che segue e il rendimento dell'ultima seduta (vs SPY), anche senza
ordini ("no orders"), solo la mattina dei giorni di borsa (29/11, deciso con l'utente).

Niente doppioni: data/telegram_sent.json tiene, per chat, l'impronta dell'ultimo messaggio di quella apertura; il
giro di recupero o un rilancio rimandano solo se il messaggio e' cambiato (dati corretti dopo).
Chi ha bloccato il bot (403) viene tolto dagli iscritti. Si manda solo dal giro su GitHub (in locale: --local).

Uso:  python -m src.notify.telegram_notify                  # invio (solo su GitHub Actions)
      python -m src.notify.telegram_notify --local          # invio anche da qui (prove)
      python -m src.notify.telegram_notify --dry            # stampa i messaggi, non manda nulla
      python -m src.notify.telegram_notify --set-webhook    # registra il webhook su Telegram (una volta)
      python -m src.notify.telegram_notify --test CHAT_ID   # messaggio di prova a una chat
"""
import argparse
import hashlib
import html
import json
import os
import ssl
import urllib.request

import certifi

from src.llm import _key
from src.paths import data, ROOT_DIR

SITE = os.environ.get("SITE_URL", "").rstrip("/") or None   # indirizzo del sito su Netlify (vedi SITE_FILE)
SITE_FILE = data("telegram_site.txt")                       # una riga: https://<sito>
FN = "/.netlify/functions/telegram"
SENT = data("telegram_sent.json")
_SSL = ssl.create_default_context(cafile=certifi.where())


def _site() -> str:
    if SITE:
        return SITE
    return open(SITE_FILE, encoding="utf-8").read().strip().rstrip("/")


def _token() -> str:
    t = _key("TELEGRAM_KEY")
    if not t:
        raise SystemExit("TELEGRAM_KEY mancante (secret su GitHub, key.env in locale)")
    return t


def _secret(token: str) -> str:
    """Stessa chiave della funzione Netlify: sha256 del token, nessuna seconda variabile da tenere allineata."""
    return hashlib.sha256(("stockarena:" + token).encode()).hexdigest()[:40]


def _http(url: str, body=None, headers=None, method=None):
    req = urllib.request.Request(url, data=None if body is None else json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json", "User-Agent": "stock-arena-bot",
                                          **(headers or {})}, method=method)
    return json.loads(urllib.request.urlopen(req, timeout=30, context=_SSL).read())


def _tg(token: str, method: str, body: dict) -> dict:
    try:
        return _http(f"https://api.telegram.org/bot{token}/{method}", body)
    except urllib.error.HTTPError as e:
        try:
            return json.loads(e.read())
        except Exception:
            return {"ok": False, "error_code": e.code}


def messages(subs: dict) -> dict:
    """{chat: testo} per chi ha almeno un ordine nei portafogli seguiti (o se i dati non sono aggiornati)."""
    no = json.load(open(data("next_open.json"), encoding="utf-8"))
    pf = json.load(open(os.path.join(ROOT_DIR, "web", "portfolios.json"), encoding="utf-8"))["portfolios"]
    names = {p["id"]: p["name"].split(" — ")[0] for p in pf}           # solo i portafogli pubblicati
    last = {p["id"]: (p.get("live") or [None])[-1] for p in pf}

    def pc(v):
        return "-" if v is None else f"{'+' if v >= 0 else ''}{v:.1f}%"
    try:
        st = json.load(open(os.path.join(ROOT_DIR, "web", "data_status.json"), encoding="utf-8"))
    except Exception:
        st = {}
    stale = st.get("status") == "stale"
    out = {}
    for chat, pids in subs.items():
        mine = [p for p in pids if p in names]
        if not mine:
            continue
        blocks, any_order, nxt, asof = [], False, None, None
        for p in mine:
            o = no.get(p) or {}
            nxt, asof = nxt or o.get("date"), asof or o.get("asof")
            b, s = [x["ticker"] for x in o.get("buy", [])], [x["ticker"] for x in o.get("sell", [])]
            any_order |= bool(b or s)
            hole = [x["ticker"] for x in o.get("buy", []) + o.get("sell", []) if x.get("noprice")]
            lines = [f"<b>{html.escape(names[p])}</b>"]
            lines += [f"  BUY {html.escape(', '.join(b))}"] if b else []
            lines += [f"  SELL {html.escape(', '.join(s))}"] if s else []
            lines += [f"  ⚠️ no price for {html.escape(', '.join(hole))}: check before trading"] if hole else []
            lines += ["  no orders"] if not (b or s) else []
            lv = last.get(p)
            if lv:
                lines.append(f"  <i>last session {pc(lv.get('day_port'))} · SPY {pc(lv.get('day_bench'))}</i>")
            blocks.append("\n".join(lines))
        head = (f"⚠️ <b>DATA NOT UPDATED</b>: prices stop at {html.escape(str(st.get('last_session')))}, the session of "
                f"{html.escape(str(st.get('expected_session')))} is missing. Orders are NOT valid for the next open.\n\n"
                if stale else "")
        head += f"<b>Next open {html.escape(str(nxt or st.get('next_open')))}</b> · signals at the close of " \
                f"{html.escape(str(asof or st.get('last_session')))}"
        out[chat] = head + "\n\n" + "\n\n".join(blocks)
    return out


def send(local: bool = False, dry: bool = False) -> None:
    if os.environ.get("GITHUB_ACTIONS") != "true" and not (local or dry):
        print("  telegram: invio solo dal giro su GitHub (in locale: --local o --dry)")
        return
    # SOLO NEI GIORNI DI BORSA (29/11, utente): si manda quando la prossima apertura e' OGGI (data UTC del giro delle
    # 01:15). Il giro del sabato (apertura lunedi') e quello di un festivo non mandano: lo fa il giro del mattino di borsa.
    import datetime as _dt
    no0 = json.load(open(data("next_open.json"), encoding="utf-8"))
    nxt0 = next((o.get("date") for o in no0.values() if o.get("date")), "")
    oggi = _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%d")
    if nxt0 != oggi and not (local or dry):
        print(f"  telegram: prossima apertura {nxt0}, oggi {oggi} non e' giorno di borsa -> nessun messaggio")
        return
    token = _token()
    url = _site() + FN + "?subs=1"
    subs = _http(url, headers={"X-Secret": _secret(token)})
    msgs = messages(subs)
    try:
        sent = json.load(open(SENT, encoding="utf-8"))
    except Exception:
        sent = {}
    no = json.load(open(data("next_open.json"), encoding="utf-8"))
    nxt = next((o.get("date") for o in no.values() if o.get("date")), "")
    drop, n_ok, n_same = [], 0, 0
    for chat, text in msgs.items():
        mark = nxt + ":" + hashlib.md5(text.encode()).hexdigest()[:10]
        if sent.get(chat) == mark:
            n_same += 1
            continue
        if dry:
            print(f"--- chat {chat}\n{text}\n")
            continue
        r = _tg(token, "sendMessage", {"chat_id": int(chat), "text": text, "parse_mode": "HTML",
                                        "disable_web_page_preview": True})
        if r.get("ok"):
            sent[chat] = mark
            n_ok += 1
        elif r.get("error_code") == 403:                     # bot bloccato o chat cancellata
            drop.append(chat)
        else:
            print(f"  telegram: invio a una chat fallito ({r.get('error_code')} {r.get('description')})")
    g_ok, g_drop = send_gaps(token, nxt, sent, dry)
    drop += [c for c in g_drop if c not in drop]
    c_ok, c_drop = send_criteria_checks(token, nxt, sent, dry)
    drop += [c for c in c_drop if c not in drop]
    e_ok, e_drop = send_etoro_watchdog(token, nxt, sent, dry)
    drop += [c for c in e_drop if c not in drop]
    if drop and not dry:
        _http(url, body={"drop": drop}, headers={"X-Secret": _secret(token)}, method="POST")
        for c in drop:
            sent.pop(c, None)
            sent.pop("gaps:" + c, None)
            sent.pop("crit:" + c, None)
            sent.pop("etoro:" + c, None)
    if not dry:
        with open(SENT, "w", encoding="utf-8") as f:
            json.dump(sent, f, indent=1)
    print(f"  telegram: {len(subs)} iscritti, {len(msgs)} con ordini o avvisi, {n_ok} inviati, {n_same} gia' inviati, "
          f"{len(drop)} tolti (bot bloccato); avviso indicatori di bilancio a {g_ok} chat, controlli criteri a {c_ok}")


def send_gaps(token: str, nxt: str, sent: dict, dry: bool = False) -> tuple:
    """AVVISO DEI BUCHI (04/12, chiesto dall'utente): a chi ha attivato /gapsalert nel bot, i soli buchi APERTI sugli
    indicatori di bilancio (data_status.json -> gaps_alert; le sostituzioni automatiche solo in /gaps), una volta per
    apertura. Nessun buco aperto -> nessun messaggio. -> (inviati, chat da togliere perche' hanno bloccato il bot)"""
    try:
        with open(os.path.join(ROOT_DIR, "web", "data_status.json"), encoding="utf-8") as f:
            text = json.load(f).get("gaps_alert")
    except Exception:
        text = None
    if not text:
        print("  telegram: nessun buco aperto sugli indicatori di bilancio, avviso non mandato")
        return 0, []
    return _send_alert(token, nxt, sent, dry, text, "gaps:", "indicatori")


def send_criteria_checks(token: str, nxt: str, sent: dict, dry: bool = False) -> tuple:
    """CONTROLLI SUI CRITERI DEL BUSINESS (17/12, chiesto dall'utente): debito non letto e storia mancante
    (data/criteria_checks.json, src/rank/criteria_checks.py) agli stessi destinatari di /gapsalert, una volta per
    apertura, ANCHE quando va tutto bene (l'utente vuole sapere se ci sono o no problemi)."""
    from src.rank import criteria_checks
    cc = criteria_checks.load()
    if not cc or not cc.get("text"):
        print("  telegram: controlli dei criteri assenti, messaggio non mandato")
        return 0, []
    return _send_alert(token, nxt, sent, dry, cc["text"], "crit:", "criteri")


def _send_alert(token: str, nxt: str, sent: dict, dry: bool, text: str, key: str, what: str) -> tuple:
    """Manda `text` alle chat di /gapsalert che non l'hanno gia' ricevuto per questa apertura (sent[key + chat])."""
    try:
        chats = _http(_site() + FN + "?gapsubs=1", headers={"X-Secret": _secret(token)})
    except Exception as e:
        print(f"  telegram: elenco /gapsalert non letto ({e})")
        return 0, []
    mark = nxt + ":" + hashlib.md5(text.encode()).hexdigest()[:10]
    n, drop = 0, []
    for chat in chats:
        if sent.get(key + chat) == mark:
            continue
        if dry:
            print(f"--- chat {chat} ({what})\n{text}\n")
            continue
        r = _tg(token, "sendMessage", {"chat_id": int(chat), "text": text, "parse_mode": "HTML",
                                        "disable_web_page_preview": True})
        if r.get("ok"):
            sent[key + chat] = mark
            n += 1
        elif r.get("error_code") == 403:
            drop.append(chat)
        else:
            print(f"  telegram: avviso {what} a una chat fallito ({r.get('error_code')} {r.get('description')})")
    return n, drop


def alert_admins(text: str) -> int:
    """AVVISO IMMEDIATO (18/12, chiesto dall'utente: notifiche se gli ordini eToro non partono) alle chat di /gapsalert,
    senza controllo dei doppioni: lo usa il giro eToro quando qualcosa va storto. Non solleva mai: -> chat raggiunte."""
    try:
        token = _token()
        chats = _http(_site() + FN + "?gapsubs=1", headers={"X-Secret": _secret(token)})
    except BaseException as e:                       # SystemExit se manca la chiave: l'avviso non deve fermare il giro
        print(f"  telegram: avviso non mandato ({e})")
        return 0
    n = 0
    for chat in chats:
        try:
            r = _tg(token, "sendMessage", {"chat_id": int(chat), "text": text, "parse_mode": "HTML",
                                            "disable_web_page_preview": True})
            n += bool(r.get("ok"))
        except Exception as e:
            print(f"  telegram: avviso a una chat fallito ({e})")
    return n


def eval_beat(status: str, slot: str, day: str) -> bool:
    """31/12: battito del giro delle valutazioni di Claude sul PC (run_eval.ps1): status started|ok|fail, slot am|pm,
    day = data locale. Lo legge stale-watch su Netlify, che avvisa se il giro del pomeriggio non parte o non finisce.
    Non solleva mai."""
    try:
        token = _token()
        _http(_site() + FN + "?evalbeat=1", body={"status": status, "slot": slot, "day": day},
              headers={"X-Secret": _secret(token)}, method="POST")
        return True
    except BaseException as e:
        print(f"  telegram: battito delle valutazioni non mandato ({e})")
        return False


def etoro_watchdog(today: str = None):
    """Testo dell'avviso se il giro eToro dell'ULTIMA SEDUTA non c'e' stato (data/etoro_status.json non e' di quel
    giorno: avvio da Netlify/GitHub fallito), None se tutto a posto o eToro spento."""
    import datetime as _dt
    from src.execute import etoro_demo
    from src.rank import nyse_calendar as nc
    if not etoro_demo.config().get("enabled"):
        return None
    today = today or _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%d")
    last = nc.prev_session(today).strftime("%Y-%m-%d")
    st = etoro_demo.load_status()
    if st.get("date") == last:
        return None
    return (f"⚠️ <b>eToro demo</b>: the order run of {last} did not start "
            f"(last run: {st.get('date') or 'never'}). Orders of that session were not sent; "
            f"they will be caught up at the next run.")


def send_etoro_watchdog(token: str, nxt: str, sent: dict, dry: bool = False) -> tuple:
    try:
        text = etoro_watchdog()
    except Exception as e:
        print(f"  telegram: controllo del giro eToro non riuscito ({e})")
        return 0, []
    if not text:
        print("  telegram: giro eToro dell'ultima seduta presente")
        return 0, []
    return _send_alert(token, nxt, sent, dry, text, "etoro:", "eToro")


def set_webhook() -> None:
    token = _token()
    r = _tg(token, "setWebhook", {"url": _site() + FN, "secret_token": _secret(token),
                                   "allowed_updates": ["message", "callback_query"], "drop_pending_updates": True})
    print("setWebhook:", r.get("ok"), r.get("description"))
    _tg(token, "setMyCommands", {"commands": [
        {"command": "portfolios", "description": "Pick the portfolios to follow"},
        {"command": "mine", "description": "Portfolios you follow"},
        {"command": "orders", "description": "Next-open orders of your portfolios"},
        {"command": "holdings", "description": "Open positions of your portfolios"},
        {"command": "perf", "description": "Last session, last week, since start vs SPY"},
        {"command": "start", "description": "Help"}]})
    info = _tg(token, "getWebhookInfo", {}).get("result", {})
    print("webhook:", info.get("url"), "| in attesa:", info.get("pending_update_count"), "| ultimo errore:",
          info.get("last_error_message"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--local", action="store_true")
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--set-webhook", action="store_true")
    ap.add_argument("--test")
    a = ap.parse_args()
    if a.set_webhook:
        set_webhook()
    elif a.test:
        r = _tg(_token(), "sendMessage", {"chat_id": int(a.test), "text": "Stock Arena: test message ✅"})
        print("test:", r.get("ok"), r.get("description"))
    else:
        send(local=a.local, dry=a.dry)


if __name__ == "__main__":
    main()
