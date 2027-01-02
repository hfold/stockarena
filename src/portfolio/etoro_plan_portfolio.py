"""
etoro_plan_portfolio.py — Portafoglio ETORO (26/12/2026; piano rifatto il 30/12 con l'utente): il conto vero su eToro.

PIANO (dinamico, deciso dall'utente il 30/12; conto in dollari, 1.073,78 $, primi acquisti META e MSCI il 4/1/2027, insieme ai ribilanci degli altri portafogli): si monitorano i candidati di cinque portafogli (MOMENTUM PULLBACK, SECTOR
REBOUND UPSIDE, QUALITY, SMART POST EARNING, CYBER REBOUND UPSIDE al posto di STRONG MOMENTUM dal 2/1/2027, scelta
dell'utente) e i titoli si scelgono di volta in volta con le schede di
analisi (web/analysis/<TICKER>.json): quale titolo, quanto metterci e quando uscire si decidono caso per caso. Nessuna
regola fissa da simulare: il portafoglio e' il REGISTRO delle scelte, data/etoro_picks.json, aggiornato in sessione.

  data/etoro_picks.json: {"capital": 1073.78, "currency": "USD", "watch": [id dei portafogli monitorati],
                          "trades": [{"ticker", "source" (id del portafoglio da cui viene), "buy_date" (apertura
                                      dell'acquisto), "amount" (quanto si investe, nella valuta del conto),
                                      "sell_date" (apertura della vendita, null se aperta), "why_en", "why_it"}],
                          "waiting": [scelte decise ma non ancora comprate, con la condizione d'ingresso (entry_en/it):
                                      non entrano nel conto; quando si compra passano in trades con la buy_date]}
  02/01/2027: META e MSCI, previsti per il 4/1, messi in attesa dall'utente (livelli tecnici d'ingresso).

Il conto: acquisto e vendita all'apertura delle date indicate, valutazione alla chiusura, frazioni di azione,
commissione FEE per ordine. Il conto e' in dollari: niente cambio (gli euro sono stati convertiti una volta sola). Formato dello stato
come src.portfolio.account.simulate (state["account"]): l'export lo usa al posto del conto standard (own_account).

Uso:  python -m src.portfolio.etoro_plan_portfolio          # ricostruisce lo stato dal registro
"""
import json
import os

import pandas as pd

from src.paths import data
from src.rank import price_cache

PID = "etoroplan"
START = "2027-01-04"          # 30/12: primi acquisti (META, MSCI) all'apertura del 4/1, allineati agli altri portafogli
PICKS = data("etoro_picks.json")
FEE = 1.0                      # per ordine (eToro, azioni USA)
BENCHMARK = "SPY"
WATCH = ["contrarian_aggr", "sectorrebound", "quality", "postearning", "cyberrebound"]   # i portafogli monitorati
NAMES = {"contrarian_aggr": "MOMENTUM PULLBACK", "sectorrebound": "SECTOR REBOUND UPSIDE", "quality": "QUALITY",
         "postearning": "SMART POST EARNING", "cyberrebound": "CYBER REBOUND UPSIDE",
         "aggressive": "STRONG MOMENTUM"}   # STRONG MOMENTUM monitorato fino al 2/1/2027: il nome resta per lo storico


def load_picks() -> dict:
    p = {"capital": 1000.0, "currency": "USD", "watch": WATCH, "trades": []}
    if os.path.exists(PICKS):
        p.update(json.load(open(PICKS, encoding="utf-8")))
    return p


def simulate(picks: dict, cache: pd.DataFrame, open_px, start: str = START) -> dict:
    """picks: il registro; cache: chiusure (indice = sedute); open_px(ticker, 'YYYY-MM-DD') -> apertura o None."""
    capital = float(picks.get("capital", 1000.0))
    trades_in = sorted(picks.get("trades", []), key=lambda t: (t["buy_date"], t["ticker"]))
    dates = [d.strftime("%Y-%m-%d") for d in cache.index if d.strftime("%Y-%m-%d") >= start]

    def close(t, d):
        if t not in cache.columns:
            return None
        s = cache[t].loc[:pd.Timestamp(d)].dropna()
        return float(s.iloc[-1]) if len(s) else None

    cash, realized = capital, 0.0
    pos, trades, rows, hist = {}, [], [], []
    for d in dates:
        sold = []
        for k, tr in enumerate(trades_in):
            key = (tr["ticker"], tr["buy_date"])
            if tr.get("sell_date") == d and key in pos:
                p = pos.pop(key)
                px = open_px(tr["ticker"], d) or p["last"]
                p["pnl"] += p["sh"] * (px - p["last"]) - FEE
                cash += p["sh"] * px - FEE
                realized += p["pnl"]
                sold.append({"ticker": tr["ticker"], "shares": p["sh"], "price": px, "prev": p["last"], "buy_price": p["bp"]})
                trades.append({"ticker": tr["ticker"], "in": p["in"], "out": d, "pnl": p["pnl"]})
        for tr in trades_in:
            key = (tr["ticker"], tr["buy_date"])
            if tr["buy_date"] == d and key not in pos and not (tr.get("sell_date") and tr["sell_date"] <= d):
                px = open_px(tr["ticker"], d) or close(tr["ticker"], d)
                amt = min(float(tr["amount"]), cash)
                if not px or amt <= FEE:
                    continue
                cash -= amt
                pos[key] = {"t": tr["ticker"], "sh": (amt - FEE) / px, "last": px, "bp": px, "in": d, "pnl": -FEE,
                            "src": tr.get("source")}
        for p in pos.values():
            c = close(p["t"], d) or p["last"]
            p["pnl"] += p["sh"] * (c - p["last"])
            p["last"] = c
        inv = sum(p["sh"] * p["last"] for p in pos.values())
        rows.append({"date": d, "equity": cash + inv, "invested": inv, "cash": cash, "realized": realized,
                     "holdings": [{"ticker": p["t"], "shares": p["sh"], "price": p["last"], "buy_price": p["bp"],
                                   "value": p["sh"] * p["last"]} for p in pos.values()], "sold": sold})
        b = close(BENCHMARK, d)
        hist.append({"date": d, "value": round(cash + inv, 2), "invested": round(inv, 2), "cash": round(cash, 2),
                     "realized": round(realized, 2), "bench": b, "bench_ticker": BENCHMARK,
                     "holdings": [{"ticker": p["t"], "shares": round(p["sh"], 6), "price": p["last"], "buy_price": p["bp"],
                                   "via": [p["src"]] if p["src"] else []} for p in sorted(pos.values(), key=lambda x: x["t"])]})
    trades += [{"ticker": p["t"], "in": p["in"], "out": None, "pnl": p["pnl"]} for p in pos.values()]
    positions = {p["t"]: {"shares": p["sh"], "buy_price": p["bp"], "buy_date": p["in"], "last_price": p["last"],
                          "amount": round(p["sh"] * p["bp"] + FEE, 2), "via": [NAMES.get(p["src"], p["src"] or "")]}
                 for p in pos.values()}
    return {"capital0": capital, "cash": round(cash, 2), "positions": positions, "history": hist,
            "_last_val": hist[-1]["value"] if hist else capital, "last_rebalance": None,
            "watch": picks.get("watch", WATCH), "currency": picks.get("currency", "USD"),
            "account": {"capital": capital, "frac": 1.0, "rows": rows, "trades": trades}}


def _opens():
    o = price_cache.load_opens()
    return lambda t, d: price_cache._open_lookup(o, t, d)


def build_state(start: str = START) -> dict:
    """Dal registro (serve anche a next_open, che aggiunge sedute finte al cache: gli acquisti della prossima apertura)."""
    return simulate(load_picks(), price_cache.load(), _opens(), start)


def main():
    st = build_state()
    A = st["account"]
    eq = A["rows"][-1]["equity"] if A["rows"] else st["capital0"]
    print(f"[{PID}] {len(st['history'])} sedute, conto {eq:,.0f} {st['currency']} ({(eq / st['capital0'] - 1) * 100:+.1f}%), "
          f"aperte {sorted(st['positions'])}, operazioni {len(A['trades'])}")
    with open(data(f"portfolio_state_{PID}.json"), "w") as f:
        json.dump(st, f, indent=2)


if __name__ == "__main__":
    main()
