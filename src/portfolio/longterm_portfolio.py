"""
longterm_portfolio.py — Portafogli SOLID AND FAIR (categoria LONG TERM) (BUSINESS CHECK + QUALITY, ribilancio mensile).

Due varianti dello stesso segnale (16/12, decise con l'utente):
  SOLID AND FAIR 10  (pid "longterm"):     verdetto "closer look" E quality_p >= QUALITY_MIN, i TOP_N piu' scontati.
  SOLID AND FAIR ALL (pid "longterm_all"): TUTTI i titoli col verdetto "closer look", senza soglia di quality.

Comprano aziende di qualita' a un prezzo non sopra il loro valore e le tengono finche' restano tali. Il segnale viene
dai 10 criteri del business (src.rank.stock_criteria, pagina titolo: BUSINESS CHECK) e, per SOLID AND FAIR 10, dal fattore
QUALITY del ranking; non dallo score.
  CANDIDATI: verdetto "closer look" (qualita' del business excellent/good E prezzo cheap/in line rispetto al valore
           stimato) [+ quality_p >= soglia]. Ordine: i piu' SCONTATI sul valore stimato prima (diff piu' negativo).
  RIBILANCIO: alla partenza (START) e alla prima seduta di ogni mese (i bilanci arrivano in date diverse per ogni
           azienda, il verdetto cambia quando ne arriva uno). Segnale = ultimo verdetto salvato prima di quella
           seduta, acquisto all'open (come gli altri).
  USCITA:  al ribilancio, solo se il titolo NON e' piu' "closer look" (qualita' scesa a fails/n.d. o prezzo diventato
           expensive) o non ha piu' i criteri (uscito dall'indice). Chi resta "closer look" si tiene anche con
           quality_p sotto la soglia o fuori dai primi TOP_N. I posti liberi si riempiono coi candidati.
  PESO:    POSITION_EUR fisso per titolo (SOLID AND FAIR 10: al piu' TOP_N titoli; ALL: quanti sono i closer look).

PERCHE': verifica 2013-2025 coi verdetti ricostruiti a ogni fine mese sui membri storici dell'S&P (142 mesi, rendimenti
mensili, niente costi). 10 piu' scontati con quality >= 70, controllo mensile: 17.1%/anno, peggior anno -11.2%, ~2
titoli nuovi l'anno (a caso fra gli stessi candidati: mediana 14.9%). Tutti i closer look: 14.0%/anno, ~82 titoli,
~49 nuovi l'anno. Indice a pesi uguali 12.5%. Mensile contro annuale: nessun guadagno sistematico (5/15/20 titoli
uguali): il mensile e' per coerenza col verdetto aggiornato ogni giorno. Margini dentro la variabilita' del caso.

Lo storico dei verdetti e' data/history/criteria_verdicts.csv (scritto da stock_criteria ogni giorno dall'11/12;
02/09, 30/09, 30/10 e 30/11 ricalcolati il 16/12 con stock_criteria.backfill: bilanci e prezzi di allora, stesso codice,
identici al giro vero su 11/12 e 14/12). Partenza 01/09 come gli altri portafogli (deciso con l'utente il 16/12): primo
acquisto alla prima seduta dopo il primo verdetto. Lo stato si ricostruisce da li' + ranking_history + prezzi.

Uso:  python -m src.portfolio.longterm_portfolio [pid ...]     (senza argomenti: tutti e due)
"""
import json
import os
import sys

import pandas as pd

from src.paths import data
from src.rank import price_cache
from src.portfolio.perf import real_pct, candidates, cand_hist

PIDS = ("longterm", "longterm_all")
BENCHMARK = "SPY"
START = "2026-09-01"
POSITION_EUR = 1000.0
CAPITAL0 = 10000.0

TOP_N = 10
QUALITY_MIN = 70
KEEP_VERDICT = "closer look"
# pid -> (al piu' quanti titoli, soglia di quality_p all'ingresso); None = nessun limite
CONFIG = {"longterm": (TOP_N, QUALITY_MIN), "longterm_all": (None, None)}

HISTORY = data("ranking_history.csv")
VERDICTS = data("history/criteria_verdicts.csv")


def signals() -> dict:
    """{data: DataFrame(ticker, verdict, diff, quality_p)} per ogni giorno con i verdetti salvati."""
    if not os.path.exists(VERDICTS):
        return {}
    v = pd.read_csv(VERDICTS)
    v["date"] = pd.to_datetime(v["date"]).dt.strftime("%Y-%m-%d")
    qp = pd.DataFrame(columns=["date", "ticker", "quality_p"])
    if os.path.exists(HISTORY):
        rh = pd.read_csv(HISTORY, usecols=["date", "ticker", "quality_p"])
        rh["date"] = pd.to_datetime(rh["date"]).dt.strftime("%Y-%m-%d")
        qp = rh
    out = {}
    for d, sub in v.groupby("date"):
        q = qp[qp["date"] <= d]
        q = q[q["date"] == q["date"].max()] if len(q) else q
        out[d] = sub.merge(q[["ticker", "quality_p"]], on="ticker", how="left")
    return out


def ordered(sig: pd.DataFrame, pid: str = "longterm") -> list:
    """Candidati nell'ordine d'ingresso: closer look [+ quality_p >= soglia], piu' scontati prima."""
    qmin = CONFIG[pid][1]
    c = sig[sig["verdict"] == KEEP_VERDICT]
    if qmin is not None:
        c = c[pd.to_numeric(c["quality_p"], errors="coerce") >= qmin]
    return c.dropna(subset=["diff"]).sort_values(["diff", "ticker"])["ticker"].tolist()


def pick(sig: pd.DataFrame, held: list, pid: str = "longterm") -> list:
    """Portafoglio dopo il ribilancio: chi e' ancora closer look resta, i posti liberi ai candidati."""
    ok = set(sig.loc[sig["verdict"] == KEEP_VERDICT, "ticker"])
    keep = [t for t in held if t in ok]
    new = [t for t in ordered(sig, pid) if t not in keep]
    n = CONFIG[pid][0]
    return keep + (new if n is None else new[:max(0, n - len(keep))])


def rebalance_days(sessions: list, sig_dates: list) -> list:
    """[(indice seduta, data segnale)]: la prima seduta da START e poi la prima seduta di ogni mese; segnale =
    ultimo verdetto PRIMA della seduta (senza verdetto la data si salta)."""
    out, months = [], set()
    for i, s in enumerate(sessions):
        d = s.strftime("%Y-%m-%d")
        if d < START:
            continue
        m = (s.year, s.month)
        if out and m in months:
            continue
        prev = [x for x in sig_dates if x < d]
        if not prev:
            continue
        months.add(m)
        out.append((i, prev[-1]))
    return out


def build_state(pid: str = "longterm") -> dict:
    cache = price_cache.load()
    if not len(cache):
        raise RuntimeError("price cache vuoto: rigenera il cache prima di costruire il portfolio")
    sedute = list(cache.index)
    bser = price_cache.series(cache, BENCHMARK)
    sig = signals()

    def px(tk, i):
        """Chiusura alla seduta i, altrimenti l'ultima nota (titolo uscito dall'indice e dal cache prezzi)."""
        if tk not in cache.columns or i < 0:
            return None
        s = cache[tk].iloc[:i + 1].dropna()
        return float(s.iloc[-1]) if len(s) else None

    def open_on(opens, tk, i):
        o = price_cache.open_price(opens, tk, sedute[i].strftime("%Y-%m-%d"))
        return o if o is not None else px(tk, i)

    rebs = rebalance_days(sedute, sorted(sig))
    plans, held = [], []
    for ei, sd in rebs:
        port = pick(sig[sd], held, pid)
        plans.append((ei, sd, port, [t for t in held if t not in port]))
        held = port
    need = [(tk, sedute[ei].strftime("%Y-%m-%d")) for ei, _, port, sold in plans for tk in port + sold]
    opens = price_cache.ensure_opens(sorted(set(need))) if need else price_cache.load_opens()

    lots, open_lots = [], {}
    for ei, sd, port, sold in plans:
        for tk in sold:
            lot = open_lots.pop(tk)
            lot["exit"] = ei
        for tk in port:
            if tk in open_lots:
                continue
            p = open_on(opens, tk, ei)
            if p:
                lot = {"tk": tk, "entry": ei, "exit": len(sedute), "shares": POSITION_EUR / p, "buy_price": p,
                       "buy_date": sedute[ei].strftime("%Y-%m-%d")}
                lots.append(lot); open_lots[tk] = lot

    date_idx = [i for i, s in enumerate(sedute) if s.strftime("%Y-%m-%d") >= START]
    history, b0, realized_cum = [], None, 0.0
    for i in date_idx:
        flow = 0.0
        for lot in lots:
            if lot["entry"] == i:
                flow += POSITION_EUR
            if lot["exit"] == i:
                p = open_on(opens, lot["tk"], i) or px(lot["tk"], i - 1) or lot["buy_price"]
                flow -= lot["shares"] * p
                realized_cum += lot["shares"] * p - POSITION_EUR
        holds, val = [], 0.0
        live = [lot for lot in lots if lot["entry"] <= i < lot["exit"]]
        for lot in live:
            p = px(lot["tk"], i) or lot["buy_price"]
            val += lot["shares"] * p
            holds.append({"ticker": lot["tk"], "shares": round(lot["shares"], 6), "price": round(p, 4),
                          "buy_price": round(lot["buy_price"], 4)})
        bp = bser[bser.index <= sedute[i]]
        bp = float(bp.iloc[-1]) if len(bp) else None
        point = {"date": sedute[i].strftime("%Y-%m-%d"), "value": round(val, 2),
                 "invested": round(POSITION_EUR * len(live), 2), "realized": round(realized_cum, 2),
                 "holdings": sorted(holds, key=lambda x: -x["shares"] * x["price"]),
                 "bench": round(bp, 4) if bp else None, "bench_ticker": BENCHMARK}
        if flow:
            point["flow"] = round(flow, 2)
        history.append(point)

    last_i = len(sedute) - 1
    pos_out = {lot["tk"]: {"shares": lot["shares"], "buy_price": lot["buy_price"], "buy_date": lot["buy_date"],
                           "last_price": px(lot["tk"], last_i) or lot["buy_price"]}
               for lot in lots if lot["entry"] <= last_i < lot["exit"]}
    last = max(sig) if sig else None
    n = lambda lst: CONFIG[pid][0] or len(lst)
    return {"capital0": POSITION_EUR * len(plans[0][2]) if plans and plans[0][2] else CAPITAL0, "cash": 0.0, "positions": pos_out,
            "candidates": candidates(last, ordered(sig[last], pid), n(ordered(sig[last], pid)), limit=200) if last else None,
            "cand_hist": cand_hist({d: candidates(d, o, n(o), limit=200) for d, s in sig.items() for o in [ordered(s, pid)]}),
            "history": history,
            "_last_val": history[-1]["value"] if history else 0.0,
            "last_rebalance": sedute[plans[-1][0]].strftime("%Y-%m-%d") if plans else None}


def main(pids=None):
    for pid in pids or PIDS:
        _write(pid)


def _write(pid: str):
    st = build_state(pid)
    with open(data(f"portfolio_state_{pid}.json"), "w") as f:
        json.dump(st, f, indent=2)
    perf = real_pct(st) or 0.0
    print(f"[{pid}] stato ricostruito: {len(st['history'])} sedute, {len(st['positions'])} posizioni aperte, "
          f"ultimo ribilancio {st['last_rebalance']}, rendimento {perf:+.2f}% (REAL)")


if __name__ == "__main__":
    main(sys.argv[1:] or None)
