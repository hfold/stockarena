"""
trend_following_portfolio.py — Portafoglio TREND FOLLOWING (multi-asset, ribilancio mensile).

Trend following ASSOLUTO (time-series momentum): non una classifica, ma ogni ETF per conto suo. Si tiene ogni ETF il cui
momentum 12-1 e' positivo, con un peso per RISCHIO; quello che non e' in trend resta in cash. Quanto e' investito lo
decide il mercato: 21-23 ETF su 28 nei rialzi (2021, 2023), 4 a fine 2022 (energia, petrolio, dollaro, utility).

  UNIVERSO: i 28 ETF di sector_etf_portfolio.ALL_ETFS (11 settori SPDR + 17 multi-asset: indici USA, esteri, oro,
            argento, petrolio, obbligazioni, dollaro).
  SEGNALE:  all'ultima seduta del mese, momentum 12-1 (rendimento da 252 a 21 sedute fa) di ogni ETF.
  PESI:     ETF con momentum > 0: peso = (TARGET_VOL / volatilita' a 63 sedute) / 28, al massimo 3/28; se la somma supera
            il 100% si riscala (niente leva). Il resto in cash. Un ETF calmo (IEF) pesa piu' di uno agitato (SLV).
  ESECUZIONE: all'open della prima seduta del mese si riporta ogni posizione al peso nuovo (anche chi resta viene
            ridimensionato); chi ha momentum negativo si vende. Costo 0.1% sul turnover dedotto dal cash.

Backtest 6 anni (11/2021-11/2026, 28 ETF, 20% di vol per posizione, cash in SHY): +6.7% l'anno, vol 8.6%, max DD
-10.8%, beta 0.41, nei 6 mesi peggiori di SPY -2.0% in media contro -7.2%; 2022 -6.6% (SPY -18.2%, 60/40 -16.4%).
Batte SPY solo nel 2022: e' la parte DIFENSIVA del paniere, non un motore. 50% SPY + 50% TREND: +9.4% l'anno, DD -16.4%
contro il 60/40 +6.6%, DD -21%. Robusto: 12 mesi, 12-1 o media 3/6/12, 17 o 28 ETF danno rendimento/vol 0.81-0.88 (a
10% di vol). Scartati: breakout (massimo 50/100/200 giorni, peggio), classifica per vicinanza al massimo a 52
settimane, filtro sulla qualita' del trend (R2).

Forward test dal 2026-09-01 con capitale iniziale CAPITAL0, formato stato identico agli altri, idempotente.

Uso:  python -m src.portfolio.trend_following_portfolio
"""
import json

import numpy as np
import pandas as pd

from src.paths import data
from src.rank import price_cache
from src.portfolio.perf import real_pct
from src.portfolio.sector_etf_portfolio import ALL_ETFS

PID = "trendfollow"
BENCHMARK = "SPY"
START = "2026-09-01"
CAPITAL0 = 10000.0
TARGET_VOL = 0.20          # volatilita' annua per posizione (diviso il numero di ETF)
MAX_MULT = 3.0             # peso massimo = 3 volte la quota uguale (1/28)
COST = 0.001               # costo sul turnover
LOOK, SKIP = 252, 21


def target_weights(cache: pd.DataFrame, i: int, vol: pd.DataFrame) -> dict:
    """{etf: peso} alla chiusura della seduta i: ETF con momentum 12-1 > 0, peso per rischio, somma <= 1."""
    n = len(ALL_ETFS)
    w = {}
    for t in ALL_ETFS:
        if i < LOOK:
            continue
        a, b = cache[t].iat[i - LOOK], cache[t].iat[i - SKIP]
        v = vol[t].iat[i]
        if pd.notna(a) and pd.notna(b) and a > 0 and b / a - 1 > 0 and pd.notna(v) and v > 0:
            w[t] = min(TARGET_VOL / v, MAX_MULT) / n
    tot = sum(w.values())
    if tot > 1:
        w = {t: x / tot for t, x in w.items()}
    return w


def build_state() -> dict:
    cache = price_cache.load()
    missing = [t for t in ALL_ETFS if t not in cache.columns]
    if missing:
        raise RuntimeError(f"ETF mancanti nel price cache: {missing} (vedi factor_ranking BENCHMARKS)")
    sedute = list(cache.index)
    date_idx = {d.strftime("%Y-%m-%d"): i for i, d in enumerate(sedute)}
    bser = price_cache.series(cache, BENCHMARK)
    vol = cache[ALL_ETFS].astype(float).pct_change(fill_method=None).rolling(63).std() * np.sqrt(252)
    date = [d.strftime("%Y-%m-%d") for d in sedute if d.strftime("%Y-%m-%d") >= START]
    # esecuzione: prima seduta di ogni mese (dal forward test), segnale alla seduta prima
    exec_days, seen = {}, set()
    for d in date:
        if d[:7] not in seen:
            seen.add(d[:7])
            i = date_idx[d]
            exec_days[d] = target_weights(cache, i - 1, vol)

    def px(tk, i):
        v = cache[tk].iat[i]
        return float(v) if pd.notna(v) else None

    need = sorted({(t, d) for d, w in exec_days.items() for t in ALL_ETFS})
    opens = price_cache.ensure_opens(need) if need else price_cache.load_opens()

    def open_at(tk, i):
        o = price_cache.open_price(opens, tk, sedute[i].strftime("%Y-%m-%d"))
        return o if o is not None else px(tk, i)

    pos, cash, history, last_w = {}, CAPITAL0, [], {}
    for d in date:
        i = date_idx[d]
        if d in exec_days:
            w = exec_days[d]
            value = cash + sum(p["shares"] * (open_at(t, i) or p["buy_price"]) for t, p in pos.items())
            # il costo del ribilancio si paga col capitale: i pesi si applicano al valore AL NETTO del costo stimato
            est = sum(abs(w.get(t, 0.0) * value - (pos[t]["shares"] * (open_at(t, i) or 0) if t in pos else 0.0))
                      for t in set(pos) | set(w))
            value -= est * COST
            turnover = 0.0
            new = {}
            for t in set(pos) | set(w):
                o = open_at(t, i)
                if not o:
                    if t in pos:
                        new[t] = pos[t]
                    continue
                old_eur = pos[t]["shares"] * o if t in pos else 0.0
                tgt_eur = w.get(t, 0.0) * value
                turnover += abs(tgt_eur - old_eur)
                if tgt_eur > 0:
                    sh = tgt_eur / o
                    if t in pos:      # prezzo medio di carico: si aggiorna solo se si compra di piu'
                        bp = pos[t]["buy_price"] if sh <= pos[t]["shares"] else \
                            (pos[t]["shares"] * pos[t]["buy_price"] + (sh - pos[t]["shares"]) * o) / sh
                        new[t] = {"shares": sh, "buy_price": bp, "buy_date": pos[t]["buy_date"]}
                    else:
                        new[t] = {"shares": sh, "buy_price": o, "buy_date": d}
            pos = new
            cash = max(0.0, value - sum(p["shares"] * open_at(t, i) for t, p in pos.items() if open_at(t, i)))
            last_w = w
        holds, val = [], cash
        for t, p in pos.items():
            pr = px(t, i) or p["buy_price"]
            val += p["shares"] * pr
            holds.append({"ticker": t, "shares": round(p["shares"], 6), "price": round(pr, 4), "buy_price": round(p["buy_price"], 4)})
        bp = bser[bser.index <= sedute[i]]
        bp = float(bp.iloc[-1]) if len(bp) else None
        history.append({"date": d, "value": round(val, 2), "invested": round(val - cash, 2), "realized": 0.0,
                        "cash": round(cash, 2), "holdings": sorted(holds, key=lambda x: -x["shares"] * x["price"]),
                        "bench": round(bp, 4) if bp else None, "bench_ticker": BENCHMARK})

    last = len(sedute) - 1
    pos_out = {t: {"shares": p["shares"], "buy_price": p["buy_price"], "buy_date": p["buy_date"],
                   "last_price": px(t, last) or p["buy_price"]} for t, p in pos.items()}
    return {"capital0": CAPITAL0, "cash": round(cash, 2), "positions": pos_out, "history": history,
            "_last_val": history[-1]["value"] if history else 0.0,
            "last_rebalance": max(exec_days) if exec_days else None,
            "weights": {t: round(float(x) * 100, 1) for t, x in sorted(last_w.items(), key=lambda kv: -kv[1])},
            "next_weights": {t: round(float(x) * 100, 1) for t, x in sorted(target_weights(cache, last, vol).items(), key=lambda kv: -kv[1])}}


def main():
    st = build_state()
    with open(data(f"portfolio_state_{PID}.json"), "w") as f:
        json.dump(st, f, indent=2)
    inv = sum(st["weights"].values())
    print(f"[{PID}] ricostruito: {len(st['history'])} sedute, {len(st['positions'])} ETF (investito {inv:.0f}%), "
          f"rendimento {real_pct(st) or 0.0:+.2f}% (REAL); pesi {st['weights']}")


if __name__ == "__main__":
    main()
