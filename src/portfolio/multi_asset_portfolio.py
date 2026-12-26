"""
multi_asset_portfolio.py — Portafoglio MULTI-ASSET MOMENTUM (leader per momentum fra 17 ETF, comprati sul pullback).

Le regole di ETF MOMENTUM (sector_etf_portfolio) applicate a un universo multi-asset: azioni USA ed estere, oro, argento,
petrolio, obbligazioni, dollaro. Segue il trend dove c'e', che sia azionario o no (nel 2022 era su petrolio e dollaro).

  UNIVERSO: SPY, QQQ, IWM, DIA, RSP, SMH (USA), EFA, EEM, FXI (esteri), GLD, SLV, USO (materie prime),
            TLT, IEF, HYG, LQD (obbligazioni), UUP (dollaro).
  LEADER:   i TOP_N=3 per momentum 12-1 (rendimento da 252 a 21 sedute fa), calcolato a ogni chiusura.
  ENTRATA:  un leader non detenuto si compra all'open della seduta dopo che il suo RSI14 e' sceso sotto PULLBACK_RSI=45,
            se c'e' un posto libero (al massimo 3 posizioni).
  PESO:     per RISCHIO: POSITION_EUR x (TARGET_VOL / volatilita' a 63 sedute dell'ETF), fra meta' e il doppio
            (EUR1000-4000): un ETF calmo (IEF) pesa piu' di uno agitato (SLV), cosi' ognuno porta un rischio simile.
  USCITA:   all'ultima seduta del mese chi non e' piu' fra i 3 leader si vende all'open della seduta dopo; in piu' (dal
            13/11) a OGNI chiusura chi scende oltre il EXIT_RANK=6o posto si vende all'open dopo (banda: si entra nei
            primi 3, si esce oltre il 6o). Backtest 6 anni: +18.2% l'anno invece di +16.9%, rendimento/vol 1.29 invece
            di 1.19, stesso max DD (-16.1%); uscire gia' oltre il 3o o il 4o peggiora (troppe uscite e rientri).
            Caso che l'ha motivata: SLV, comprato a settembre da 3o, sceso al 10o a novembre, teneva il posto fino a
            fine mese mentre USO (1o, in pullback) aspettava. Senza tetto di 3 posizioni andava peggio (-3/-4 punti
            l'anno): si tengono ex leader e il capitale da impegnare raddoppia.
  TREND (25/11/2026, deciso con l'utente): si compra e si TIENE solo un ETF sopra la sua media a 200 sedute; chi
            scende sotto si vende all'open dopo. Il 12-1 salta l'ultimo mese e reagisce in un anno: SMH (comprato a
            545$ il 2/9) restava 2o con 12-1 +67% mentre perdeva il 21% in un mese, 19% sotto la media a 200; SLV
            -22% allo stesso modo. Backtest 12/2021-11/2026 (chiusure, costo 0.1%, cash in SHY, motore semplificato):
            +13.8% -> +17.2% l'anno, max DD -26.4% -> -23.2%, rendimento/vol 0.79 -> 1.04; 2022 -7 -> -2, 2026
            -3 -> +8; dal 1/9/2026 -12.5% -> -1.9% (SPY -5.6%). Con la media a 150 r/v 0.80, a 250 0.92: il guadagno
            di rendimento dipende dalla finestra, il drawdown piu' basso no. Media a 200 = la regola di trend standard.
  CASH:     le vendite parcheggiano il ricavato in un cuscinetto che paga i nuovi ingressi.

Verifica fuori campione (13/11): le regole trovate sugli ETF di settore, applicate a questi 17 ETF mai usati per
costruirle. Backtest 6 anni (11/2021-11/2026, giornaliero, costo 0.1%, cash in SHY), top 3:
  - pesi per rischio (15% di vol per posizione): +17.2% l'anno, vol 14.4%, max DD -16.1%, rendimento/vol 1.20;
  - pesi uguali: +22.7%, vol 22.3%, DD -23.5%, rendimento/vol 1.02;
  - ingresso a inizio mese invece del pullback: +19.4% (pesi uguali); pullback RSI < 40: +15.0%.
  SPY +11.7% (DD -24.5%), 60/40 SPY/IEF +6.6%, i 17 in parti uguali +9.6%. Nel 2022 +1.6% contro SPY -18%.
  CAVEAT: il rendimento e' concentrato nel 2025 (+44%, oro/argento/semiconduttori); 2021-2022 quasi piatti.

Forward test dal 2026-09-01, formato stato identico agli altri, idempotente.

Uso:  python -m src.portfolio.multi_asset_portfolio
"""
import json

import numpy as np
import pandas as pd

from src.paths import data
from src.rank import price_cache
from src.portfolio.perf import real_pct
from src.portfolio.sector_etf_portfolio import _rsi

PID = "multimom"
BENCHMARK = "SPY"
START = "2026-09-01"
POSITION_EUR = 2000.0
CAPITAL0 = 6000.0
UNIVERSE = ["SPY", "QQQ", "IWM", "DIA", "RSP", "SMH", "EFA", "EEM", "FXI", "GLD", "SLV", "USO",
            "TLT", "IEF", "HYG", "LQD", "UUP"]
TOP_N = 3
LOOK, SKIP = 252, 21
PULLBACK_RSI = 45
EXIT_RANK = 6              # a ogni chiusura esce chi scende oltre il 6o posto per 12-1
TARGET_VOL = 0.15          # volatilita' annua portata da ogni posizione
SIZE_MIN, SIZE_MAX = 0.5, 2.0
TREND_SMA = 200            # si compra e si tiene solo sopra la media a 200 sedute (25/11)


def ranking(cache: pd.DataFrame, i: int) -> list:
    """Gli ETF dell'universo in ordine di momentum 12-1 alla seduta i (il primo e' il piu' forte)."""
    m = {}
    for t in UNIVERSE:
        if i < LOOK:
            continue
        a, b = cache[t].iat[i - LOOK], cache[t].iat[i - SKIP]
        if pd.notna(a) and pd.notna(b) and a > 0:
            m[t] = float(b / a - 1)
    return sorted(m, key=lambda t: -m[t])


def leaders(cache: pd.DataFrame, i: int) -> list:
    return ranking(cache, i)[:TOP_N]


def build_state() -> dict:
    cache = price_cache.load()
    missing = [t for t in UNIVERSE if t not in cache.columns]
    if missing:
        raise RuntimeError(f"ETF mancanti nel price cache: {missing} (vedi factor_ranking BENCHMARKS)")
    sedute = list(cache.index)
    date_idx = {d.strftime("%Y-%m-%d"): i for i, d in enumerate(sedute)}
    bser = price_cache.series(cache, BENCHMARK)
    px_all = cache[UNIVERSE].astype(float)
    rsi = px_all.apply(_rsi)
    vol = px_all.pct_change(fill_method=None).rolling(63).std() * np.sqrt(252)
    sma = px_all.rolling(TREND_SMA).mean()

    def in_trend(tk, i):
        p, s = px_all[tk].iat[i], sma[tk].iat[i]
        return pd.notna(p) and pd.notna(s) and p > s
    date = [d.strftime("%Y-%m-%d") for d in sedute if d.strftime("%Y-%m-%d") >= START]
    month_end = {d for d, n in zip(date[:-1], date[1:]) if n[:7] != d[:7]}
    rank = {d: ranking(cache, date_idx[d]) for d in date}

    def px(tk, i):
        v = cache[tk].iat[i]
        return float(v) if pd.notna(v) else None

    def size(tk, i):
        v = vol[tk].iat[i]
        f = float(np.clip(TARGET_VOL / v, SIZE_MIN, SIZE_MAX)) if pd.notna(v) and v > 0 else 1.0
        return round(POSITION_EUR * f, 2)

    def simulate(opens):
        positions, history = {}, []
        realized_cum, cash = 0.0, 0.0
        pend_entry, pend_exit, need = [], set(), set()
        for d in date:
            i = date_idx[d]
            flow = 0.0
            for tk in sorted(pend_exit):
                if tk in positions:
                    need.add((tk, d))
                    p = (opens(tk, i) if opens else None) or px(tk, i)
                    if p:
                        val = positions[tk]["shares"] * p
                        cash += val
                        realized_cum += val - positions[tk]["cost"]
                    del positions[tk]
            for tk, eur in pend_entry:
                if tk not in positions and len(positions) < TOP_N:
                    need.add((tk, d))
                    p = (opens(tk, i) if opens else None) or px(tk, i)
                    if p:
                        positions[tk] = {"shares": eur / p, "buy_price": p, "buy_date": d, "cost": eur}
                        coperto = min(cash, eur)
                        cash -= coperto
                        flow += eur - coperto
            order = rank[d]
            top = order[:TOP_N]
            pos_of = {t: k + 1 for k, t in enumerate(order)}
            pend_exit = {tk for tk in positions if (d in month_end and tk not in top) or pos_of.get(tk, 99) > EXIT_RANK
                         or not in_trend(tk, i)}
            free = TOP_N - (len(positions) - len(pend_exit))
            pend_entry = []
            for tk in top:
                r = rsi[tk].iat[i]
                if free > 0 and tk not in positions and pd.notna(r) and r < PULLBACK_RSI and in_trend(tk, i):
                    pend_entry.append((tk, size(tk, i)))
                    free -= 1
            holds, val = [], cash
            for tk, pos in positions.items():
                p = px(tk, i) or pos["buy_price"]
                val += pos["shares"] * p
                holds.append({"ticker": tk, "shares": round(pos["shares"], 6), "price": round(p, 4),
                              "buy_price": round(pos["buy_price"], 4)})
            bp = bser[bser.index <= sedute[i]]
            bp = float(bp.iloc[-1]) if len(bp) else None
            point = {"date": d, "value": round(val, 2),
                     "invested": round(sum(p["cost"] for p in positions.values()), 2),
                     "realized": round(realized_cum, 2), "cash": round(cash, 2),
                     "holdings": sorted(holds, key=lambda x: -x["shares"] * x["price"]),
                     "bench": round(bp, 4) if bp else None, "bench_ticker": BENCHMARK}
            if flow:
                point["flow"] = round(flow, 2)
            history.append(point)
        return positions, history, cash, need

    _, _, _, need = simulate(None)
    ops = price_cache.ensure_opens(sorted(need)) if need else price_cache.load_opens()
    positions, history, cash, _ = simulate(lambda tk, i: price_cache.open_price(ops, tk, sedute[i].strftime("%Y-%m-%d")))

    last = len(sedute) - 1
    pos_out = {tk: {"shares": p["shares"], "buy_price": p["buy_price"], "buy_date": p["buy_date"],
                    "last_price": px(tk, last) or p["buy_price"]} for tk, p in positions.items()}
    return {"capital0": CAPITAL0, "cash": round(cash, 2), "positions": pos_out, "history": history,
            "_last_val": history[-1]["value"] if history else 0.0, "last_rebalance": None,
            "leaders": {t: {"rsi14": round(float(rsi[t].iat[last]), 1), "vol63": round(float(vol[t].iat[last]) * 100, 1)}
                        for t in leaders(cache, last)}}


def main():
    st = build_state()
    with open(data(f"portfolio_state_{PID}.json"), "w") as f:
        json.dump(st, f, indent=2)
    print(f"[{PID}] ricostruito: {len(st['history'])} sedute, posizioni {sorted(st['positions'])}, "
          f"rendimento {real_pct(st) or 0.0:+.2f}% (REAL); leader oggi {st['leaders']}")


if __name__ == "__main__":
    main()
