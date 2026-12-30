"""
post_earning_portfolio.py — Portafoglio EVENT-DRIVEN: COMPARSA di smart money dopo l'earning.

L'evento e' la COMPARSA di un segnale smart money subito DOPO una trimestrale: il bonus passa da
0 (nessun segnale) a >=SMART_APPEAR entro POST_EARN_SESSIONS dall'earning. E' un informato (insider/
buyback/politico) che INIZIA a comprare in reazione a un risultato buono non ancora prezzato.
L'event study (2026-10-22) ha mostrato che questi titoli tendono a salire.

  INGRESSO: SUBITO al balzo, senza conferma. Il bonus COMPARE (ieri 0/NaN, oggi >=SMART_APPEAR)
            entro POST_EARN_SESSIONS sedute DOPO l'ultima trimestrale -> si entra all'open della
            seduta dopo (X+1, no look-ahead). Il "da 0" distingue un segnale NUOVO dal rafforzamento
            di uno gia' attivo o da un segnale pre-earning (es. ADP, bonus da un trade di giugno).
  TENERE:   finche' il segnale resta attivo (smart_bonus >= SMART_HOLD).
  USCITA:   quando il segnale SVANISCE: bonus < SMART_HOLD per >=2 SEDUTE (tolleranza 1 giorno su un
            buco dati), poi vende all'open della seduta dopo.
  PESO:     equal-weight fisso POSITION_EUR, posizioni ILLIMITATE. Cuscinetto come gli event-driven.

Forward test dal 2026-09-01, formato stato identico agli altri. Rigenerato da zero a ogni run
(idempotente). CAVEAT: campione piccolo (~2 mesi di bonus storicizzato, 1 quarter) -> INDICATIVO.

Uso:  python -m src.portfolio.post_earning_portfolio
"""
import json
import os

import pandas as pd

from src.paths import data
from src.rank import price_cache
from src.portfolio.perf import real_pct, candidates, cand_hist

PID = "postearning"
BENCHMARK = "SPY"
START = "2026-09-01"
POSITION_EUR = 2000.0
CAPITAL0 = 10000.0

SMART_APPEAR = 5          # il bonus COMPARE da 0 a >=5 (segnale appena nato) -> trigger d'ingresso
SMART_HOLD = 5            # resta "attivo" finche' bonus >= 5 (permanenza/uscita)
POST_EARN_SESSIONS = 3    # il balzo deve cadere entro N SEDUTE di borsa dall'earning: coerente col
                          # flag "JUST REPORTED" del sito (EARN_RECENT_SESSIONS=3). Una REAZIONE
                          # immediata al risultato. 3 sedute filtra via i politici (ritardo di
                          # deposito ~25gg) e tiene insider/buyback tempestivi.
SERIE_START = "2026-09-04"  # il bonus storicizzato parte qui: una "comparsa" al 03-04/09 e' inizio
                            # serie, non un vero balzo -> i trigger si contano solo DOPO questa data.

HISTORY = data("ranking_history.csv")
CAND_DAYS = 30           # CLASSIFICA DI OGGI (29/12): i candidati sono i titoli con i risultati attesi nei prossimi
                         # CAND_DAYS giorni, in ordine di data (raggruppati per data). L'ingresso resta il balzo post-earning.


def _earn_dates() -> dict:
    """{ticker: Timestamp dell'ultima trimestrale passata}."""
    try:
        from src.collect import earnings
        return {tk: pd.Timestamp(max(ds)) for tk, ds in earnings.past_dates().items() if ds}
    except Exception:
        return {}


def _signals():
    """Due dizionari date->set(ticker):
      qbd     = il segnale e' PRESENTE quel giorno (smart_bonus >= SMART_HOLD). Per TENERE/USCIRE.
      trigger = il segnale COMPARE quel giorno: bonus da 0/NaN (<SMART_APPEAR ieri, trattato come
                assenza) a >=SMART_APPEAR, entro POST_EARN_SESSIONS DOPO l'ultima trimestrale, dopo
                SERIE_START. Per ENTRARE (solo comparse nuove post-earning).
    NB "da 0": ieri il bonus era 0/NaN (nessun segnale), non 5-6 (segnale gia' attivo). Cosi' entra
    solo su un segnale APPENA NATO, non sul rafforzamento di uno esistente ne' su un segnale
    pre-earning gia' presente nella finestra."""
    if not os.path.exists(HISTORY):
        return {}, {}
    earn = _earn_dates()
    sed = [d.strftime("%Y-%m-%d") for d in price_cache.load().index]   # calendario di borsa
    rh = pd.read_csv(HISTORY)
    rh["date"] = pd.to_datetime(rh["date"]).dt.strftime("%Y-%m-%d")
    piv = rh.pivot_table(index="ticker", columns="date", values="smart_bonus", aggfunc="first")
    dates = sorted(piv.columns)

    def sedute_dopo(earn_date, sig_date):
        """Numero di SEDUTE di borsa tra l'earning e il balzo (coerente col flag REP, in sedute)."""
        es = pd.Timestamp(earn_date).strftime("%Y-%m-%d")
        i0 = next((k for k, d in enumerate(sed) if d >= es), None)
        i1 = next((k for k, d in enumerate(sed) if d >= sig_date), None)
        return (i1 - i0) if (i0 is not None and i1 is not None) else 10 ** 9

    qbd, trigger = {}, {}
    for k, d in enumerate(dates):
        present, trig = set(), set()
        prev_d = dates[k - 1] if k > 0 else None
        for tk in piv.index:
            v = piv.at[tk, d]
            if pd.notna(v) and v >= SMART_HOLD:
                present.add(tk)
            # COMPARSA: oggi >= SMART_APPEAR, ieri ASSENTE (0 o NaN -> < SMART_APPEAR), dopo serie start
            if pd.notna(v) and v >= SMART_APPEAR and d > SERIE_START:
                pv = piv.at[tk, prev_d] if prev_d else None
                era_assente = pd.isna(pv) or pv < SMART_APPEAR
                le = earn.get(tk)
                if era_assente and le is not None and 0 <= sedute_dopo(le, d) <= POST_EARN_SESSIONS:
                    trig.add(tk)
        qbd[d], trigger[d] = present, trig
    return qbd, trigger


def _earn_candidates(days):
    """Candidati per data del ranking: {data: candidates(...)} con i titoli che pubblicano nei CAND_DAYS giorni dopo
    quella data, in ordine di data dei risultati (gruppo = la data). Oggi: le PROSSIME date del calendario
    (next_dates); nel passato: le date dei risultati poi uscite (past_dates) + le prossime."""
    try:
        from src.collect import earnings
        nxt, past = earnings.next_dates(), earnings.past_dates()
    except Exception:
        return {}
    allds = {tk: set(ds) for tk, ds in past.items()}
    for tk, d in nxt.items():
        allds.setdefault(tk, set()).add(d)
    out = {}
    for k, d in enumerate(days):
        hi = (pd.Timestamp(d) + pd.Timedelta(days=CAND_DAYS)).strftime("%Y-%m-%d")
        if k == len(days) - 1:          # l'ultima data = oggi: solo il calendario delle prossime
            sel = [(nd, tk) for tk, nd in nxt.items() if d < nd <= hi]
        else:
            sel = [(min(x for x in ds if d < x <= hi), tk) for tk, ds in allds.items() if any(d < x <= hi for x in ds)]
        sel.sort()
        out[d] = dict(candidates(d, [tk for _, tk in sel], 0, groups={tk: nd for nd, tk in sel}, limit=500), event=True)
    return out


NEWS_WINDOW_DAYS = 7      # notizie guardate: dalla settimana prima del segnale al mattino dell'ingresso


def _news_negatives() -> dict:
    """{ticker: [giorni con almeno un aspetto NEGATIVO]} dal news score a aspetti (src.brief.news_score).
    FILTRO SULLE NOTIZIE (dal 29/10, deciso con l'utente dopo FFIV: insider/buyback dopo un report che il
    mercato ha venduto): il titolo non entra se in quei giorni c'e' un aspetto negativo, es. il titolo e'
    sceso dopo il report o i ricavi hanno mancato le stime. Senza score (nessuna notizia, o prima del
    26/10 quando lo score non esisteva) si assume che non ci siano stati eventi negativi: entra."""
    p = data("release_scores.csv")              # dal 30/10: aspetti dai comunicati 8-K, non dalle notizie
    if not os.path.exists(p):
        return {}
    s = pd.read_csv(p)
    if "method" not in s.columns:
        return {}
    out = {}
    for r in s[s["method"].isin(["aspects-v1", "release-v1"])].itertuples():
        if isinstance(r.aspects, str) and min(json.loads(r.aspects).values() or [0]) < 0:
            out.setdefault(r.ticker, []).append(r.day)
    return out


def build_state(allow=None, start: str = START) -> dict:
    """allow(signal_date, ticker) -> bool (25/12, SMART POST EARNING CLAUDE): i segnali restano quelli del motore; chi
    non passa non entra (le uscite non cambiano). start: prima seduta simulata. Lo stato registra i giri in `rounds`
    (un giro = una seduta con almeno un balzo nuovo: segnale, ingresso, candidati, comprati)."""
    cache = price_cache.load()
    if not len(cache):
        raise RuntimeError("price cache vuoto: rigenera il cache prima di costruire il portfolio")
    date_idx = {d.strftime("%Y-%m-%d"): i for i, d in enumerate(cache.index)}
    bser = price_cache.series(cache, BENCHMARK)

    def px(tk, d):
        s = cache[tk].dropna() if tk in cache.columns else None
        if s is None:
            return None
        s = s[s.index <= pd.Timestamp(d)]
        return float(s.iloc[-1]) if len(s) else None

    def open_at(opens, tk, d):
        o = price_cache.open_price(opens, tk, d)
        return o if o is not None else px(tk, d)

    qbd, trigger = _signals()
    date = [d.strftime("%Y-%m-%d") for d in cache.index if d.strftime("%Y-%m-%d") >= start]
    rounds = []

    # INGRESSO = SUBITO al balzo (trigger), senza conferma: il giorno in cui il segnale COMPARE
    # (balzo post-earning) si entra all'open della seduta dopo. Niente attesa di 2 sedute.
    entra_ok = {d: trigger.get(d, set()) for d in date}
    # filtro sulle notizie: lo score del giorno d'ingresso (calcolato la mattina, prima dell'apertura) e
    # quelli della settimana prima del segnale
    neg = _news_negatives()
    for k, d in enumerate(date[:-1]):
        lo = (pd.Timestamp(d) - pd.Timedelta(days=NEWS_WINDOW_DAYS)).strftime("%Y-%m-%d")
        nxt = date[k + 1]
        entra_ok[d] = {tk for tk in entra_ok[d] if not any(lo <= g <= nxt for g in neg.get(tk, []))}

    open_need = []
    for k, d in enumerate(date[:-1]):
        nxt = date[k + 1]
        for tk in entra_ok[d] | qbd.get(d, set()):
            open_need.append((tk, nxt))
    opens = price_cache.ensure_opens(sorted(set(open_need))) if open_need else price_cache.load_opens()

    positions = {}
    b0 = None
    history = []
    realized_cum = 0.0
    cash = 0.0
    pend_entry, pend_exit = set(), set()
    for k, d in enumerate(date):
        if d not in date_idx or d < start:
            continue
        oggi = qbd.get(d, set())
        ieri = qbd.get(date[k - 1], set()) if k > 0 else set()
        flow = 0.0
        # ESECUZIONE all'open di oggi delle decisioni di ieri (open X+1). Uscite prima (cuscinetto).
        for tk in sorted(pend_exit):
            if tk in positions:
                p = open_at(opens, tk, d)
                if p:
                    exit_val = positions[tk]["shares"] * p
                    cash += exit_val
                    realized_cum += exit_val - POSITION_EUR
                del positions[tk]
        for tk in sorted(pend_entry):
            if tk not in positions:
                p = open_at(opens, tk, d)
                if p:
                    positions[tk] = {"shares": POSITION_EUR / p, "buy_price": p, "buy_date": d}
                    coperto = min(cash, POSITION_EUR)
                    cash -= coperto
                    flow += POSITION_EUR - coperto
        # DECIDO oggi cosa eseguire domani: ENTRA SUBITO chi ha fatto il balzo (trigger); ESCE chi
        # non ha piu' il segnale (bonus<SMART_HOLD) per >=2 sedute (tolleranza 1 giorno su un buco).
        pend_entry = {tk for tk in entra_ok[d] if tk not in positions}
        if pend_entry and k + 1 < len(date):
            ok = {tk for tk in pend_entry if allow is None or allow(d, tk)}
            rounds.append({"signal": d, "entry": date[k + 1], "candidates": sorted(pend_entry), "bought": sorted(ok)})
            pend_entry = ok
        pend_exit = {tk for tk in positions if tk not in oggi and tk not in ieri}

        holds, val = [], cash
        for tk, pos in positions.items():
            p = px(tk, d) or pos["buy_price"]
            val += pos["shares"] * p
            holds.append({"ticker": tk, "shares": round(pos["shares"], 6),
                          "price": round(p, 4), "buy_price": round(pos["buy_price"], 4)})

        bp = bser[bser.index <= pd.Timestamp(d)]
        bp = float(bp.iloc[-1]) if len(bp) else None
        if b0 is None and bp is not None:
            b0 = bp
        point = {"date": d, "value": round(val, 2), "invested": round(POSITION_EUR * len(positions), 2),
                 "realized": round(realized_cum, 2),
                 "cash": round(cash, 2),
                 "holdings": sorted(holds, key=lambda x: -x["shares"] * x["price"]),
                 "bench": round(bp, 4) if bp else None, "bench_ticker": BENCHMARK}
        if flow:
            point["flow"] = round(flow, 2)
        history.append(point)

    pos_out = {tk: {"shares": pos["shares"], "buy_price": pos["buy_price"],
                    "buy_date": pos["buy_date"],
                    "last_price": px(tk, date[-1]) or pos["buy_price"]}
               for tk, pos in positions.items()}

    cand = _earn_candidates(date) if allow is None else {}
    last_d = date[-1] if date else None
    return {"capital0": CAPITAL0, "cash": round(cash, 2), "positions": pos_out,
            "history": history, "rounds": rounds,
            "candidates": cand.get(last_d) if cand else None,
            "cand_hist": cand_hist(cand) if cand else None,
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
