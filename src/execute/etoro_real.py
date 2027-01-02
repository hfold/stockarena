"""
etoro_real.py — Ordini sul conto REALE di eToro, solo A MANO (30/12/2026, deciso con l'utente: "abilitale anche da qua,
anche se non automatiche per ora").

NON e' automatico: non lo chiama il giro giornaliero e si rifiuta di partire su GitHub Actions. Ogni ordine si prova
prima a vuoto (default) e parte solo con --confirm, dopo l'OK esplicito dell'utente su QUEL ordine.

CHIAVI: serve una chiave utente con il permesso "Trading - Real: Write" (Settings > Trading > API Key Management). Il
30/12 l'utente ha messo in key.env una coppia dedicata al reale, ETORO_USER_KEY_REAL / ETORO_API_KEY_REAL: si usa solo
quella (mai le chiavi del demo, che stanno anche nei secret di GitHub).

INDIRIZZI (documentazione ufficiale, api-portal.etoro.com, letti il 30/12/2026):
  POST   /api/v2/trading/execution/orders                                   apertura (body come il demo, + stopLossRate)
  POST   /api/v1/trading/execution/market-close-orders/positions/{id}       chiusura di una posizione
  GET    /api/v1/trading/info/real/pnl                                      saldo, posizioni, ordini in attesa
  GET    /api/v2/trading/info/orders:lookup?orderId=                        stato di un ordine (3/5 eseguito, 4/10 rifiutato)
  DELETE /api/v2/trading/execution/orders/{orderId}                         annulla un ordine in attesa
Limite: 20 ordini al minuto (condiviso fra apertura, chiusura e annullamento).

SICUREZZE: niente leva; solo acquisti (transaction "buy") e chiusure di posizioni esistenti; importo <= cassa
disponibile e <= MAX_ORDER_USD; solo a mercato aperto (da 10 minuti dopo l'apertura a 15 prima della chiusura, come il
demo); x-request-id fisso per (giorno, titolo, lato): ripetere il comando lo stesso giorno non duplica l'ordine.
Registro locale data/etoro_real_ledger.json (fuori da git: dati del conto vero).

Uso:  python -m src.execute.etoro_real --status                       # saldo, posizioni e ordini del conto reale
      python -m src.execute.etoro_real --plan                         # ordini del registro ETORO (etoro_picks.json) di oggi
      python -m src.execute.etoro_real --buy META --amount 536 [--stop 625]   # prova a vuoto
      python -m src.execute.etoro_real --buy META --amount 536 --stop 625 --confirm   # invia davvero
      python -m src.execute.etoro_real --close META [--confirm]
      python -m src.execute.etoro_real --lookup ORDER_ID
      python -m src.execute.etoro_real --cancel ORDER_ID [--confirm]
"""
import argparse
import datetime as dt
import json
import os
import urllib.error
import urllib.parse
import urllib.request
import uuid

from src.execute import etoro_demo as demo
from src.llm import _key
from src.paths import data

BASE = demo.BASE
LEDGER = data("etoro_real_ledger.json")
NS = uuid.uuid5(uuid.NAMESPACE_URL, "stockarena-etoro-real")
MAX_ORDER_USD = 2000.0          # tetto per un singolo ordine (il conto vale circa 1.074 $)
OPEN_PATH = "/api/v2/trading/execution/orders"
CLOSE_PATH = "/api/v1/trading/execution/market-close-orders/positions/{}"
PNL_PATH = "/api/v1/trading/info/real/pnl"
LOOKUP_PATH = "/api/v2/trading/info/orders:lookup"
CANCEL_PATH = "/api/v2/trading/execution/orders/{}"
STATUS_DONE, STATUS_REJECTED = {3, 5}, {4, 10}


class Refused(Exception):
    """ordine rifiutato dai controlli locali (prima di chiamare eToro)."""


def _guard():
    if os.environ.get("GITHUB_ACTIONS") == "true":
        raise SystemExit("etoro_real: il conto reale si usa solo a mano, mai dal giro su GitHub")


def _keys():
    u, a = _key("ETORO_USER_KEY_REAL"), _key("ETORO_API_KEY_REAL")
    if not (a and u):
        raise SystemExit("etoro_real: mancano ETORO_USER_KEY_REAL / ETORO_API_KEY_REAL in key.env (chiave eToro con "
                         "permesso Trading - Real: Write)")
    return a, u


def _call(method: str, path: str, body=None, rid: str = None, query: dict = None):
    a, u = _keys()
    url = BASE + path + ("?" + urllib.parse.urlencode(query) if query else "")
    req = urllib.request.Request(url, method=method, data=None if body is None else json.dumps(body).encode(),
                                 headers={"x-api-key": a, "x-user-key": u, "x-request-id": rid or str(uuid.uuid4()),
                                          "Content-Type": "application/json", "User-Agent": "stock-arena"})
    try:
        r = urllib.request.urlopen(req, timeout=30, context=demo._SSL)
        return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read() or b"{}")
        except Exception:
            return e.code, {}


def _ledger() -> dict:
    try:
        return json.load(open(LEDGER, encoding="utf-8"))
    except FileNotFoundError:
        return {}


def _save_ledger(led: dict):
    with open(LEDGER, "w", encoding="utf-8") as f:
        json.dump(led, f, indent=1, sort_keys=True)


def portfolio() -> dict:
    st, j = _call("GET", PNL_PATH)
    if st != 200:
        raise SystemExit(f"etoro_real: conto reale non letto (HTTP {st}): {j}")
    return j.get("clientPortfolio") or {}


def _tickers() -> dict:
    """instrumentId -> ticker dal cache degli strumenti (data/etoro_instruments.json)."""
    try:
        return {v: k for k, v in json.load(open(demo.INSTR, encoding="utf-8")).items()}
    except FileNotFoundError:
        return {}


def _rid(day: str, ticker: str, side: str) -> str:
    return str(uuid.uuid5(NS, f"{day}:{ticker}:{side}"))


def _today() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")


def open_body(iid: int, amount: float, stop: float = None) -> dict:
    b = {"action": "open", "transaction": "buy", "instrumentId": iid, "orderType": "mkt", "leverage": 1,
         "amount": round(float(amount), 2), "orderCurrency": "usd"}
    if stop:
        b.update({"stopLossRate": float(stop), "stopLossType": "fixed"})
    return b


def check_buy(amount: float, credit: float, stop: float = None, price: float = None) -> None:
    """controlli locali su un acquisto: Refused con il motivo se non va."""
    if amount <= 1:
        raise Refused(f"importo {amount} troppo piccolo")
    if amount > MAX_ORDER_USD:
        raise Refused(f"importo {amount:.2f} $ oltre il tetto per ordine ({MAX_ORDER_USD:.0f} $)")
    if credit is not None and amount > credit:
        raise Refused(f"importo {amount:.2f} $ oltre la cassa disponibile ({credit:.2f} $)")
    if stop is not None and price is not None and stop >= price:
        raise Refused(f"stop {stop} non sotto il prezzo ({price})")


def buy(ticker: str, amount: float, stop: float = None, confirm: bool = False, day: str = None) -> dict:
    _guard()
    day = day or _today()
    iid = demo.instrument_id(ticker)
    if not iid:
        raise Refused(f"{ticker} non trovato su eToro come azione")
    credit = float(portfolio().get("credit", 0)) if confirm else None
    check_buy(amount, credit, stop)
    body, rid = open_body(iid, amount, stop), _rid(day, ticker, "buy")
    if not confirm:
        print(f"PROVA A VUOTO (niente inviato): POST {OPEN_PATH}\n  {json.dumps(body)}\n  x-request-id {rid}\n"
              f"  per inviare davvero: stesso comando con --confirm")
        return {"dry": True, "body": body}
    ok, why = demo.market_window()
    if not ok:
        raise Refused(f"mercato: {why}")
    st, j = _call("POST", OPEN_PATH, body=body, rid=rid)
    if st != 200 or not j.get("orderId"):
        raise Refused(f"eToro ha rifiutato l'ordine (HTTP {st}): {j}")
    led = _ledger()
    led[ticker] = {"orderId": j["orderId"], "positionId": None, "instrumentId": iid, "opened": day,
                   "amount": body["amount"], "stop": stop}
    _save_ledger(led)
    print(f"INVIATO: acquisto {ticker} {body['amount']:.2f} $ (ordine {j['orderId']}); stato: --lookup {j['orderId']}")
    return j


def close(ticker: str, confirm: bool = False, day: str = None) -> dict:
    _guard()
    day = day or _today()
    pos = [p for p in portfolio().get("positions") or []
           if _tickers().get(demo._g(p, "instrumentId", "instrumentID")) == ticker]
    if not pos:
        raise Refused(f"nessuna posizione aperta su {ticker} nel conto reale")
    out = []
    for p in pos:
        pid = demo._g(p, "positionId", "positionID")
        body = {"InstrumentId": demo._g(p, "instrumentId", "instrumentID"), "UnitsToDeduct": None}
        rid = _rid(day, f"{ticker}:{pid}", "close")
        if not confirm:
            print(f"PROVA A VUOTO (niente inviato): POST {CLOSE_PATH.format(pid)}\n  {json.dumps(body)}\n"
                  f"  per inviare davvero: stesso comando con --confirm")
            out.append({"dry": True, "positionId": pid})
            continue
        ok, why = demo.market_window()
        if not ok:
            raise Refused(f"mercato: {why}")
        st, j = _call("POST", CLOSE_PATH.format(pid), body=body, rid=rid)
        if st != 200:
            raise Refused(f"eToro ha rifiutato la chiusura di {ticker} (HTTP {st}): {j}")
        led = _ledger()
        led.pop(ticker, None)
        _save_ledger(led)
        print(f"INVIATO: chiusura {ticker} (posizione {pid})")
        out.append(j)
    return {"results": out}


def lookup(order_id: str) -> dict:
    st, j = _call("GET", LOOKUP_PATH, query={"orderId": order_id})
    print(f"ordine {order_id}: HTTP {st} {json.dumps(j)[:800]}")
    return j


def cancel(order_id: str, confirm: bool = False) -> dict:
    _guard()
    if not confirm:
        print(f"PROVA A VUOTO (niente inviato): DELETE {CANCEL_PATH.format(order_id)}; con --confirm per annullare")
        return {"dry": True}
    st, j = _call("DELETE", CANCEL_PATH.format(order_id), rid=str(uuid.uuid4()))
    print(f"annullamento {order_id}: HTTP {st} {j} (richiesta accettata; verificare con --lookup)")
    return j


def plan(day: str = None) -> list:
    """Gli ordini che il registro ETORO (data/etoro_picks.json) prevede per l'apertura di oggi, contro il registro reale."""
    from src.portfolio import etoro_plan_portfolio as EP
    day = day or _today()
    picks, led = EP.load_picks(), _ledger()
    out = []
    for t in picks.get("trades", []):
        if t.get("buy_date") == day and t["ticker"] not in led:
            out.append(("buy", t["ticker"], float(t["amount"])))
        if t.get("sell_date") == day and t["ticker"] in led:
            out.append(("close", t["ticker"], None))
    if not out:
        print(f"registro ETORO: nessun ordine per il {day}")
    for w in picks.get("waiting", []):        # in attesa: nessun ordine, solo il promemoria della condizione
        print(f"  in attesa {w['ticker']} ({float(w.get('amount', 0)):.0f} $): {w.get('entry_it', '')[:160]}")
    for side, tk, amt in out:
        print(f"  {side:5} {tk}" + (f"  {amt:.2f} $" if amt else "") + f"   -> python -m src.execute.etoro_real --{side} {tk}"
              + (f" --amount {amt:.0f}" if amt else "") + "   (prova a vuoto; poi --confirm)")
    return out


def show_status():
    cp = portfolio()
    tk = _tickers()
    pos = cp.get("positions") or []
    print(f"conto REALE: cassa disponibile ${float(cp.get('credit', 0)):,.2f}, PnL non realizzato "
          f"${float(cp.get('unrealizedPnL', 0)):,.2f}, {len(pos)} posizioni, ordini in attesa {len(cp.get('ordersForOpen') or [])}")
    for p in pos:
        iid = demo._g(p, "instrumentId", "instrumentID")
        print(f"  {tk.get(iid, iid)}: {demo._g(p, 'amount', 'Amount')} $ a {demo._g(p, 'openRate', 'OpenRate')}, "
              f"stop {demo._g(p, 'stopLossRate', 'StopLossRate')}, posizione {demo._g(p, 'positionId', 'positionID')}")


def main():
    ap = argparse.ArgumentParser(description="ordini a mano sul conto REALE di eToro (prova a vuoto senza --confirm)")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--plan", action="store_true")
    ap.add_argument("--buy")
    ap.add_argument("--amount", type=float)
    ap.add_argument("--stop", type=float)
    ap.add_argument("--close")
    ap.add_argument("--lookup")
    ap.add_argument("--cancel")
    ap.add_argument("--confirm", action="store_true", help="invia davvero (senza: prova a vuoto)")
    a = ap.parse_args()
    try:
        if a.status:
            show_status()
        elif a.plan:
            plan()
        elif a.buy:
            if not a.amount:
                raise Refused("--amount obbligatorio")
            buy(a.buy.upper(), a.amount, a.stop, a.confirm)
        elif a.close:
            close(a.close.upper(), a.confirm)
        elif a.lookup:
            lookup(a.lookup)
        elif a.cancel:
            cancel(a.cancel, a.confirm)
        else:
            ap.print_help()
    except Refused as e:
        raise SystemExit(f"NON INVIATO: {e}")


if __name__ == "__main__":
    main()
