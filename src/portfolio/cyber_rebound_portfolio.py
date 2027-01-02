"""
cyber_rebound_portfolio.py — Portafoglio CYBER REBOUND UPSIDE (categoria THEMATIC, 02/01/2027, forward test).

Tema cybersecurity (pagina theme_cyber.html): i titoli di sicurezza informatica dell'S&P 500 comprati quando e' in
ipervenduto tutta la tecnologia, non il loro sotto-settore.

  UNIVERSO:  UNIVERSE, i titoli cyber dell'S&P 500 (quelli con l'upside degli analisti nel ranking); chi esce
             dall'indice esce anche da qui (filtro sui membri attuali).
  SEGNALE:   alla chiusura della seduta d XLK ha RSI14 < 30 oppure prezzo < media 20 - 2.5 dev.st. (stessa regola di
             ETF REBOUND / SECTOR REBOUND UPSIDE).
  SCELTA:    fra i titoli dell'universo con chiusura SOPRA LA MEDIA A 200 SEDUTE e non gia' in portafoglio, quelli con
             l'upside piu' alto nel ranking piu' recente (<= d), fino a riempire MAX_POS=3 posti (02/01/2027, deciso
             con l'utente: top 3 al posto di 5; sui 7 titoli S&P 2016-26 col conto del sito 11.5%/anno dd -11.9 contro
             10.7/-10.9 con 5 e 10.9/-10.9 con tutti; dal 1/9/2026 +14.1% contro +12.9 e +10.3).
  ESECUZIONE: acquisto all'open della seduta dopo il segnale.
  USCITA:    ogni titolo esce da solo, all'open della seduta dopo che sono passate HOLD=63 sedute dall'ingresso
             (niente stop, niente uscita sull'RSI).

Prove (02/01/2027, paniere cyber 2016-26 ricostruito coi prezzi, cyber_entries in memoria): XLK ipervenduto + titolo
sopra la media a 200 + 63 sedute 21.4%/anno con calo massimo -19% (tenere il paniere 28%/anno, -48%); investito 30% del
tempo. Peggio: uscita sull'RSI (8.7%), 42 sedute (15%), stop -15%, ipervenduto di HACK/CIBR o del titolo, filtro su HACK.
L'upside non ha storico prima di settembre 2026 (nel test l'ordine era il calo dal massimo a 12 mesi); sui 4 segnali
dell'autunno 2026 fra i titoli S&P l'upside ha ordinato bene.

Uso:  python -m src.portfolio.cyber_rebound_portfolio
"""
import json

import pandas as pd

from src.paths import data
from src.rank import price_cache
from src.portfolio.perf import real_pct, cand_hist
from src.portfolio.etf_rebound_portfolio import indicators, RSI_IN, Z_IN

PID = "cyberrebound"
BENCHMARK = "SPY"
SIGNAL_ETF = "XLK"
START = "2026-09-01"
POSITION_EUR = 2000.0
CAPITAL0 = 10000.0
MAX_POS = 3
HOLD = 63
MA_LONG = 200
# titoli cyber dell'S&P 500 (scelti con l'utente il 02/01/2027): sicurezza di rete, endpoint, identita', consumatori,
# piu' AKAM e FFIV (sicurezza per meta' del business, molto correlati al tema). Il tema completo (anche i non S&P,
# senza upside) e' in export_theme_cyber.BASKET.
UNIVERSE = ["PANW", "CRWD", "FTNT", "OKTA", "GEN", "AKAM", "FFIV"]


def members(cache) -> list:
    """i titoli di UNIVERSE ancora nell'S&P 500 e con prezzo nel cache."""
    con = pd.read_csv(data("sp500_constituents.csv"))
    sp = set(con["Symbol"].astype(str).str.replace(".", "-", regex=False))
    return [t for t in UNIVERSE if t in sp and t in cache.columns]


def build_state(start: str = START) -> dict:
    cache = price_cache.load()
    for t in (SIGNAL_ETF, BENCHMARK):
        if t not in cache.columns:
            raise RuntimeError(f"{t} mancante nel price cache")
    sedute = list(cache.index)
    date_idx = {d.strftime("%Y-%m-%d"): i for i, d in enumerate(sedute)}
    bser = price_cache.series(cache, BENCHMARK)
    rsi, z = indicators(cache, [SIGNAL_ETF])
    uni = members(cache)
    ma = cache[uni].astype(float).rolling(MA_LONG).mean()
    rh = pd.read_csv(data("ranking_history.csv"), usecols=["date", "ticker", "upside_p"])
    rh["date"] = pd.to_datetime(rh["date"]).dt.strftime("%Y-%m-%d")
    rh = rh[rh["ticker"].isin(uni)]
    UP = {d: dict(zip(g["ticker"], g["upside_p"])) for d, g in rh.groupby("date")}
    rank_dates = sorted(UP)
    date = [d.strftime("%Y-%m-%d") for d in sedute if d.strftime("%Y-%m-%d") >= start]

    def px(tk, i):
        v = cache[tk].iat[i]
        return float(v) if pd.notna(v) else None

    def signal(i):
        r, zz = rsi[SIGNAL_ETF].iat[i], z[SIGNAL_ETF].iat[i]
        return bool((pd.notna(r) and r < RSI_IN) or (pd.notna(zz) and zz < Z_IN))

    def ranked(i):
        """[(ticker, upside_p, sopra la media a 200)] dell'universo, upside piu' alto prima (senza upside in fondo)."""
        d = sedute[i].strftime("%Y-%m-%d")
        rd = [x for x in rank_dates if x <= d]
        u = UP[rd[-1]] if rd else {}
        out = []
        for t in uni:
            c, m = cache[t].iat[i], ma[t].iat[i]
            out.append((t, u.get(t), bool(pd.notna(c) and pd.notna(m) and c > m)))
        return sorted(out, key=lambda x: -(x[1] if pd.notna(x[1]) else -1e9))

    def simulate(opens):
        positions, history, rounds = {}, [], []
        realized_cum, cash = 0.0, 0.0
        pend_entry, pend_exit = [], []
        need = set()
        for k, d in enumerate(date):
            i = date_idx[d]
            flow = 0.0
            for tk in pend_exit:
                if tk in positions:
                    need.add((tk, d))
                    p = (opens(tk, i) if opens else None) or px(tk, i)
                    if p:
                        val = positions[tk]["shares"] * p
                        cash += val
                        realized_cum += val - POSITION_EUR
                    r = positions.pop(tk).get("round")
                    if r is not None:
                        rounds[r]["exit"] = d
            sig_d = date[k - 1] if k else None
            for tk in pend_entry:
                if tk in positions or len(positions) >= MAX_POS:
                    continue
                need.add((tk, d))
                p = (opens(tk, i) if opens else None) or px(tk, i)
                if p:
                    rounds.append({"etf": SIGNAL_ETF, "signal": sig_d, "entry": d, "candidates": [tk], "bought": [tk],
                                   "exit": None})
                    positions[tk] = {"shares": POSITION_EUR / p, "buy_price": p, "buy_date": d, "entry_i": i,
                                     "via": SIGNAL_ETF, "round": len(rounds) - 1}
                    coperto = min(cash, POSITION_EUR)
                    cash -= coperto
                    flow += POSITION_EUR - coperto
            # decisioni alla chiusura
            pend_exit = [tk for tk, pos in positions.items() if i - pos["entry_i"] >= HOLD]
            free = MAX_POS - len(positions) + len(pend_exit)
            pend_entry = []
            if signal(i) and free > 0:
                pend_entry = [t for t, u, above in ranked(i) if above and pd.notna(u) and t not in positions][:free]
            holds, val = [], cash
            for tk, pos in positions.items():
                p = px(tk, i) or pos["buy_price"]
                val += pos["shares"] * p
                holds.append({"ticker": tk, "shares": round(pos["shares"], 6), "price": round(p, 4),
                              "buy_price": round(pos["buy_price"], 4)})
            bp = bser[bser.index <= sedute[i]]
            bp = float(bp.iloc[-1]) if len(bp) else None
            point = {"date": d, "value": round(val, 2), "invested": round(POSITION_EUR * len(positions), 2),
                     "realized": round(realized_cum, 2), "cash": round(cash, 2),
                     "holdings": sorted(holds, key=lambda x: -x["shares"] * x["price"]),
                     "bench": round(bp, 4) if bp else None, "bench_ticker": BENCHMARK}
            if flow:
                point["flow"] = round(flow, 2)
            history.append(point)
        return positions, history, cash, need, rounds

    _, _, _, need, _ = simulate(None)
    ops = price_cache.ensure_opens(sorted(need)) if need else price_cache.load_opens()
    positions, history, cash, _, rounds = simulate(
        lambda tk, i: price_cache.open_price(ops, tk, sedute[i].strftime("%Y-%m-%d")))

    # CANDIDATI (pagina STOCKS ?pf=cyberrebound): l'universo per upside; IN = chi entrerebbe all'open di domani
    def cands(i, held):
        d = sedute[i].strftime("%Y-%m-%d")
        sig = signal(i)
        free = MAX_POS - len(held)
        items = []
        for t, u, above in ranked(i):
            ok = sig and above and pd.notna(u) and t not in held and free > 0
            if ok:
                free -= 1
            items.append({"t": t, "zone": "in" if ok else ""})
        r, zz = rsi[SIGNAL_ETF].iat[i], z[SIGNAL_ETF].iat[i]
        return {"date": d, "entry": MAX_POS, "keep": None, "event": True, "items": items,
                "signal": {"etf": SIGNAL_ETF, "rsi": round(float(r), 1) if pd.notna(r) else None,
                           "z": round(float(zz), 2) if pd.notna(zz) else None, "oversold": sig},
                "above_ma200": [t for t, _, above in ranked(i) if above]}
    cand = {}
    for d in date:
        i = date_idx[d]
        held = {r["bought"][0] for r in rounds if r["entry"] <= d and (r["exit"] is None or r["exit"] > d)}
        cand[d] = cands(i, held)

    last = len(sedute) - 1
    pos_out = {tk: {"shares": p["shares"], "buy_price": p["buy_price"], "buy_date": p["buy_date"], "via": p["via"],
                    "last_price": px(tk, last) or p["buy_price"]} for tk, p in positions.items()}
    return {"capital0": CAPITAL0, "cash": round(cash, 2), "positions": pos_out, "history": history,
            "_last_val": history[-1]["value"] if history else 0.0, "last_rebalance": None, "rounds": rounds,
            "candidates": cand[date[-1]] if cand else None, "cand_hist": cand_hist(cand) if cand else None}


def main():
    st = build_state()
    with open(data(f"portfolio_state_{PID}.json"), "w") as f:
        json.dump(st, f, indent=2)
    print(f"[{PID}] ricostruito: {len(st['history'])} sedute, posizioni {sorted(st['positions'])}, "
          f"giri {len(st['rounds'])}, rendimento {real_pct(st) or 0.0:+.2f}% (REAL)")


if __name__ == "__main__":
    main()
