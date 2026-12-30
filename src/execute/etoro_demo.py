"""
etoro_demo.py — Esecuzione dei portafogli sul conto DEMO di eToro (29/11/2026, deciso con l'utente).

Portafogli copiati, importo per titolo e interruttore stanno in data/etoro_config.json (nessun valore da cambiare nel
codice). Solo gli indirizzi /demo/ dell'API pubblica di eToro: il conto reale richiederebbe codice nuovo.

COME FUNZIONA: alla fine del giro notturno (dopo i controlli sui dati), solo la mattina dei giorni di borsa, il conto
demo viene ALLINEATO al modello: per ogni portafoglio il bersaglio e' cio' che il modello tiene dopo gli ordini della
prossima apertura (posizioni attuali - vendite + acquisti di data/next_open.json); quello che manca si compra, quello
che c'e' in piu' si vende. Al primo giro il registro e' vuoto -> si copiano anche le posizioni gia' aperte; un giorno
saltato si recupera da solo. Gli ordini a mercato mandati a borsa chiusa aspettano l'apertura (come il modello).

REGISTRO data/etoro_ledger.json: {portafoglio: {ticker: {orderId, positionId, instrumentId, opened, amount}}}. Serve
perche' eToro chiude per id di POSIZIONE e lo stesso titolo puo' stare in due portafogli (due posizioni separate).
L'id della posizione si ricava dal portafoglio demo (posizione con lo stesso orderId) al giro successivo.

SICUREZZE: niente leva; nessun ordine se i dati non sono aggiornati (data_status stale) o se il titolo non ha prezzo;
tetto di ordini per giro; x-request-id fisso per (giorno, portafoglio, titolo, lato): un giro ripetuto non duplica gli
ordini (eToro li riconosce); pausa fra gli ordini (limite 20 al minuto); chiavi solo da secret / key.env.

Uso:  python -m src.execute.etoro_demo              # allinea (solo su GitHub Actions, giorno di borsa)
      python -m src.execute.etoro_demo --dry        # mostra cosa farebbe, senza chiamare l'API degli ordini
      python -m src.execute.etoro_demo --local      # allinea anche da qui
      python -m src.execute.etoro_demo --status     # saldo e posizioni del conto demo, confronto col registro
      python -m src.execute.etoro_demo --alert      # come il giro 'solo eToro': avvisi Telegram sui problemi
"""
import argparse
import datetime as dt
import json
import os
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

import certifi
import pandas as pd

from src.llm import _key
from src.paths import data, ROOT_DIR

BASE = "https://public-api.etoro.com"
CONFIG = data("etoro_config.json")
LEDGER = data("etoro_ledger.json")
INSTR = data("etoro_instruments.json")
STATUS = data("etoro_status.json")              # ultimo giro 'solo eToro': data, ordini, problemi (controllo del mattino)          # ticker -> instrumentId (gli id eToro non cambiano mai)
NS = uuid.uuid5(uuid.NAMESPACE_URL, "stockarena-etoro-demo")   # x-request-id fisso per (giorno, portafoglio, titolo, lato)
PAUSE = 3.2                                      # secondi fra due ordini: 20 al minuto
_SSL = ssl.create_default_context(cafile=certifi.where())


def config() -> dict:
    c = {"enabled": False, "amount_usd": 100.0, "portfolios": [], "max_orders_per_run": 60}
    try:
        c.update(json.load(open(CONFIG, encoding="utf-8")))
    except FileNotFoundError:
        pass
    return c


def _keys():
    a, u = _key("ETORO_API_KEY"), _key("ETORO_USER_KEY")
    if not (a and u):
        raise SystemExit("ETORO_API_KEY / ETORO_USER_KEY mancanti (secret su GitHub, key.env in locale)")
    return a, u


def _call(method: str, path: str, body=None, rid: str = None, query: dict = None):
    a, u = _keys()
    url = BASE + path + ("?" + urllib.parse.urlencode(query) if query else "")
    req = urllib.request.Request(url, method=method, data=None if body is None else json.dumps(body).encode(),
                                 headers={"x-api-key": a, "x-user-key": u, "x-request-id": rid or str(uuid.uuid4()),
                                          "Content-Type": "application/json", "User-Agent": "stock-arena-demo"})
    try:
        r = urllib.request.urlopen(req, timeout=30, context=_SSL)
        return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read() or b"{}")
        except Exception:
            return e.code, {}


RETRY_CODES = (401, 429, 500, 502, 503, 504)      # rifiuti saltuari: l'1/12 3 ordini su 20 con 401 e le stesse chiavi
RETRY_WAIT = (5, 15)                             # secondi prima del 2o e del 3o tentativo


def _order(method: str, path: str, body=None, rid: str = None):
    """Un ordine con fino a 2 nuovi tentativi sui rifiuti saltuari. Stesso x-request-id a ogni tentativo: se il primo
    era passato davvero eToro dovrebbe riconoscerlo (un 401 vuol dire comunque ordine non preso)."""
    st, j = _call(method, path, body=body, rid=rid)
    for w in RETRY_WAIT:
        if st not in RETRY_CODES:
            break
        time.sleep(w)
        st, j = _call(method, path, body=body, rid=rid)
    return st, j


def _g(d: dict, *names):
    """campo con casing diverso fra schema ed esempi (positionId / positionID)."""
    for n in names:
        if n in d:
            return d[n]
    return None


def instrument_id(ticker: str) -> int | None:
    try:
        cache = json.load(open(INSTR, encoding="utf-8"))
    except FileNotFoundError:
        cache = {}
    if ticker in cache:
        return cache[ticker]
    # la ricerca e' per PREFISSO: "O" (Realty Income) restituisce 272 strumenti -> pagine da 100 finche' c'e' quello esatto.
    # Il simbolo nudo puo' essere di un altro strumento (18/12: "CVX" e' la cripto Convex Finance, Chevron e' "CVX.US"):
    # si accettano "TICKER" e "TICKER.US" e si tiene solo un'AZIONE (instrumentTypeID 5), preferendo il simbolo nudo.
    for sym in dict.fromkeys([ticker, ticker.replace("-", "."), ticker.replace("-", "")]):
        want = {sym.upper(): 0, sym.upper() + ".US": 1}
        found = {}
        for page in range(1, 6):
            st, j = _call("GET", "/api/v1/market-data/search", query={
                "internalSymbolFull": sym, "fields": "instrumentId,internalSymbolFull", "pageSize": 100, "pageNumber": page})
            items = (j.get("items") or []) if st == 200 else []
            for it in items:
                s = str(_g(it, "internalSymbolFull")).upper()
                if s in want:
                    found[int(_g(it, "instrumentId", "instrumentID"))] = want[s]
            if len(items) < 100:
                break
        for iid in sorted(found, key=found.get):
            if instrument_type(iid) == STOCK_TYPE:
                cache[ticker] = iid
                json.dump(cache, open(INSTR, "w", encoding="utf-8"), indent=1, sort_keys=True)
                return iid
    return None


STOCK_TYPE = 5      # instrumentTypeID delle azioni su eToro (10 = cripto)


def instrument_type(iid: int) -> int | None:
    st, j = _call("GET", "/api/v1/market-data/instruments", query={"instrumentIds": str(iid)})
    for d in (j.get("instrumentDisplayDatas") or []) if st == 200 else []:
        if int(_g(d, "instrumentID", "instrumentId")) == iid:
            return _g(d, "instrumentTypeID")
    return None


AMOUNTS = {}        # (portafoglio, ticker) -> dollari, quando l'importo lo decide il portafoglio (ETORO, 26/12)


def targets(pids: list) -> tuple:
    """({portafoglio: set(ticker)} dopo gli ordini della prossima apertura, data dell'apertura, titoli senza prezzo)."""
    no = json.load(open(data("next_open.json"), encoding="utf-8"))
    out, noprice, nxt = {}, set(), None
    AMOUNTS.clear()
    for pid in pids:
        st = json.load(open(data(f"portfolio_state_{pid}.json"), encoding="utf-8"))
        held = set(st.get("positions", {}))
        o = no.get(pid) or {}
        nxt = nxt or o.get("date")
        buy = {x["ticker"] for x in o.get("buy", [])}
        AMOUNTS.update({(pid, x["ticker"]): float(x["amount"]) for x in o.get("buy", []) if x.get("amount")})
        sell = {x["ticker"] for x in o.get("sell", [])}
        noprice |= {x["ticker"] for x in o.get("buy", []) + o.get("sell", []) if x.get("noprice")}
        out[pid] = (held - sell) | buy
    return out, nxt, noprice


def demo_positions() -> list:
    st, j = _call("GET", "/api/v1/trading/info/demo/pnl")
    if st != 200:
        raise RuntimeError(f"portafoglio demo non letto (HTTP {st}): {j}")
    return (j.get("clientPortfolio") or {}).get("positions") or []


# ORDINI SOLO A MERCATO APERTO (01/12/2026): eToro esegue molti titoli anche fuori orario e non accetta ordini
# programmati per l'apertura. Inviati col giro notturno (o alle 13:17 italiane come l'1/12) si comprava in pre-market con
# spread largo (CIEN +4% sulla chiusura e -1.5% subito). Si mandano da 10 minuti dopo l'apertura a 15 minuti prima
# della chiusura: li manda il giro "solo eToro" avviato da Netlify (dispatch-etoro.mjs); il giro notturno li salta.
AFTER_OPEN = pd.Timedelta(minutes=10)
BEFORE_CLOSE = pd.Timedelta(minutes=15)


def market_window(now=None) -> tuple:
    """(True, '') se adesso si possono mandare ordini, altrimenti (False, motivo)."""
    from src.rank import nyse_calendar as nc
    now = pd.Timestamp.now(tz="UTC") if now is None else pd.Timestamp(now)
    day = now.tz_convert("America/New_York").strftime("%Y-%m-%d")
    h = nc.session_hours(day)
    if h is None:
        return False, f"{day} non e' seduta NYSE"
    op, cl = h
    if now < op + AFTER_OPEN:
        return False, f"mercato non ancora aperto da {AFTER_OPEN.seconds // 60} minuti (apertura {op:%H:%M} UTC)"
    if now > cl - BEFORE_CLOSE:
        return False, f"troppo vicino alla chiusura ({cl:%H:%M} UTC) o dopo"
    return True, ""


def _name(pid: str) -> str:
    try:
        from src.export.export_recap import NAMES
        return NAMES.get(pid, pid)
    except Exception:
        return pid


def load_status() -> dict:
    try:
        return json.load(open(STATUS, encoding="utf-8"))
    except Exception:
        return {}


def run(dry: bool = False, local: bool = False, alert: bool = False) -> None:
    """Allinea il conto demo. Con alert=True (il giro 'solo eToro' su GitHub, 18/12 chiesto dall'utente) ogni problema
    -- ordini rifiutati o mai eseguiti, ordini del giorno non preparati, dati vecchi, giro fuori orario, errore dell'API --
    arriva su Telegram alle chat di /gapsalert, e data/etoro_status.json registra il giro (il controllo del mattino dopo,
    telegram_notify.etoro_watchdog, avvisa se il giro di una seduta non e' partito)."""
    probs, res = [], {}
    try:
        res = _run(dry, local, probs) or {}
    except Exception as e:
        probs.append(f"run failed: {type(e).__name__}: {str(e)[:300]}")
        print(f"  eToro demo: ERRORE {type(e).__name__}: {e}")
    if alert and not dry:
        now = dt.datetime.now(dt.timezone.utc)
        with open(STATUS, "w", encoding="utf-8") as f:
            json.dump({"date": now.strftime("%Y-%m-%d"), "time": now.strftime("%H:%M UTC"), **res, "problems": probs},
                      f, indent=1)
        if probs:
            import html
            from src.notify.telegram_notify import alert_admins
            text = "⚠️ <b>eToro demo</b>: orders not (all) sent\n" + "\n".join("• " + html.escape(p) for p in probs[:20])
            print(f"  eToro demo: avviso Telegram a {alert_admins(text)} chat")


def _run(dry: bool, local: bool, probs: list):
    cfg = config()
    if not cfg["enabled"]:
        print("  eToro demo: spento (data/etoro_config.json enabled=false)")
        return
    if os.environ.get("GITHUB_ACTIONS") != "true" and not (local or dry):
        print("  eToro demo: si esegue solo dal giro su GitHub (in locale: --local o --dry)")
        return
    tg, nxt, noprice = targets(cfg["portfolios"])
    oggi = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")
    if nxt != oggi and not dry:
        from src.rank import nyse_calendar as nc
        if nc.is_session(oggi):        # 16/12: giro notturno fallito -> ordini del giorno mai preparati
            probs.append(f"today {oggi} is a NYSE session but the orders were not prepared (next open in the data: "
                         f"{nxt}): the nightly run did not finish")
            print(f"  eToro demo: oggi {oggi} e' seduta ma gli ordini sono per il {nxt} -> nessun ordine (giro notturno mancante)")
        else:
            print(f"  eToro demo: prossima apertura {nxt}, oggi {oggi} non e' giorno di borsa -> nessun ordine")
        return
    try:
        status = json.load(open(os.path.join(ROOT_DIR, "web", "data_status.json"), encoding="utf-8"))
    except Exception:
        status = {}
    if status.get("status") == "stale":
        print(f"  eToro demo: DATI NON AGGIORNATI (ultima seduta {status.get('last_session')}) -> nessun ordine")
        probs.append(f"data not updated (last session {status.get('last_session')}): no orders sent")
        return
    if not dry:
        ok, why = market_window()
        if not ok:
            print(f"  eToro demo: {why} -> nessun ordine adesso (li manda il giro 'solo eToro' dopo l'apertura)")
            probs.append(f"outside the market window ({why}): no orders sent")
            return
    try:
        led = json.load(open(LEDGER, encoding="utf-8"))
    except FileNotFoundError:
        led = {}
    # 1. id delle posizioni aperte dagli ordini dei giri precedenti
    pos = [] if dry else demo_positions()
    by_order = {str(_g(p, "orderId", "orderID")): p for p in pos}
    live_ids = {str(_g(p, "positionId", "positionID")) for p in pos}
    for pid, book in led.items():
        for tk, e in book.items():
            if not e.get("positionId") and str(e.get("orderId")) in by_order:
                e["positionId"] = _g(by_order[str(e["orderId"])], "positionId", "positionID")
    # ordini di un giro PRECEDENTE mai diventati posizione (rifiutati dopo l'accettazione, strumento sbagliato come CVX il
    # 17/12): via dal registro, cosi' questo giro li ricompra invece di aspettarli per sempre
    if not dry:
        for pid, book in led.items():
            for tk in [tk for tk, e in book.items() if not e.get("positionId") and e.get("opened", "") < nxt]:
                print(f"  eToro demo: {pid} {tk} ordine {book[tk].get('orderId')} del {book[tk].get('opened')} mai eseguito -> lo ricompro")
                probs.append(f"{_name(pid)} {tk}: order of {book[tk].get('opened')} never executed, buying it again now")
                book.pop(tk)
    # 2. piano: cosa comprare e cosa vendere per portafoglio
    plan = []
    # 30/12: un portafoglio tolto da etoro_config.json con posizioni ancora nel registro -> si chiudono tutte (il conto
    # demo segue solo i portafogli della configurazione; prima restavano aperte senza nessuno che le vendesse)
    for pid in sorted(p for p in led if p not in cfg["portfolios"] and led[p]):
        tg[pid] = set()
    for pid in list(cfg["portfolios"]) + sorted(p for p in led if p not in cfg["portfolios"] and led[p]):
        book = led.setdefault(pid, {})
        for tk in sorted(set(book) - tg[pid]):
            plan.append(("close", pid, tk))
        for tk in sorted(tg[pid] - set(book)):
            plan.append(("open", pid, tk))
    skip = [x for x in plan if x[2] in noprice]
    plan = [x for x in plan if x[2] not in noprice][:cfg["max_orders_per_run"]]
    print(f"  eToro demo: {sum(1 for x in plan if x[0] == 'open')} acquisti, {sum(1 for x in plan if x[0] == 'close')} "
          f"vendite (${cfg['amount_usd']:.0f} per titolo) per l'apertura del {nxt}"
          + (f"; saltati senza prezzo: {[x[2] for x in skip]}" if skip else ""))
    if dry:
        for side, pid, tk in plan:
            print(f"     {side:5} {pid:16} {tk}")
        return {"next_open": nxt, "planned": len(plan)}
    done, failed = 0, []
    for side, pid, tk in plan:
        rid = str(uuid.uuid5(NS, f"{nxt}:{pid}:{tk}:{side}"))
        if side == "open":
            iid = instrument_id(tk)
            if not iid:
                failed.append((pid, tk, "instrument not found on eToro"))
                continue
            st, j = _order("POST", "/api/v2/trading/execution/demo/orders", rid=rid, body={
                "action": "open", "transaction": "buy", "instrumentId": iid, "orderType": "mkt", "leverage": 1,
                "amount": AMOUNTS.get((pid, tk), float(cfg["amount_usd"])), "orderCurrency": "usd"})
            if st == 200 and j.get("orderId"):
                led[pid][tk] = {"orderId": j["orderId"], "positionId": None, "instrumentId": iid, "opened": nxt,
                                "amount": AMOUNTS.get((pid, tk), cfg["amount_usd"])}
                done += 1
            else:
                failed.append((pid, tk, f"HTTP {st} {j}"))
        else:
            e = led[pid][tk]
            if not e.get("positionId"):
                failed.append((pid, tk, "position id not known yet (order maybe not executed): retried at the next run"))
                continue
            if str(e["positionId"]) not in live_ids:            # chiusa a mano o mai aperta: tolgo dal registro
                led[pid].pop(tk)
                continue
            st, j = _order("POST", f"/api/v1/trading/execution/demo/market-close-orders/positions/{e['positionId']}",
                          rid=rid, body={"InstrumentID": e["instrumentId"], "UnitsToDeduct": None})
            if st == 200:
                led[pid].pop(tk)
                done += 1
            else:
                failed.append((pid, tk, f"HTTP {st} {j}"))
        time.sleep(PAUSE)
    with open(LEDGER, "w", encoding="utf-8") as f:
        json.dump(led, f, indent=1, sort_keys=True)
    print(f"  eToro demo: {done} ordini inviati, {len(failed)} non riusciti")
    for pid, tk, why in failed:
        print(f"     ! {pid} {tk}: {why}")
        probs.append(f"{_name(pid)} {tk}: {why[:200]}")
    if skip:
        probs.append("skipped (no price): " + ", ".join(f"{_name(p)} {t}" for _, p, t in skip))
    return {"next_open": nxt, "planned": len(plan), "sent": done, "failed": len(failed)}


def show_status() -> None:
    st, j = _call("GET", "/api/v1/trading/info/demo/pnl")
    if st != 200:
        print(f"conto demo non letto: HTTP {st} {j}")
        return
    cp = j.get("clientPortfolio") or {}
    pos = cp.get("positions") or []
    print(f"conto demo: saldo disponibile ${cp.get('credit', 0):,.2f}, PnL non realizzato ${cp.get('unrealizedPnL', 0):,.2f}, "
          f"{len(pos)} posizioni aperte, ordini in attesa {len(cp.get('ordersForOpen') or [])}")
    try:
        led = json.load(open(LEDGER, encoding="utf-8"))
    except FileNotFoundError:
        led = {}
    for pid, book in led.items():
        print(f"  {pid}: {len(book)} titoli nel registro, {sum(1 for e in book.values() if e.get('positionId'))} con id posizione")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--local", action="store_true")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--alert", action="store_true", help="avvisi Telegram e data/etoro_status.json (giro 'solo eToro')")
    a = ap.parse_args()
    if a.status:
        show_status()
    else:
        run(dry=a.dry, local=a.local, alert=a.alert)


if __name__ == "__main__":
    main()
