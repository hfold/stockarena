"""
regime_portfolio.py — Portafoglio SECTOR MOMENTUM VALUE (ribilancio mensile) + motore comune ai
portafogli settoriali.

Compra i titoli piu' ECONOMICI (value) dentro i 3 settori col MOMENTUM 12-1 piu' alto. L'idea: il
momentum dei settori persiste su 6-12 mesi (letteratura: Moskowitz-Grinblatt 1999), e dentro un
settore in forza il titolo value ha ancora spazio di recupero, mentre il titolo top di score e' spesso
comprato ai massimi.

  SETTORI: i TOP_SECTORS=3 settori GICS per momentum 12-1, cioe' rendimento dell'indice equal-weight
           da 252 a 21 sedute fa (salta l'ultimo mese, che tende a invertire). Sostituisce il vecchio
           filtro regime >= 67: sul backtest 2022-2026 il regime non prevedeva quali settori battono gli
           altri (49% delle volte), il 12-1 si' (top-3: +1.9% vs media a 3 mesi; rotazione +23%/anno vs
           +13% di tutti i settori, probabilmente gonfiato dal bias di sopravvivenza).
  SELEZIONE: ribilancio MENSILE. In OGNI settore top-3 si scelgono PER_SECTOR=2 titoli per VALUE_P
           (piu' economico): 6 titoli, sempre distribuiti sui 3 settori (il vecchio top-5 globale poteva
           concentrarsi in un settore solo). Al ribilancio si vende chi non e' piu' selezionato, si
           comprano i nuovi, si tiene chi resta. Forward test: +8.3% (vs +8.1% della versione regime).
  ESECUZIONE: segnale all'ultima seduta del mese precedente, acquisto all'open del 1o del mese nuovo
           (open X+1), IDENTICO agli altri.
  PESO:    equal-weight fisso POSITION_EUR per titolo.

Forward test dal 2026-09-01, formato stato identico agli altri, idempotente.

Uso:  python -m src.portfolio.regime_portfolio
"""
import json
import os

import numpy as np
import pandas as pd

from src.paths import data
from src.rank import price_cache
from src.portfolio.perf import real_pct, candidates, cand_hist

PID = "regime"
BENCHMARK = "SPY"
START = "2026-09-01"
POSITION_EUR = 2000.0
CAPITAL0 = 10000.0

TOP_SECTORS = 3           # settori tenuti: i 3 col momentum 12-1 piu' alto (top-2/4 rendono simile)
PER_SECTOR = 2            # titoli value per settore -> 6 titoli

# costanti del momentum-regime (IDENTICHE a export_recap, per coerenza coi gauge della pagina REGIME).
# Il regime non guida piu' la selezione di questo portafoglio ma _regime_value resta usato altrove.
MOM_HL_WK = 8.6
MOM_WINDOW_WK = 156
MOM_LOOKBACK_WK = 78

HISTORY = data("ranking_history.csv")
CONSTITUENTS = data("sp500_constituents.csv")


def _sector_map() -> dict:
    """ticker (trattino) -> settore GICS."""
    if not os.path.exists(CONSTITUENTS):
        return {}
    df = pd.read_csv(CONSTITUENTS)
    return {s.replace(".", "-"): sec for s, sec in zip(df["Symbol"], df["GICS Sector"])}


def _regime_value(idx: pd.Series) -> float | None:
    """Momentum-regime 0-100 dell'ultima settimana di una serie di prezzo (vedi export_recap)."""
    if idx is None or not len(idx):
        return None
    s = idx.copy()
    s.index = pd.to_datetime([d.strftime("%Y-%m-%d") for d in s.index])
    wk = s.resample("W").last().dropna()
    wret = wk.pct_change().dropna()
    mom = {}
    for i in range(len(wk)):
        window = wret.iloc[max(0, i - MOM_LOOKBACK_WK): i]
        if len(window) < 8:
            continue
        lr = np.log1p(window.values[::-1])
        w = 0.5 ** (np.arange(len(lr)) / MOM_HL_WK)
        mom[wk.index[i]] = float(np.sum(w * lr))
    mom = pd.Series(mom)
    if len(mom) < 10:
        return None
    cur = float(mom.iloc[-1])
    w = mom.iloc[max(0, len(mom) - MOM_WINDOW_WK):]
    return round(float((w < cur).mean() * 100)) if len(w) >= 12 else None


def top_mom_sectors(sec_index: dict, i: int, n: int = TOP_SECTORS) -> list:
    """I top-n settori per momentum 12-1 alla seduta di indice i (prezzi fino a i: no look-ahead)."""
    m = {}
    for s, ix in sec_index.items():
        if i >= 252 and pd.notna(ix.iat[i - 21]) and pd.notna(ix.iat[i - 252]) and ix.iat[i - 252] > 0:
            m[s] = ix.iat[i - 21] / ix.iat[i - 252] - 1
    return sorted(m, key=lambda s: -m[s])[:n]


def build_sector_state(pick, start: str = START, allow=None) -> dict:
    """Motore dei portafogli SECTOR MOMENTUM: a ogni ribilancio mensile, nei TOP_SECTORS settori per
    momentum 12-1, pick(sub_settore, i, px) restituisce i ticker scelti in quel settore. Al ribilancio si
    vende chi non e' piu' selezionato, si comprano i nuovi (POSITION_EUR), si tiene chi resta. Formato
    stato identico agli altri portafogli.
    allow(signal_date, ticker) -> bool (25/12, SECTOR MOMENTUM VALUE / DIP CLAUDE): i ribilanci e i titoli scelti restano
    quelli del motore; un titolo NUOVO che non passa resta fuori (il suo posto resta vuoto fino al ribilancio dopo, dove
    se e' ancora scelto si rivaluta). Chi e' gia' tenuto e resta scelto non si rivaluta. Lo stato registra i giri in
    `rounds` (segnale, ingresso, candidati nuovi, comprati)."""
    cache = price_cache.load()
    if not len(cache):
        raise RuntimeError("price cache vuoto: rigenera il cache prima di costruire il portfolio")
    sedute = list(cache.index)
    date_idx = {d.strftime("%Y-%m-%d"): i for i, d in enumerate(sedute)}
    bser = price_cache.series(cache, BENCHMARK)
    sector = _sector_map()
    sec_index = {}
    for sec in sorted(set(sector.values())):
        tks = [t for t in cache.columns if sector.get(t) == sec]
        if len(tks) >= 3:
            sec_index[sec] = (1 + cache[tks].pct_change().mean(axis=1).fillna(0)).cumprod()

    def px(tk, i):
        if tk not in cache.columns or i < 0 or i >= len(sedute):
            return None
        v = cache.iat[i, cache.columns.get_loc(tk)]
        return float(v) if pd.notna(v) else None

    def open_on(opens, tk, i):
        if i < 0 or i >= len(sedute):
            return None
        o = price_cache.open_price(opens, tk, sedute[i].strftime("%Y-%m-%d"))
        return o if o is not None else px(tk, i)

    if not os.path.exists(HISTORY):
        return {"capital0": CAPITAL0, "cash": 0.0, "positions": {}, "history": [],
                "_last_val": 0.0, "last_rebalance": None}
    rh = pd.read_csv(HISTORY)
    rh["date"] = pd.to_datetime(rh["date"]).dt.strftime("%Y-%m-%d")
    rank_dates = sorted(d for d in rh["date"].unique() if d in date_idx)

    # RIBILANCIO MENSILE (IDENTICO a rebuild_rebal): segnale ultima seduta del mese prec., esecuzione
    # all'open del 1o giorno del mese nuovo (open X+1).
    date = [d.strftime("%Y-%m-%d") for d in cache.index if d.strftime("%Y-%m-%d") >= start]
    reb_days, seen_month = [], set()
    for d in date:
        if d[:7] in seen_month:
            continue
        sig_dates = [rd for rd in rank_dates if rd < d]
        if sig_dates:
            sig_date, ei = sig_dates[-1], date_idx[d]
        else:
            sig_date = next((rd for rd in rank_dates if rd >= d), None)
            if sig_date is None:
                continue
            ei = date_idx[sig_date] + 1
        seen_month.add(d[:7])
        if ei >= len(sedute):
            continue
        i = date_idx[sig_date]
        sub = rh[rh["date"] == sig_date]
        target = []
        for sec in top_mom_sectors(sec_index, i):
            target += pick(sub[sub["ticker"].map(sector.get) == sec], i, px)
        reb_days.append((ei, target, sig_date))

    open_need = [(tk, sedute[ei].strftime("%Y-%m-%d")) for ei, tg, _ in reb_days for tk in tg]
    opens = price_cache.ensure_opens(sorted(set(open_need))) if open_need else price_cache.load_opens()

    lots, held, rounds = [], {}, []
    end = len(sedute) - 1
    for ei, target, sig_date in reb_days:
        keep = set(target)
        for tk in list(held):
            if tk not in keep:
                held[tk]["exit"] = ei
                del held[tk]
        cands = [tk for tk in target if tk not in held]
        ok = [tk for tk in cands if allow is None or allow(sig_date, tk)]
        rounds.append({"signal": sig_date, "entry": sedute[ei].strftime("%Y-%m-%d"), "candidates": cands, "bought": ok})
        for tk in ok:
            p = open_on(opens, tk, ei)
            if p:
                lot = {"tk": tk, "entry": ei, "exit": end + 1, "shares": POSITION_EUR / p,
                       "buy_price": p, "buy_date": sedute[ei].strftime("%Y-%m-%d")}
                lots.append(lot)
                held[tk] = lot

    
    history = []
    realized_cum = 0.0
    for d in date:
        i = date_idx[d]
        flow = 0.0
        for lot in lots:
            if lot["entry"] == i:
                flow += POSITION_EUR
            if lot["exit"] == i:
                p = open_on(opens, lot["tk"], i) or px(lot["tk"], i - 1) or lot["buy_price"]
                exit_val = lot["shares"] * p
                flow -= exit_val
                realized_cum += exit_val - POSITION_EUR
        holds, val = [], 0.0
        for lot in lots:
            if lot["entry"] <= i < lot["exit"]:
                p = px(lot["tk"], i) or lot["buy_price"]
                val += lot["shares"] * p
                holds.append({"ticker": lot["tk"], "shares": round(lot["shares"], 6),
                              "price": round(p, 4), "buy_price": round(lot["buy_price"], 4)})
        bp = bser[bser.index <= sedute[i]]
        bp = float(bp.iloc[-1]) if len(bp) else None
        invested = POSITION_EUR * sum(1 for lot in lots if lot["entry"] <= i < lot["exit"])
        point = {"date": d, "value": round(val, 2), "invested": round(invested, 2), "realized": round(realized_cum, 2),
                 "holdings": sorted(holds, key=lambda x: -x["shares"] * x["price"]),
                 "bench": round(bp, 4) if bp else None, "bench_ticker": BENCHMARK}
        if flow:
            point["flow"] = round(flow, 2)
        history.append(point)

    last_i = len(sedute) - 1
    pos_out = {lot["tk"]: {"shares": lot["shares"], "buy_price": lot["buy_price"],
                           "buy_date": lot["buy_date"], "last_price": px(lot["tk"], last_i) or lot["buy_price"]}
               for lot in lots if lot["entry"] <= last_i < lot["exit"]}
    # CANDIDATI: nei 3 settori top per momentum, tutti i titoli nell'ordine del pick; 'in' = scelti. Per OGNI data del
    # ranking (storico per la pagina STOCKS), l'ultima e' quella di oggi
    def cands_on(ld):
        li = date_idx[ld]; sub = rh[rh["date"] == ld]
        tks, grp, chosen = [], {}, set()
        for sec in top_mom_sectors(sec_index, li):
            ss = sub[sub["ticker"].map(sector.get) == sec]
            chosen |= set(pick(ss, li, px))
            for tk in pick(ss, li, px, n=40):
                tks.append(tk); grp[tk] = sec
        c = candidates(ld, tks, 0, groups=grp)
        for it in c["items"]:
            it["zone"] = "in" if it["t"] in chosen else ""
        return c
    hist_c = {ld: cands_on(ld) for ld in rank_dates}
    cands = hist_c[rank_dates[-1]] if rank_dates else None
    return {"capital0": CAPITAL0, "cash": 0.0, "positions": pos_out,
            "candidates": cands, "cand_hist": cand_hist(hist_c),
            "history": history, "rounds": rounds,
            "_last_val": history[-1]["value"] if history else 0.0,
            "last_rebalance": None}


def pick_value(sub: pd.DataFrame, i: int, px, n: int = PER_SECTOR) -> list:
    """I PER_SECTOR titoli piu' economici (value_p piu' alto) del settore (n: quanti, per i candidati)."""
    return sub.dropna(subset=["value_p"]).nlargest(n, "value_p")["ticker"].tolist()


def build_state(allow=None, start: str = START) -> dict:
    return build_sector_state(pick_value, start, allow)


def main():
    st = build_state()
    with open(data(f"portfolio_state_{PID}.json"), "w") as f:
        json.dump(st, f, indent=2)
    perf = real_pct(st) or 0.0
    print(f"[{PID}] stato ricostruito: {len(st['history'])} sedute, "
          f"{len(st['positions'])} posizioni aperte, rendimento {perf:+.2f}% (REAL)")


if __name__ == "__main__":
    main()
