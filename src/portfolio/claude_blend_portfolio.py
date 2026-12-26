"""
claude_blend_portfolio.py — Portafoglio CLAUDE (25/12/2026): i quattro portafogli CLAUDE in un conto solo.

Non e' un blend del recap (media dei rendimenti a pesi uguali ribilanciata ogni mese): e' un portafoglio vero, con le
posizioni di SECTOR REBOUND CLAUDE, MOMENTUM PULLBACK CLAUDE, QUALITY CLAUDE e SMART POST EARNING CLAUDE messe
insieme seduta per seduta. Ogni titolo tenuto da almeno uno dei quattro e' una posizione; un titolo tenuto da piu'
d'uno resta una posizione sola. Entra quando lo compra il primo, esce quando lo ha venduto l'ultimo.

Il conto lo fa l'export come per gli altri (src.portfolio.account): $100.000, a ogni ingresso o uscita TUTTO il
capitale (account_frac 1.0: dal 2/11 ha sempre 7 titoli o piu') diviso in parti uguali fra le posizioni aperte.

Parte il 2/11/2026, il primo giorno con tutti e quattro attivi (prima c'erano solo 1-2 titoli, il conto sarebbe
stato tutto su uno). I titoli gia' tenuti quel giorno (comprati prima dagli altri) entrano all'apertura del 2/11.

BEST 4 (best4, 25/12, richiesta dell'utente): lo stesso conto con i quattro portafogli BASE, senza il
controllo di Claude (SECTOR REBOUND UPSIDE, MOMENTUM PULLBACK, QUALITY, SMART POST EARNING), dallo stesso 2/11:
serve a misurare quanto aggiunge il giudizio di Claude a parita' di regole.

Uso:  python -m src.portfolio.claude_blend_portfolio            # tutti e due
      python -m src.portfolio.claude_blend_portfolio best4
"""
import importlib
import json
import os

from src.paths import data
from src.portfolio import account as acc
from src.rank import price_cache

PID = "claudeblend"
START = "2026-11-02"
# componenti: pid -> (modulo, nome sul sito)
PARTS = {
    "sectorreboundclaude": ("src.portfolio.sector_rebound_claude_portfolio", "SECTOR REBOUND CLAUDE"),
    "momentumpullbackclaude": ("src.portfolio.momentum_pullback_claude_portfolio", "MOMENTUM PULLBACK CLAUDE"),
    "qualityclaude": ("src.portfolio.quality_claude_portfolio", "QUALITY CLAUDE"),
    "postearningclaude": ("src.portfolio.post_earning_claude_portfolio", "SMART POST EARNING CLAUDE"),
}
RULES_PARTS = {
    "sectorrebound": ("src.portfolio.sector_rebound_portfolio", "SECTOR REBOUND UPSIDE"),
    "contrarian_aggr": ("src.portfolio.contrarian_aggressive_portfolio", "MOMENTUM PULLBACK"),
    "quality": ("src.portfolio.quality_portfolio", "QUALITY"),
    "postearning": ("src.portfolio.post_earning_portfolio", "SMART POST EARNING"),
}
BLENDS = {"claudeblend": PARTS, "best4": RULES_PARTS}
NAMES = {pid: name for parts in BLENDS.values() for pid, (_, name) in parts.items()}


def merge(states: dict, start: str = START, open_px=None) -> dict:
    """Unisce le storie dei componenti {pid: stato} in uno stato. open_px(ticker, data) -> apertura o None, per il
    prezzo d'ingresso dei titoli gia' tenuti il giorno di partenza (fallback: la chiusura di quel giorno)."""
    open_px = open_px or (lambda t, d: None)
    hists = {pid: {h["date"]: h for h in st.get("history", [])} for pid, st in states.items()}
    dates = sorted({d for h in hists.values() for d in h if d >= start})
    last = {pid: None for pid in states}            # ultima seduta nota di ogni componente (se ne manca una)
    hist, held = [], {}                             # held: ticker -> {buy_price, buy_date}
    for d in dates:
        cur, bench = {}, None
        for pid in states:
            h = hists[pid].get(d) or last[pid]
            if h is None:
                continue
            last[pid] = h
            if h["date"] == d and h.get("bench") is not None and bench is None:
                bench = (h.get("bench"), h.get("bench_ticker"))
            for x in h.get("holdings") or []:
                c = cur.setdefault(x["ticker"], {"ticker": x["ticker"], "price": x.get("price"), "buy_price": x.get("buy_price"),
                                                 "via": []})
                c["via"].append(pid)
        for t in [t for t in held if t not in cur]:
            del held[t]
        for t, c in cur.items():
            if t not in held:
                bp = c["buy_price"]
                if d == start or not bp:            # gia' tenuto da un componente: si compra all'apertura di oggi
                    bp = open_px(t, d) or c["price"]
                held[t] = {"buy_price": bp, "buy_date": d}
            c["buy_price"] = held[t]["buy_price"]
        row = {"date": d, "holdings": [{"ticker": t, "shares": 0.0, "price": c["price"], "buy_price": c["buy_price"],
                                        "via": c["via"]} for t, c in sorted(cur.items())]}
        if bench:
            row["bench"], row["bench_ticker"] = bench
        hist.append(row)
    # valore del conto (stessa regola dell'export), cosi' anche lo stato ha quote e valore
    A = acc.simulate(hist, open_px, frac=1.0)
    rows = {r["date"]: r for r in A["rows"]}
    for h in hist:
        r = rows[h["date"]]
        sh = {x["ticker"]: x["shares"] for x in r["holdings"]}
        for x in h["holdings"]:
            x["shares"] = round(sh.get(x["ticker"], 0.0), 6)
        h.update(value=round(r["equity"], 2), invested=round(r["invested"], 2), cash=round(r["cash"], 2),
                 realized=round(r["realized"], 2))
    positions = {}
    if hist:
        for x in hist[-1]["holdings"]:
            positions[x["ticker"]] = {"shares": x["shares"], "buy_price": x["buy_price"],
                                      "buy_date": held[x["ticker"]]["buy_date"], "last_price": x["price"],
                                      "via": [NAMES.get(p, p) for p in x["via"]]}
    return {"capital0": acc.CAPITAL, "cash": hist[-1]["cash"] if hist else acc.CAPITAL, "positions": positions,
            "history": hist, "_last_val": hist[-1]["value"] if hist else acc.CAPITAL,
            "last_rebalance": hist[-1]["date"] if hist else None}


def _opens():
    o = price_cache.load_opens()               # solo lettura: le aperture mancanti le scarica l'export
    return lambda t, d: price_cache._open_lookup(o, t, d)


def build_state(pid: str = PID) -> dict:
    """Ricostruisce i quattro componenti con i loro motori (serve a next_open, che aggiunge sedute finte)."""
    states = {p: importlib.import_module(mod).build_state() for p, (mod, _) in BLENDS[pid].items()}
    return merge(states, open_px=_opens())


def load_states(pid: str = PID) -> dict:
    out = {}
    for p in BLENDS[pid]:
        path = data(f"portfolio_state_{p}.json")
        if os.path.exists(path):
            with open(path) as f:
                out[p] = json.load(f)
    return out


def main(pids=None):
    for pid in pids or list(BLENDS):
        st = merge(load_states(pid), open_px=_opens())
        with open(data(f"portfolio_state_{pid}.json"), "w") as f:
            json.dump(st, f, indent=2)
        print(f"[{pid}] {len(st['history'])} sedute dal {START}, {len(st['positions'])} posizioni {sorted(st['positions'])}, "
              f"conto {(st['_last_val'] / acc.CAPITAL - 1) * 100:+.2f}%")


if __name__ == "__main__":
    import sys
    main(sys.argv[1:] or None)
