"""
quality_portfolio.py — Portafoglio QUALITY (ribilancio mensile, hold fisso).

Compra le aziende di QUALITA' PIU' ALTA dell'S&P 500 (quality_p: margini, redditivita', solidita'
di bilancio) e le tiene 2 mesi. Nasce da WEAK SECTOR QUALITY (top-5 quality nei settori NON bullish):
verificato che il filtro di settore non cambiava nulla (stessi 6 titoli, +6.2% filtrato vs +6.8% su
tutto l'S&P), perche' i nomi di qualita' piu' alta (V, MA, MSCI, VRSK, YUM, MO) erano gia' tutti fuori
dai settori bullish. Tolto il filtro, resta un portafoglio quality puro. Beta ~0, vol ~18%.
CAVEAT: campione minuscolo (2 ribilanci).

  SELEZIONE: ENTRATA MENSILE, USCITA al ribilancio di 2 mesi dopo. A inizio mese ENTRA chi e' nei TOP_ENTRY=5 per
           QUALITY_P e NON e' gia' in portafoglio; ogni titolo si TIENE HOLD=2 mesi. Chi e' gia' dentro e
           al ribilancio e' ancora nei top-5 viene RINNOVATO (altri 2 mesi da quel giorno); esce solo chi
           alla scadenza non e' piu' tra i top-5. Un titolo uscito puo' RIENTRARE se riqualifica.
  CAP:     max MAX_PER_SECTOR=5 titoli detenuti per settore.
  ESECUZIONE: segnale all'ultima seduta del mese precedente, acquisto all'open del 1o del mese nuovo
           (open X+1), IDENTICO agli altri.
  PESO:    equal-weight fisso POSITION_EUR per titolo.

Forward test dal 2026-09-01, formato stato identico agli altri, idempotente.

Uso:  python -m src.portfolio.quality_portfolio
"""
import json
import os

import pandas as pd

from src.paths import data
from src.rank import price_cache
from src.portfolio.regime_portfolio import _sector_map
from src.portfolio.perf import real_pct, candidates, cand_hist

PID = "quality"
BENCHMARK = "SPY"
START = "2026-09-01"
POSITION_EUR = 2000.0
CAPITAL0 = 10000.0

TOP_ENTRY = 5             # top-5 per quality_p
# SOGLIA DI RISCHIO (12/11, deciso con l'utente: "per evitare titoli sporchi"): solo titoli con lowrisk_p >= 50, la meta'
# meno volatile dell'S&P. Sul forward test cambiava un solo ingresso (VRSK, lowrisk 25, il 3/9 -> V): REAL +11.0% -> +11.2%.
LOWRISK_MIN = 50
MAX_PER_SECTOR = 5        # max titoli DETENUTI per settore (guardia anti-concentrazione)
HOLD_REB = 2              # USCITA dopo 2 RIBILANCI (= 2 mesi): si vende all'open del ribilancio di 2 mesi dopo,
                          # lo stesso giorno in cui si compra. Prima era fisso a 42 sedute dall'acquisto e, con la
                          # partenza del 3/9, le uscite cadevano il 3/11, un giorno DOPO il ribilancio del 2/11:
                          # cash fermo per un mese (04/11, deciso con l'utente).

HISTORY = data("ranking_history.csv")


def build_state(allow=None, start: str = START) -> dict:
    """allow(signal_date, ticker) -> bool (25/12, QUALITY CLAUDE): i ribilanci e i top-5 restano quelli del motore; un
    titolo NUOVO che non passa resta fuori (il suo posto resta vuoto fino al ribilancio dopo). I rinnovi di chi e' gia'
    in portafoglio non si rivalutano. start: prima seduta simulata (il primo ribilancio e' il primo inizio mese da li').
    Lo stato registra i giri in `rounds` (segnale, ingresso, candidati nuovi, comprati)."""
    cache = price_cache.load()
    if not len(cache):
        raise RuntimeError("price cache vuoto: rigenera il cache prima di costruire il portfolio")
    sedute = list(cache.index)
    date_idx = {d.strftime("%Y-%m-%d"): i for i, d in enumerate(sedute)}
    bser = price_cache.series(cache, BENCHMARK)
    sector = _sector_map()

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

    # RANKING per data: tutti i titoli ordinati per QUALITY_P desc (piu' solido primo).
    if not os.path.exists(HISTORY):
        qbd = {}
    else:
        rh = pd.read_csv(HISTORY)
        rh["date"] = pd.to_datetime(rh["date"]).dt.strftime("%Y-%m-%d")
        qbd = {}
        for d, sub in rh.groupby("date"):
            if d not in date_idx:
                continue
            cand = [(r["ticker"], r["quality_p"]) for _, r in sub.iterrows() if pd.notna(r["quality_p"])
                    and pd.notna(r["lowrisk_p"]) and r["lowrisk_p"] >= LOWRISK_MIN]
            cand.sort(key=lambda x: -x[1])                 # quality_p decrescente: piu' solido primo
            qbd[d] = [tk for tk, _ in cand]

    # RIBILANCIO MENSILE (IDENTICO a rebuild_rebal / regime): segnale ultima seduta del mese prec.,
    # esecuzione all'open del 1o giorno del mese nuovo (open X+1).
    date = [d.strftime("%Y-%m-%d") for d in cache.index if d.strftime("%Y-%m-%d") >= start]
    rank_dates = sorted(qbd)
    reb_days, seen_month = [], set()
    for d in date:
        if d[:7] in seen_month:
            continue
        sig_dates = [rd for rd in rank_dates if rd < d]
        if sig_dates:
            sig_date = sig_dates[-1]
            ei = date_idx[d]
        else:
            sig_date = next((rd for rd in rank_dates if rd >= d), None)
            if sig_date is None:
                continue
            ei = date_idx[sig_date] + 1
        seen_month.add(d[:7])
        if ei < len(sedute):
            reb_days.append((ei, list(qbd.get(sig_date, [])), sig_date))

    open_need = [(tk, sedute[ei].strftime("%Y-%m-%d")) for ei, rk, _ in reb_days for tk in rk[:TOP_ENTRY]]
    opens = price_cache.ensure_opens(sorted(set(open_need))) if open_need else price_cache.load_opens()

    # ENTRATA mensile sui top-5 quality NON gia' in portafoglio; USCITA al ribilancio di HOLD_REB mesi dopo
    # (end+1 = ancora aperto: quel ribilancio non c'e' ancora). Cap MAX_PER_SECTOR sulle posizioni aperte.
    lots = []
    end = len(sedute) - 1
    reb_eis = [ei for ei, _, _ in reb_days]
    rounds = []
    exit_at = lambda k: reb_eis[k + HOLD_REB] if k + HOLD_REB < len(reb_eis) else end + 1
    for k, (ei, rk, sig_date) in enumerate(reb_days):
        cands, ok = [], []
        # in portafoglio a questo ribilancio: chi e' in hold + chi scade OGGI (rinnovabile, vedi sotto)
        vivi = [lot for lot in lots if lot["entry"] < ei <= lot["exit"]]
        top = rk[:TOP_ENTRY]
        per_sec = {}
        for lot in vivi:
            if lot["exit"] > ei or lot["tk"] in top:          # chi scade oggi e non e' top-5 esce: non conta
                per_sec[sector.get(lot["tk"])] = per_sec.get(sector.get(lot["tk"]), 0) + 1
        for tk in top:
            mine = [lot for lot in vivi if lot["tk"] == tk]
            if mine:
                # RINNOVO (04/11, deciso con l'utente): chi e' ancora nei top-5 al ribilancio riparte con altri
                # HOLD_REB mesi da oggi, anche se scadeva proprio oggi (niente vendita e riacquisto finti).
                for lot in mine:
                    lot["exit"] = max(lot["exit"], exit_at(k))
                continue
            s = sector.get(tk)
            if per_sec.get(s, 0) >= MAX_PER_SECTOR:        # settore gia' al limite: non entra
                continue
            cands.append(tk)
            if allow is not None and not allow(sig_date, tk):
                continue
            ok.append(tk)
            p = open_on(opens, tk, ei)
            if p:
                lot = {"tk": tk, "entry": ei, "exit": exit_at(k),
                       "shares": POSITION_EUR / p, "buy_price": p,
                       "buy_date": sedute[ei].strftime("%Y-%m-%d")}
                lots.append(lot)
                per_sec[s] = per_sec.get(s, 0) + 1
        rounds.append({"signal": sig_date, "entry": sedute[ei].strftime("%Y-%m-%d"), "candidates": cands, "bought": ok})

    # OPEN dei giorni d'uscita (vendita all'apertura): senza, chi esce senza essere tra i top-5 del giorno non ha
    # l'open scaricato e veniva venduto alla CHIUSURA (VRSK il 2/11: 201.50 invece di 194.74)
    exit_need = [(lot["tk"], sedute[lot["exit"]].strftime("%Y-%m-%d")) for lot in lots if lot["exit"] <= end]
    if exit_need:
        opens = price_cache.ensure_opens(sorted(set(exit_need)))

    b0 = None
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
        if b0 is None and bp is not None:
            b0 = bp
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

    last_rk = max(qbd) if qbd else None
    return {"capital0": CAPITAL0, "cash": 0.0, "positions": pos_out,
            "candidates": candidates(last_rk, qbd[last_rk], TOP_ENTRY) if last_rk else None,
            "cand_hist": cand_hist({d: candidates(d, qbd[d], TOP_ENTRY) for d in qbd}),
            "history": history, "rounds": rounds,
            "_last_val": history[-1]["value"] if history else 0.0,
            "last_rebalance": None}


def main():
    st = build_state()
    with open(data(f"portfolio_state_{PID}.json"), "w") as f:
        json.dump(st, f, indent=2)
    perf = real_pct(st) or 0.0
    print(f"[{PID}] stato ricostruito: {len(st['history'])} sedute, "
          f"{len(st['positions'])} posizioni aperte, rendimento {perf:+.2f}% (REAL)")


if __name__ == "__main__":
    main()
