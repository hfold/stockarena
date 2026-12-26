"""
minvar_portfolio.py — Portafoglio MINIMUM VARIANCE (diversificatore low-beta).

Non cerca il rendimento: cerca la STABILITA'. Compra i titoli PIU' STABILI dell'S&P500 (lowrisk_p
piu' alto: bassa volatilita' e drawdown contenuti), equal-weight. E' un'ASSICURAZIONE per il
paniere, non un motore: da solo rende poco (~piatto), ma ha beta ~0 (quasi scorrelato dal
mercato) e decorrela anche dal contrarian (corr ~0.3). Nel blend abbassa beta e drawdown
complessivi, e nei DRAWDOWN di mercato tiene mentre il resto scende.

  SELEZIONE: RIBILANCIO MENSILE con banda d'isteresi (identico a core/aggr/smart). Ogni inizio
           mese ENTRA chi e' nei TOP_ENTRY=5 titoli piu' stabili (lowrisk_p piu' alto, >=85); ESCE
           chi scende SOTTO i TOP_EXIT=15. Un titolo tra il 5o e il 15o posto per stabilita' RESTA
           (meno turnover). Concentrare l'ENTRATA sui 5 piu' stabili decorrela di piu': allargare
           (top-20, tutti i ~100 con risk>=85) ALZA il beta e rende meno.
  ESECUZIONE: segnale sulla CHIUSURA dell'ultima seduta del mese PRECEDENTE, acquisto all'APERTURA
           del PRIMO giorno di borsa del mese nuovo (open X+1), IDENTICO a core/aggr/smart.
  PESO:    equal-weight fisso POSITION_EUR per titolo.

Forward test dal 2026-09-01, formato stato identico agli altri, idempotente.

Uso:  python -m src.portfolio.minvar_portfolio
"""
import json
import os

import pandas as pd

from src.paths import data
from src.rank import price_cache
from src.portfolio.perf import real_pct, candidates, cand_hist

PID = "minvar"
BENCHMARK = "SPY"
START = "2026-09-01"
POSITION_EUR = 2000.0
CAPITAL0 = 10000.0

LOWRISK_MIN = 85          # solo i molto stabili (top ~15% per bassa volatilita')
# FILTRI DI SANITA': un FLOOR minimo su ogni fattore fondamentale/di prezzo. minvar selezionava solo
# per stabilita', potendo prendere titoli stabilissimi ma FONDAMENTALMENTE SCADENTI (es. ED quality=2,
# KO value=13, AFL growth=6). Scartando chi e' sotto 20 su un qualsiasi fattore si evitano i "bond
# proxy morti": il rendimento passa da ~0 a +3.3%, il drawdown da -4.0% a -3.2% e la correlazione
# interna da 0.38 a 0.34, a beta e vol quasi invariati. Soglia bassa e uniforme (poco arbitraria,
# non ottimizzata su un singolo KPI -> meno rischio di overfitting su una finestra corta).
# UPSIDE TOLTO (04/11, deciso con l'utente): e' il fattore piu' ballerino (si muove a ogni revisione dei
# target price, ancora di piu' sui titoli con pochi analisti). BRK-B (lowrisk 100) usciva a ottobre per un
# upside a 19 contro la soglia 20, dopo aver oscillato 17-22 per tutto settembre. Senza: +6.07% contro +5.10%
# da settembre (campione minuscolo). Le soglie che scartano i "bond proxy morti" (ED quality, KO value,
# AFL growth) restano.
SANITY_MIN = {"value": 20, "quality": 20, "growth": 20, "momentum": 20}
# BANDA DI ISTERESI (come core/aggr/smart): ENTRA chi e' nei TOP_ENTRY piu' stabili; ESCE solo
# chi scende sotto i TOP_EXIT. Un titolo che oscilla tra il 5o e il 15o posto per stabilita' NON
# viene venduto/ricomprato ogni mese (meno turnover, meno commissioni). Concentrare l'ENTRATA sui
# 5 piu' stabili decorrela di piu' (allargare alza il beta e rende meno).
TOP_ENTRY = 5
TOP_EXIT = 15
# CAP SETTORIALE: max 1 titolo per settore GICS nella testa della lista (quindi tra i TOP_ENTRY).
# I titoli a bassissima volatilita' si concentrano in 3 settori "bond proxy" (Utilities/Financials/
# Real Estate = 66% del pool lowrisk>=85), tutti tassi-sensibili -> correlazione INTERNA alta (0.44).
# Prendendo 1 titolo per settore (es. JNJ/KO/SNA al posto di 2-3 utility ridondanti) la corr interna
# scende a 0.27, il drawdown da -5% a -4% e la vol da 10 a 9%, a rendimento invariato (minvar non
# cerca rendimento). Robusto: il settore e' una proprieta' stabile (no finestre/look-ahead).
def _load_sectors() -> dict:
    # NB i constituents usano il punto per le dual-class (BRK.B), ranking_history/cache il trattino
    # (BRK-B): normalizzo la chiave a trattino per allineare le due fonti, altrimenti quei titoli
    # risultano senza settore e sfuggono al cap.
    p = data("sp500_constituents.csv")
    if not os.path.exists(p):
        return {}
    df = pd.read_csv(p)
    return {sym.replace(".", "-"): sec for sym, sec in zip(df["Symbol"], df["GICS Sector"])}

SECTOR = _load_sectors()

HISTORY = data("ranking_history.csv")


def build_state() -> dict:
    cache = price_cache.load()
    if not len(cache):
        raise RuntimeError("price cache vuoto: rigenera il cache prima di costruire il portfolio")
    date_idx = {d.strftime("%Y-%m-%d"): i for i, d in enumerate(cache.index)}
    sedute = list(cache.index)
    bser = price_cache.series(cache, BENCHMARK)

    def px(tk, i):
        """CHIUSURA di tk alla seduta i (valorizzazione)."""
        if tk not in cache.columns or i < 0 or i >= len(sedute):
            return None
        v = cache.iat[i, cache.columns.get_loc(tk)]
        return float(v) if pd.notna(v) else None

    def open_on(opens, tk, i):
        """APERTURA di tk alla seduta i (esecuzione all'open della seduta DOPO il segnale)."""
        if i < 0 or i >= len(sedute):
            return None
        o = price_cache.open_price(opens, tk, sedute[i].strftime("%Y-%m-%d"))
        return o if o is not None else px(tk, i)

    # RANKING per data: titoli lowrisk>=85 ordinati per stabilita' (piu' stabile primo). Tengo la
    # lista ordinata completa: la banda la sliccia (TOP_ENTRY per entrare, TOP_EXIT per restare).
    if not os.path.exists(HISTORY):
        qbd = {}
    else:
        rh = pd.read_csv(HISTORY)
        rh["date"] = pd.to_datetime(rh["date"]).dt.strftime("%Y-%m-%d")
        qbd = {}
        for d, sub in rh.groupby("date"):
            if d not in date_idx:
                continue
            def _sano(r):
                # stabile (lowrisk>=85) E non scadente su alcun fattore (floor di sanita'). Un NaN
                # vale 0 -> non qualifica (coerente con _passa degli altri portafogli).
                if r["lowrisk_p"] < LOWRISK_MIN:
                    return False
                for k, t in SANITY_MIN.items():
                    v = r.get(f"{k}_p")
                    if pd.isna(v) or v < t:
                        return False
                return True
            cand = [(r["ticker"], r["lowrisk_p"]) for _, r in sub.iterrows() if _sano(r)]
            cand.sort(key=lambda x: -x[1])          # lowrisk_p decrescente: piu' stabile primo
            # CAP SETTORIALE: in TESTA alla lista metto il piu' stabile di ogni settore (max 1), cosi'
            # il TOP_ENTRY prende settori DIVERSI; accodo i rimanenti (servono alla banda TOP_EXIT).
            testa, resto, visti = [], [], set()
            for tk, lr in cand:
                s = SECTOR.get(tk)
                if s is not None and s in visti:
                    resto.append(tk)
                else:
                    visti.add(s); testa.append(tk)
            qbd[d] = testa + resto                  # 1/settore prima, poi il resto per l'isteresi

    # RIBILANCIO MENSILE con BANDA (IDENTICO a core/aggr/smart in rebuild_rebal): si DECIDE sulla
    # chiusura dell'ULTIMA seduta del mese PRECEDENTE (segnale noto a mercato chiuso) e si ESEGUE
    # all'APERTURA del PRIMO giorno di borsa del mese nuovo (open X+1). Es. ribilancio di ottobre:
    # ranking del 30/09 -> acquisto all'open del 01/10. ENTRA chi e' nei TOP_ENTRY piu' stabili;
    # ESCE chi scende sotto i TOP_EXIT; un titolo tra il 5o e il 15o posto RESTA (non esce/rientra).
    date = [d.strftime("%Y-%m-%d") for d in cache.index if d.strftime("%Y-%m-%d") >= START]
    rank_dates = sorted(qbd)        # date con ranking disponibile (= chiavi di qbd)
    reb_days = []                   # (exec_idx, [ranking ordinato])
    seen_month = set()
    for d in date:
        if d[:7] in seen_month:
            continue
        # SEGNALE = ultimo ranking STRETTAMENTE PRIMA del primo-giorno-del-mese (= ultima seduta del
        # mese precedente). All'avvio non ce n'e' uno prima: uso il primo ranking disponibile (il
        # forward parte col ranking del 02/09, eseguito il 03/09).
        sig_dates = [rd for rd in rank_dates if rd < d]
        if sig_dates:
            sig_date = sig_dates[-1]
        else:
            sig_date = next((rd for rd in rank_dates if rd >= d), None)
            if sig_date is None:
                continue
        seen_month.add(d[:7])
        ei = date_idx[d] if sig_dates else date_idx[sig_date] + 1  # esegue il 1o del mese (o X+1 all'avvio)
        if ei < len(sedute):
            reb_days.append((ei, list(qbd.get(sig_date, []))))
    # scarico gli OPEN per i candidati ENTRATA (top-entry) di ogni ribilancio
    open_need = [(tk, sedute[ei].strftime("%Y-%m-%d")) for ei, rk in reb_days for tk in rk[:TOP_ENTRY]]
    opens = price_cache.ensure_opens(sorted(set(open_need))) if open_need else price_cache.load_opens()

    # lotti: lista {tk, entry, exit, shares, buy_price}. held: ticker attualmente aperto -> lotto.
    lots, held = [], {}
    end = len(sedute) - 1
    for ei, rk in reb_days:
        entry_set = set(rk[:TOP_ENTRY])     # i piu' stabili: entrano
        exit_ok = set(rk[:TOP_EXIT])        # sopra la soglia d'uscita: restano
        # USCITE: chi e' dentro ma e' sceso SOTTO il top-exit -> vende all'open di questa seduta
        for tk in list(held):
            if tk not in exit_ok:
                held[tk]["exit"] = ei
                del held[tk]
        # ENTRATE: chi e' nel top-entry e non e' dentro -> compra all'open di questa seduta
        for tk in rk[:TOP_ENTRY]:
            if tk in held:
                continue
            p = open_on(opens, tk, ei)
            if p:
                lot = {"tk": tk, "entry": ei, "exit": end + 1, "shares": POSITION_EUR / p,
                       "buy_price": p, "buy_date": sedute[ei].strftime("%Y-%m-%d")}
                lots.append(lot); held[tk] = lot
    # OPEN dei giorni d'uscita gia' nei reb_days (le vendite avvengono a un ei successivo, gia' in opens)

    # history giorno per giorno (valore, versato, composizione)
    b0 = None
    history = []
    realized_cum = 0.0
    for d in date:
        i = date_idx[d]
        flow = 0.0
        for lot in lots:
            if lot["entry"] == i:
                flow += POSITION_EUR
            if lot["exit"] == i:                  # vende all'APERTURA di questa seduta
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
            "candidates": candidates(last_rk, qbd[last_rk], TOP_ENTRY, TOP_EXIT) if last_rk else None,
            "cand_hist": cand_hist({d: candidates(d, qbd[d], TOP_ENTRY, TOP_EXIT) for d in qbd}),
            "history": history,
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
