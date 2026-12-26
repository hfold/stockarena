"""
sector_etf_portfolio.py — Portafoglio ETF MOMENTUM (leader per momentum, comprati sul pullback).

Stesso segnale di SECTOR MOMENTUM (regime_portfolio), ma comprato con gli ETF di settore SPDR invece che coi
singoli titoli: al massimo 3 posizioni, facili da replicare (su eToro), niente rischio del singolo titolo.

  UNIVERSO: gli 11 ETF SPDR di settore (XLB, XLC, XLE, XLF, XLI, XLK, XLP, XLRE, XLU, XLV, XLY).
  LEADER:   i TOP_N=3 ETF per momentum 12-1 = rendimento da 252 a 21 sedute fa (salta l'ultimo mese, che tende a
            invertire), calcolato a ogni chiusura (prezzi fino a quella chiusura, no look-ahead).
  ENTRATA (dal 12/11, PULLBACK): un leader non detenuto si compra all'open della seduta dopo che il suo RSI14 e'
            sceso sotto PULLBACK_RSI=45, se c'e' un posto libero (al massimo TOP_N posizioni). Prima si comprava a
            inizio mese qualunque fosse il suo andamento.
  USCITA:   all'ultima seduta del mese, chi non e' piu' fra i 3 leader si vende all'open della seduta dopo.
  CASH:     le vendite parcheggiano il ricavato in un cuscinetto che paga i nuovi ingressi (come SMART LIVE).
  PESO:     equal-weight fisso POSITION_EUR per ETF.

Backtest 6 anni (11/2021-11/2026, simulazione giornaliera, costo 0.1% sul turnover, cash in SHY, max 3 ETF):
  - ingresso a inizio mese (vecchia regola): +13.6% l'anno, vol 16.6%, max DD -15.4%;
  - ingresso sul pullback RSI14 < 45: +18.3% l'anno, vol 15.9%, max DD -15.0%, meglio in TUTTI e 6 gli anni
    (2021 +4.5 vs +1.1, 2022 +11.8 vs +8.9, 2023 +15.7 vs +13.0, 2024 +24.0 vs +18.3, 2025 +14.1 vs +11.5,
    2026 +20.3 vs +14.8), investito il 90% del tempo; RSI < 40: +16.9%, RSI < 35: +15.3% (tutte meglio dell'attuale).
  Event study: un leader con RSI14 < 40 fa +1.8% a 21 sedute e +3.3% a 63 oltre un leader in un giorno qualunque;
  lo stesso ipervenduto su un settore NON leader non rende (-0.3%). SPY nello stesso periodo +11.7%, DD -24.5%.
  Prima ancora (ribilancio a fine mese sulle chiusure, senza costi): +17.3% vs SPY +12.4%; top 2/4 simili, 6-1 peggio.
  Filtri di trend (media 50/100/200, SPY sotto 200) PEGGIORANO tutti: vendono prima del rimbalzo.

Forward test dal 2026-09-01, formato stato identico agli altri, idempotente.

Uso:  python -m src.portfolio.sector_etf_portfolio
"""
import json

import pandas as pd

from src.paths import data
from src.rank import price_cache
from src.portfolio.perf import real_pct

PID = "sectoretf"
BENCHMARK = "SPY"
START = "2026-09-01"
POSITION_EUR = 2000.0
CAPITAL0 = 6000.0

# ETF -> settore GICS (come context_collector.SECTOR_ETF): serve all'export per settore e composizione
ETF_SECTOR = {"XLB": "Materials", "XLC": "Communication Services", "XLE": "Energy", "XLF": "Financials",
              "XLI": "Industrials", "XLK": "Information Technology", "XLP": "Consumer Staples", "XLRE": "Real Estate",
              "XLU": "Utilities", "XLV": "Health Care", "XLY": "Consumer Discretionary"}
SECTOR_ETFS = sorted(ETF_SECTOR)
# ETF non settoriali (13/11): universo di MULTI-ASSET MOMENTUM ed estensione di ETF REBOUND. Etichetta = "settore"
# mostrato nel sito (colonna SECTOR e composizione)
OTHER_ETF_LABEL = {"SPY": "US Large Cap", "QQQ": "US Nasdaq 100", "IWM": "US Small Cap", "DIA": "US Dow Jones",
                   "RSP": "US Equal Weight", "SMH": "Semiconductors", "EFA": "International Developed",
                   "EEM": "Emerging Markets", "FXI": "China", "GLD": "Gold", "SLV": "Silver", "USO": "Oil",
                   "TLT": "US Treasury 20Y+", "IEF": "US Treasury 7-10Y", "HYG": "High Yield Bonds",
                   "LQD": "Corporate Bonds", "UUP": "US Dollar"}
ALL_ETFS = SECTOR_ETFS + sorted(OTHER_ETF_LABEL)
# CLASSE di ogni ETF non settoriale (16/12, pagina STOCKS: selettore del tipo di strumento). Chi aggiunge un ETF a
# OTHER_ETF_LABEL deve dargli una classe qui (un test lo controlla); gli 11 di settore sono "sector".
ETF_CLASS = {"SPY": "index", "QQQ": "index", "IWM": "index", "DIA": "index", "RSP": "index", "SMH": "sector",
             "EFA": "international", "EEM": "international", "FXI": "international", "GLD": "commodity",
             "SLV": "commodity", "USO": "commodity", "TLT": "bond", "IEF": "bond", "HYG": "bond", "LQD": "bond",
             "UUP": "currency"}
TOP_N = 3
LOOK, SKIP = 252, 21      # momentum 12-1
PULLBACK_RSI = 45         # entra su un leader quando il suo RSI14 scende sotto 45


def _rsi(p: pd.Series, n: int = 14) -> pd.Series:
    d = p.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    return 100 - 100 / (1 + up / dn)


def momentum_12_1(cache: pd.DataFrame, i: int) -> dict:
    """{etf: rendimento da LOOK a SKIP sedute prima della seduta i} (solo prezzi fino a i)."""
    out = {}
    for t in SECTOR_ETFS:
        if t not in cache.columns or i < LOOK:
            continue
        a, b = cache[t].iat[i - LOOK], cache[t].iat[i - SKIP]
        if pd.notna(a) and pd.notna(b) and a > 0:
            out[t] = float(b / a - 1)
    return out


def leaders(cache: pd.DataFrame, i: int) -> list:
    m = momentum_12_1(cache, i)
    return sorted(m, key=lambda t: -m[t])[:TOP_N]


def build_state() -> dict:
    cache = price_cache.load()
    missing = [t for t in SECTOR_ETFS if t not in cache.columns]
    if missing:
        raise RuntimeError(f"ETF di settore mancanti nel price cache: {missing} (vedi factor_ranking BENCHMARKS)")
    sedute = list(cache.index)
    date_idx = {d.strftime("%Y-%m-%d"): i for i, d in enumerate(sedute)}
    bser = price_cache.series(cache, BENCHMARK)
    rsi = cache[SECTOR_ETFS].astype(float).apply(_rsi)
    date = [d.strftime("%Y-%m-%d") for d in sedute if d.strftime("%Y-%m-%d") >= START]
    month_end = {d for d, n in zip(date[:-1], date[1:]) if n[:7] != d[:7]}

    def px(tk, i):
        v = cache[tk].iat[i]
        return float(v) if pd.notna(v) else None

    # decisioni a ogni chiusura (servono prima, per sapere quali open scaricare)
    lead = {d: leaders(cache, date_idx[d]) for d in date}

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
                        realized_cum += val - POSITION_EUR
                    del positions[tk]
            for tk in pend_entry:
                if tk not in positions and len(positions) < TOP_N:
                    need.add((tk, d))
                    p = (opens(tk, i) if opens else None) or px(tk, i)
                    if p:
                        positions[tk] = {"shares": POSITION_EUR / p, "buy_price": p, "buy_date": d}
                        coperto = min(cash, POSITION_EUR)
                        cash -= coperto
                        flow += POSITION_EUR - coperto
            # a chiusura: a fine mese esce chi non e' piu' leader; entra il leader in pullback se c'e' posto
            top = lead[d]
            pend_exit = {tk for tk in positions if tk not in top} if d in month_end else set()
            free = TOP_N - (len(positions) - len(pend_exit))
            pend_entry = []
            for tk in top:
                r = rsi[tk].iat[i]
                if free > 0 and tk not in positions and pd.notna(r) and r < PULLBACK_RSI:
                    pend_entry.append(tk)
                    free -= 1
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
        return positions, history, cash, need

    _, _, _, need = simulate(None)
    ops = price_cache.ensure_opens(sorted(need)) if need else price_cache.load_opens()
    positions, history, cash, _ = simulate(lambda tk, i: price_cache.open_price(ops, tk, sedute[i].strftime("%Y-%m-%d")))

    last = len(sedute) - 1
    pos_out = {tk: {"shares": p["shares"], "buy_price": p["buy_price"], "buy_date": p["buy_date"],
                    "last_price": px(tk, last) or p["buy_price"]} for tk, p in positions.items()}
    m_now = momentum_12_1(cache, last)
    return {"capital0": CAPITAL0, "cash": round(cash, 2), "positions": pos_out, "history": history,
            "_last_val": history[-1]["value"] if history else 0.0, "last_rebalance": None,
            "leaders": {t: {"mom_12_1": round(m_now[t] * 100, 1), "rsi14": round(float(rsi[t].iat[last]), 1)}
                        for t in leaders(cache, last)}}


def main():
    st = build_state()
    with open(data(f"portfolio_state_{PID}.json"), "w") as f:
        json.dump(st, f, indent=2)
    print(f"[{PID}] ricostruito: {len(st['history'])} sedute, posizioni {sorted(st['positions'])}, "
          f"rendimento {real_pct(st) or 0.0:+.2f}% (REAL); leader oggi {st['leaders']}")


if __name__ == "__main__":
    main()
