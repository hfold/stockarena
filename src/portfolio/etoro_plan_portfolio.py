"""
etoro_plan_portfolio.py — Portafoglio ETORO (26/12/2026, il piano dell'utente per il conto eToro da gennaio 2027).

Un conto vero da $2.000 diviso in due conti separati da $1.000, ognuno con la sua regola, come li gestira' l'utente:

  MOMENTUM PULLBACK CLAUDE ($1.000): a ogni ribilancio mensile si comprano i 3 MIGLIORI fra i titoli che Claude ha
      promosso (COMPRA) in quel giro, nell'ordine del portafoglio (value + qualita' alla data del segnale, il piu' sano
      prima). Ogni posizione vale 1/6 del conto MOMENTUM PULLBACK (le posizioni durano 2 mesi e si sovrappongono: a
      regime 3 + 3). Si vende all'apertura in cui la vende MOMENTUM PULLBACK CLAUDE (fine dei 2 mesi, o SCARTA di Claude
      su un titolo gia' tenuto); se a fine giro il titolo e' ricomprato dal motore ed e' ancora fra i 3 migliori, si tiene.
  SECTOR REBOUND CLAUDE ($1.000): si compra ogni titolo nuovo di SECTOR REBOUND CLAUDE, nell'ordine del portafoglio
      (upside), finche' le posizioni aperte sono meno di 3; ogni posizione vale 1/3 del conto SECTOR REBOUND; un segnale
      con 3 posizioni gia' aperte si salta. Si vende quando la vende SECTOR REBOUND CLAUDE.

Niente ribilanciamenti (le posizioni restano quelle comprate, come su un conto piccolo); commissione di $1 per ordine
(eToro, azioni USA), pagata dal conto che fa l'ordine; frazioni di azione ammesse; acquisti e vendite all'apertura,
valutazione alla chiusura. Un titolo gia' tenuto da un conto non si compra nell'altro.

Il conto lo calcola questo modulo (state["account"], stesso formato di src.portfolio.account.simulate): l'export lo usa
al posto del conto standard (own_account in PORTFOLIOS).

Parte il 4/1/2027 (acquisti del giro del 31/12). Per vedere come sarebbe andato prima:
    python -m src.portfolio.etoro_plan_portfolio --from 2026-11-02      # stampa soltanto, non scrive lo stato
Uso:  python -m src.portfolio.etoro_plan_portfolio
"""
import argparse
import importlib
import json
import os

import pandas as pd

from src.paths import data
from src.rank import price_cache

PID = "etoroplan"
START = "2027-01-04"
CAPITAL = 2000.0
FEE = 1.0                      # dollari per ordine
MIN_ORDER = 20.0               # sotto questa cifra non si compra
SLEEVES = {
    # conto: (portafoglio seguito, modulo, nome, capitale, quota di ogni posizione, max posizioni, max acquisti per giro)
    "mp": ("momentumpullbackclaude", "src.portfolio.momentum_pullback_claude_portfolio", "MOMENTUM PULLBACK CLAUDE",
           1000.0, 1 / 6, None, 3),
    "sr": ("sectorreboundclaude", "src.portfolio.sector_rebound_claude_portfolio", "SECTOR REBOUND CLAUDE",
           1000.0, 1 / 3, 3, None),
}


def _vq_order() -> dict:
    """{data del segnale: {ticker: value_p + quality_p}} dal ranking_history (l'ordine di MOMENTUM PULLBACK)."""
    p = data("ranking_history.csv")
    if not os.path.exists(p):
        return {}
    rh = pd.read_csv(p, usecols=["date", "ticker", "value_p", "quality_p"])
    rh["vq"] = rh["value_p"].fillna(0) + rh["quality_p"].fillna(0)
    return {d: dict(zip(g["ticker"], g["vq"])) for d, g in rh.groupby("date")}


def simulate(states: dict, open_px, start: str = START, vq: dict = None) -> dict:
    """states: {'mp': stato di MOMENTUM PULLBACK CLAUDE, 'sr': stato di SECTOR REBOUND CLAUDE}.
    Ritorna {history (formato degli stati), positions, account: {capital, frac, rows, trades}}."""
    vq = vq if vq is not None else _vq_order()
    hists = {k: {h["date"]: h for h in st.get("history", [])} for k, st in states.items()}
    dates = sorted({d for h in hists.values() for d in h if d >= start})
    # giri di MOMENTUM PULLBACK: ingresso -> i 3 migliori fra i promossi
    mp_rounds = {}
    for r in states.get("mp", {}).get("rounds", []):
        sc = vq.get(r["signal"], {})
        mp_rounds[r["entry"]] = sorted(r.get("bought", []), key=lambda t: (-sc.get(t, 0), t))[:SLEEVES["mp"][6]]
    # ordine di SECTOR REBOUND: quello del giro del motore
    sr_prio = {}
    for i, r in enumerate(states.get("sr", {}).get("rounds", [])):
        for j, t in enumerate(r.get("bought", [])):
            sr_prio[(r["entry"], t)] = (i, j)
    cash = {k: SLEEVES[k][3] for k in SLEEVES}
    pos = {}                     # ticker -> {sleeve, sh, last, bp, in, pnl, mbp (prezzo d'acquisto del lotto del motore)}
    realized, trades, rows, hist = 0.0, [], [], []
    # alla partenza le posizioni gia' aperte dai motori NON si comprano in ritardo: si parte dai segnali nuovi
    last_h = {k: max((h for dd, h in hists[k].items() if dd < start), key=lambda h: h["date"], default=None) for k in SLEEVES}
    prev_model = {k: {x["ticker"]: x for x in (last_h[k] or {}).get("holdings") or []} for k in SLEEVES}
    for d in dates:
        model = {}
        for k in SLEEVES:
            h = hists[k].get(d) or last_h[k]
            last_h[k] = h
            model[k] = {x["ticker"]: x for x in (h or {}).get("holdings") or []}
        sold = []

        def sell(t):
            nonlocal realized
            p = pos.pop(t)
            px = open_px(t, d) or p["last"]
            p["pnl"] += p["sh"] * (px - p["last"]) - FEE
            cash[p["sleeve"]] += p["sh"] * px - FEE
            realized += p["pnl"]
            sold.append({"ticker": t, "shares": p["sh"], "price": px, "prev": p["last"], "buy_price": p["bp"]})
            trades.append({"ticker": t, "in": p["in"], "out": d, "pnl": p["pnl"]})

        def buy(k, t, x):
            p_open = {t2: (open_px(t2, d) or p2["last"]) for t2, p2 in pos.items() if p2["sleeve"] == k}
            eq = cash[k] + sum(pos[t2]["sh"] * v for t2, v in p_open.items())
            amt = min(cash[k], eq * SLEEVES[k][4])
            if amt < MIN_ORDER:
                return
            px = x.get("buy_price") or x.get("price")
            if not px:
                return
            cash[k] -= amt
            pos[t] = {"sleeve": k, "sh": (amt - FEE) / px, "last": px, "bp": px, "in": d, "pnl": -FEE,
                      "mbp": x.get("buy_price")}

        targets = mp_rounds.get(d)
        # 1) uscite: il motore non lo tiene piu', oppure (MOMENTUM PULLBACK) il lotto del motore e' finito e ricomprato
        #    oggi ma il titolo non e' fra i 3 migliori del giro
        for t in list(pos):
            k = pos[t]["sleeve"]
            m = model[k].get(t)
            if m is None:
                sell(t)
            elif k == "mp" and targets is not None and m.get("buy_price") != pos[t]["mbp"] and t not in targets:
                sell(t)
            elif k == "mp" and m.get("buy_price") != pos[t]["mbp"]:
                pos[t]["mbp"] = m.get("buy_price")          # ricomprato dal motore e ancora fra i 3: si tiene
        # 2) MOMENTUM PULLBACK: al giro, i 3 migliori promossi che il motore tiene oggi
        if targets:
            for t in targets:
                if t not in pos and t in model["mp"]:
                    buy("mp", t, model["mp"][t])
        # 3) SECTOR REBOUND: i titoli nuovi del motore, nell'ordine del giro, finche' le posizioni sono meno di 3
        new = [t for t in model["sr"] if t not in prev_model["sr"]]
        for t in sorted(new, key=lambda t: sr_prio.get((d, t), (99, 99))):
            if t in pos or sum(1 for p in pos.values() if p["sleeve"] == "sr") >= SLEEVES["sr"][5]:
                continue
            buy("sr", t, model["sr"][t])
        prev_model = model
        # 4) valutazione alla chiusura
        for t, p in pos.items():
            m = model[p["sleeve"]].get(t) or {}
            c = m.get("price") or p["last"]
            p["pnl"] += p["sh"] * (c - p["last"])
            p["last"] = c
        inv = sum(p["sh"] * p["last"] for p in pos.values())
        tot_cash = sum(cash.values())
        rows.append({"date": d, "equity": tot_cash + inv, "invested": inv, "cash": tot_cash, "realized": realized,
                     "holdings": [{"ticker": t, "shares": p["sh"], "price": p["last"], "buy_price": p["bp"],
                                   "value": p["sh"] * p["last"]} for t, p in pos.items()], "sold": sold})
        b = next((hists[k][d] for k in SLEEVES if d in hists[k] and hists[k][d].get("bench") is not None), None)
        row = {"date": d, "value": round(tot_cash + inv, 2), "invested": round(inv, 2), "cash": round(tot_cash, 2),
               "realized": round(realized, 2),
               "holdings": [{"ticker": t, "shares": round(p["sh"], 6), "price": p["last"], "buy_price": p["bp"],
                             "via": [SLEEVES[p["sleeve"]][0]]} for t, p in sorted(pos.items())]}
        if b:
            row["bench"], row["bench_ticker"] = b["bench"], b.get("bench_ticker")
        hist.append(row)
    trades += [{"ticker": t, "in": p["in"], "out": None, "pnl": p["pnl"]} for t, p in pos.items()]
    positions = {t: {"shares": p["sh"], "buy_price": p["bp"], "buy_date": p["in"], "last_price": p["last"],
                     "amount": round(p["sh"] * p["bp"] + FEE, 2),
                     "via": [SLEEVES[p["sleeve"]][2]]} for t, p in pos.items()}
    return {"capital0": CAPITAL, "cash": round(sum(cash.values()), 2), "positions": positions, "history": hist,
            "_last_val": hist[-1]["value"] if hist else CAPITAL, "last_rebalance": hist[-1]["date"] if hist else None,
            "sleeves": {k: {"cash": round(cash[k], 2), "positions": sorted(t for t, p in pos.items() if p["sleeve"] == k)}
                        for k in SLEEVES},
            "account": {"capital": CAPITAL, "frac": 1.0, "rows": rows, "trades": trades}}


def _opens():
    o = price_cache.load_opens()
    return lambda t, d: price_cache._open_lookup(o, t, d)


def build_state(start: str = START) -> dict:
    """Ricostruisce i due portafogli seguiti con i loro motori (serve a next_open, che aggiunge sedute finte)."""
    states = {k: importlib.import_module(s[1]).build_state() for k, s in SLEEVES.items()}
    return simulate(states, _opens(), start)


def load_states() -> dict:
    out = {}
    for k, s in SLEEVES.items():
        p = data(f"portfolio_state_{s[0]}.json")
        if os.path.exists(p):
            out[k] = json.load(open(p))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--from", dest="start", default=START, help="prima seduta (prima del 4/1: solo stampa)")
    a = ap.parse_args()
    st = simulate(load_states(), _opens(), a.start)
    A = st["account"]
    eq = A["rows"][-1]["equity"] if A["rows"] else CAPITAL
    print(f"[{PID}] dal {a.start}: {len(st['history'])} sedute, conto ${eq:,.0f} ({(eq / CAPITAL - 1) * 100:+.1f}%), "
          f"ordini {2 * sum(1 for t in A['trades'] if t['out']) + sum(1 for t in A['trades'] if not t['out'])}, "
          f"aperte {st['sleeves']}")
    for t in A["trades"]:
        print(f"   {t['ticker']:5s} {t['in']} -> {t['out'] or 'aperta'}  {t['pnl']:+8.2f}$")
    if a.start == START:
        with open(data(f"portfolio_state_{PID}.json"), "w") as f:
            json.dump(st, f, indent=2)


if __name__ == "__main__":
    main()
