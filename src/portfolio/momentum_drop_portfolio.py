"""
momentum_drop_portfolio.py — Portafoglio MOMENTUM DROP (event-driven, forward test dal 2026-09-01).

Compra i titoli che hanno appena avuto un CALO FORTE DEL MOMENTUM, ma solo quando anche il loro SETTORE e' stato
venduto troppo: il calo del titolo da solo non basta (storico 2013-26: nessun rimbalzo), serve la capitolazione del
settore.

  EVENTO:   un BIG MOVER (src.rank.big_movers, finestra 1 o 5 sedute) con driver MOMENTUM e delta NEGATIVO.
  ATTESA:   dal giorno dell'evento fino a WAIT=10 sedute dopo, si aspetta che l'ETF SPDR del settore del titolo chiuda
            in IPERVENDUTO (stessa regola di ETF REBOUND: RSI14 < 30 oppure prezzo < media 20 - 2.5 dev.st.). Se non
            succede, l'evento decade. Un nuovo evento sullo stesso titolo mentre e' in attesa o in portafoglio e'
            ignorato.
  ESECUZIONE: acquisto all'open della seduta dopo il segnale del settore, EUR2000 per titolo, posizioni illimitate.
  USCITA:   all'open della seduta dopo che l'RSI14 dell'ETF del settore ha chiuso sopra 50 (il settore ha finito
            di rimbalzare, regola di ETF REBOUND) oppure dopo HOLD=21 sedute.
  CASH:     le vendite parcheggiano il ricavato in un cuscinetto che paga i nuovi ingressi (come BIG MOVERS).

Prove (19/12, script nello scratchpad momneg_sector.py): extra su SPY a 20 sedute.
  - storico 2013-26 (momentum giornaliero ricostruito, calo del percentile >= 25 in 1 seduta): tutti i cali -0.3%,
    settore gia' in ipervenduto al momento del calo -0.5%, ATTESA dell'ipervenduto +1.4% (n=297, t 0.8, 7 anni su
    14; prima del 2026 circa +0.6%). Calo in 5 sedute: +0.6%. Il filtro qualita' del BUSINESS CHECK +1.7% ma tutto
    da 2018 e 2024: non usato.
  - live 8/9-18/12 (eventi BIG MOVERS): +7.6% a 20 sedute, 83% sopra SPY, quasi tutto il rimbalzo di
    semiconduttori e tecnologia di novembre.
  - uscita (storico, massimo 21 sedute): solo tempo +1.5%/+0.8% (calo 1g/5g) in 21 sedute; RSI dell'ETF > 50 +1.0%/+1.2%
    in 12 sedute (extra per seduta 9-10 bp contro 4-7); RSI > 45 di poco meglio ma scelta fra 5 soglie. Soglie d'ingresso
    piu' severe (RSI<25, z<-3) peggiorano.
  CAVEAT: segnale debole sullo storico, tenuto per accumulare dati dal vivo (deciso con l'utente).

Stato rigenerato da zero a ogni run (deterministico, idempotente), stesso formato degli altri.

Uso:  python -m src.portfolio.momentum_drop_portfolio
"""
import json

import pandas as pd

from src.paths import data
from src.rank import price_cache, big_movers
from src.portfolio.perf import real_pct
from src.portfolio.sector_etf_portfolio import ETF_SECTOR, SECTOR_ETFS
from src.portfolio.etf_rebound_portfolio import indicators, RSI_IN, Z_IN, RSI_OUT

PID = "momdrop"
BENCHMARK = "SPY"
START = "2026-09-01"
WAIT = 10                 # sedute di attesa dell'ipervenduto del settore dopo l'evento (giorno dell'evento incluso)
HOLD = 21                 # sedute di tenuta massima (uscita prima se l'RSI14 dell'ETF torna sopra RSI_OUT=50)
POSITION_EUR = 2000.0
CAPITAL0 = 10000.0
SECTOR_ETF = {sec: etf for etf, sec in ETF_SECTOR.items()}


def _events() -> pd.DataFrame:
    """Eventi qualificanti: driver momentum con delta negativo, in ordine di data."""
    bm = big_movers.load()
    if not len(bm):
        return pd.DataFrame(columns=["date", "ticker", "window", "delta"])
    q = bm[(bm["driver"] == "momentum") & (bm["delta"] < 0)]
    return q.sort_values(["date", "window"])[["date", "ticker", "window", "delta"]]


def _sector_of() -> dict:
    con = pd.read_csv(data("sp500_constituents.csv"))
    return {str(s).replace(".", "-"): sec for s, sec in zip(con["Symbol"], con["GICS Sector"])}


def build_state() -> dict:
    cache = price_cache.load()
    missing = [t for t in SECTOR_ETFS if t not in cache.columns]
    if missing:
        raise RuntimeError(f"ETF di settore mancanti nel price cache: {missing} (vedi factor_ranking BENCHMARKS)")
    sedute = list(cache.index)
    date_idx = {d.strftime("%Y-%m-%d"): i for i, d in enumerate(sedute)}
    rsi, z = indicators(cache, SECTOR_ETFS)
    sector = _sector_of()

    def oversold(etf, i):
        r, zz = rsi[etf].iat[i], z[etf].iat[i]
        return (pd.notna(r) and r < RSI_IN) or (pd.notna(zz) and zz < Z_IN)

    def px_on(tk, i):
        if tk not in cache.columns or i < 0 or i >= len(sedute):
            return None
        v = cache.iat[i, cache.columns.get_loc(tk)]
        return float(v) if pd.notna(v) else None

    # 1) DECISIONI (solo chiusure, nessun look-ahead): eventi -> attesa -> segnale del settore -> ingresso a sig+1
    by_day = {}
    for e in _events().itertuples():
        if e.date in date_idx and e.date >= START:
            by_day.setdefault(date_idx[e.date], []).append(e)
    start_i = date_idx.get(START, 0)
    waiting, busy_until, trades = {}, {}, []   # waiting: {tk: (event_i, etf, evento)}; busy_until: {tk: exit_i}
    for i in range(start_i, len(sedute)):
        for e in by_day.get(i, []):
            tk = e.ticker
            etf = SECTOR_ETF.get(sector.get(tk))
            if etf is None or tk not in cache.columns or tk in waiting or busy_until.get(tk, -1) > i:
                continue
            waiting[tk] = (i, etf, e)
        for tk, (ei, etf, e) in list(waiting.items()):
            if oversold(etf, i):
                del waiting[tk]
                if i + 1 < len(sedute):          # il segnale dell'ultima seduta aspetta la seduta nuova
                    b = i + 1
                    x = b + HOLD                 # uscita: open dopo la chiusura con RSI14 dell'ETF > RSI_OUT, o a tempo
                    for j in range(b, min(b + HOLD, len(sedute))):
                        r = rsi[etf].iat[j]
                        if pd.notna(r) and r > RSI_OUT:
                            x = j + 1
                            break
                    trades.append({"ticker": tk, "entry_idx": b, "exit_idx": x, "via": etf,
                                   "event": e.date, "window": e.window, "signal": sedute[i].strftime("%Y-%m-%d")})
                    busy_until[tk] = x
            elif i - ei >= WAIT:
                del waiting[tk]

    # 2) PREZZI d'esecuzione: open della seduta d'ingresso e d'uscita (fallback alla chiusura)
    need = [(t["ticker"], sedute[k].strftime("%Y-%m-%d")) for t in trades for k in (t["entry_idx"], t["exit_idx"])
            if k < len(sedute)]
    opens = price_cache.ensure_opens(need) if need else price_cache.load_opens()

    def open_on(tk, i):
        o = price_cache.open_price(opens, tk, sedute[i].strftime("%Y-%m-%d"))
        return o if o is not None else px_on(tk, i)

    positions = {}
    for t in trades:
        p = open_on(t["ticker"], t["entry_idx"])
        if p:
            positions[(t["ticker"], t["entry_idx"])] = dict(t, shares=POSITION_EUR / p, buy_price=p,
                                                            buy_date=sedute[t["entry_idx"]].strftime("%Y-%m-%d"))

    # 3) STORIA giornaliera: valore = posizioni aperte + cuscinetto
    bser = price_cache.series(cache, BENCHMARK)
    history, realized_cum, cash = [], 0.0, 0.0
    for i in range(start_i, len(sedute)):
        d = sedute[i].strftime("%Y-%m-%d")
        for pos in positions.values():
            if pos["exit_idx"] == i:
                p = open_on(pos["ticker"], i) or px_on(pos["ticker"], i - 1) or pos["buy_price"]
                cash += pos["shares"] * p
                realized_cum += pos["shares"] * p - POSITION_EUR
        flow = 0.0
        for pos in positions.values():
            if pos["entry_idx"] == i:
                coperto = min(cash, POSITION_EUR)
                cash -= coperto
                flow += POSITION_EUR - coperto
        aperte = [pos for pos in positions.values() if pos["entry_idx"] <= i < pos["exit_idx"]]
        holds, val = [], cash
        for pos in aperte:
            p = px_on(pos["ticker"], i) or pos["buy_price"]
            val += pos["shares"] * p
            holds.append({"ticker": pos["ticker"], "shares": round(pos["shares"], 6), "price": round(p, 4),
                          "buy_price": round(pos["buy_price"], 4)})
        bp = bser[bser.index <= sedute[i]]
        bp = float(bp.iloc[-1]) if len(bp) else None
        point = {"date": d, "value": round(val, 2), "invested": round(POSITION_EUR * len(aperte), 2),
                 "realized": round(realized_cum, 2), "cash": round(cash, 2),
                 "holdings": sorted(holds, key=lambda x: -x["shares"] * x["price"]),
                 "bench": round(bp, 4) if bp else None, "bench_ticker": BENCHMARK}
        if flow:
            point["flow"] = round(flow, 2)
        history.append(point)

    last = len(sedute) - 1
    pos_out = {pos["ticker"]: {"shares": pos["shares"], "buy_price": pos["buy_price"], "buy_date": pos["buy_date"],
                               "via": pos["via"], "event": pos["event"],
                               "last_price": px_on(pos["ticker"], last) or pos["buy_price"]}
               for pos in positions.values() if pos["entry_idx"] <= last < pos["exit_idx"]}
    return {"capital0": CAPITAL0, "cash": round(cash, 2), "positions": pos_out, "history": history,
            "_last_val": history[-1]["value"] if history else 0.0, "last_rebalance": None,
            "waiting": {tk: {"event": e.date, "etf": etf, "until": sedute[min(ei + WAIT, last)].strftime("%Y-%m-%d")}
                        for tk, (ei, etf, e) in sorted(waiting.items())}}


def main():
    st = build_state()
    with open(data(f"portfolio_state_{PID}.json"), "w") as f:
        json.dump(st, f, indent=2)
    print(f"[{PID}] ricostruito: {len(st['history'])} sedute, posizioni {sorted(st['positions'])}, "
          f"in attesa del settore {sorted(st['waiting'])}, rendimento {real_pct(st) or 0.0:+.2f}% (REAL)")


if __name__ == "__main__":
    main()
