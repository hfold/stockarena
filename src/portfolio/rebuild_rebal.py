"""
rebuild_rebal.py — Ricostruisce da ZERO lo stato dei portafogli a RIBILANCIO (core/aggressive/
smartmoney) col modello concordato, idempotente (come fanno gli event-driven).

MODELLO (deciso con l'utente):
  - AVVIO e ogni RIBILANCIO MENSILE: compra EUR2000 SOLO sui titoli NUOVI dei TOP_ENTRY=5 per score
    tra i qualificati (filtri KPI da FILTER_SPEC). NIENTE accumulo sui gia' posseduti: un titolo
    presente in piu' portafogli (es. NVDA) non deve essere sovrappesato. Chi e' gia' dentro resta.
  - USCITA: chi scende SOTTO i TOP_EXIT=15 (banda d'isteresi) O non passa piu' i filtri -> venduto.
  - CUSCINETTO: il capitale incassato dalle vendite va in `cash`; ogni acquisto NUOVO attinge
    prima al cash, versa fresco solo lo scoperto. Se si vende piu' di quanto si compra, il cash
    resta parcheggiato (abbassa il rischio: meno capitale esposto, scelta voluta).
  - ESECUZIONE all'APERTURA della seduta DOPO il ribilancio (open X+1).

Il ranking per data viene da ranking_history (percentili storicizzati). I filtri sono le soglie
di FILTER_SPEC (gia' in forma dati). Formato stato identico agli altri -> export/frontend uguali.

Uso:  python -m src.portfolio.rebuild_rebal           # ricostruisce core, aggressive, smartmoney
"""
import json
import os

import pandas as pd

from src.paths import data
from src.rank import price_cache
from src.export.export_portfolio import FILTER_SPEC
from src.portfolio.perf import real_pct, candidates, cand_hist

START = "2026-09-01"
POSITION_EUR = 2000.0
CAPITAL0 = 10000.0
TOP_ENTRY = 5
TOP_EXIT = 15
HISTORY = data("ranking_history.csv")
BENCH = {"core": "SPY", "aggressive": "SPY", "smartmoney": "SPY", "smartdef": "SPY"}
# LIMITE PER SETTORE (08/11, STRONG MOMENTUM): nella lista ordinata si salta il 4o titolo di uno stesso settore in
# poi. Le posizioni vengono solo da questa lista (entrata nei primi 5, tenuta nei primi 15), quindi mai piu' di 3
# titoli di un settore in portafoglio.
SECTOR_CAP = {"aggressive": 3}


def _cap_sectors(rank: dict, cap: int) -> dict:
    cons = pd.read_csv(data("sp500_constituents.csv"))
    sec = dict(zip(cons["Symbol"].str.replace(".", "-", regex=False), cons["GICS Sector"]))
    out = {}
    for d, lst in rank.items():
        n, keep = {}, []
        for tk in lst:
            s = sec.get(tk)
            n[s] = n.get(s, 0) + 1
            if n[s] <= cap:
                keep.append(tk)
        out[d] = keep
    return out


def _passa(row, spec) -> bool:
    """Applica FILTER_SPEC (soglie 'all' in AND + gruppi 'any' in OR) a una riga ranking_history.
    I nomi in FILTER_SPEC sono senza _p (value, momentum...); in ranking_history sono value_p...
    tranne 'smartmoney' che e' 'smart_bonus'."""
    def val(name):
        # un valore MANCANTE (NaN) vale 0 -> NON qualifica. ATTENZIONE: senza questo, `NaN < thr`
        # e' False in Python e il filtro LASCIAVA PASSARE (es. UBER con smart_bonus NaN il 02/09
        # entrava in smartmoney pur non avendo il segnale -> poi usciva in perdita).
        v = row.get("smart_bonus" if name == "smartmoney" else f"{name}_p", 0)
        return 0 if pd.isna(v) else v
    for name, thr in spec.get("all", {}).items():
        if val(name) < thr:
            return False
    for grp in spec.get("any", []):
        if not any(val(n) >= t for n, t in grp.items()):
            return False
    return True


def _smart_immaturo(sub) -> bool:
    """True se la distribuzione dello smart_bonus in questa seduta e' IMMATURA (scala non ancora
    assestata) e quindi NON affidabile per selezionare i titoli. Due casi:
      1. smart_bonus TUTTO-NaN: non ancora storicizzato (es. 02/09) -> buco dati.
      2. ci sono titoli a >=7 ma NESSUNO a +5: nel regime stabile la fascia +5 e' sempre popolata
         (24-28 titoli/giorno); la sua assenza in presenza di +7/+8 segnala che il bonus e' gonfiato
         di ~1-2 punti (es. 03/09: 0 a +5, 36 a +7, 13 a +8; il giorno dopo 35 dei 49 >=7 scendono
         sotto 7). Selezionare su una seduta cosi' fa entrare titoli che il giorno dopo sono fuori
         filtro (UBER/PGR/AVGO 7->6). La salto: l'avvio usa la prima seduta col bonus assestato."""
    sb = sub["smart_bonus"].dropna()
    if len(sb) == 0:
        return True
    if (sb >= 7).any() and not (sb == 5).any():
        return True
    return False


def _ranking_by_date(spec, dip_days: int = 0, order: str = "score") -> dict:
    """{data: [ticker ordinati per score desc tra i qualificati]} da ranking_history.
    Per gli spec che filtrano su smart_bonus, SALTA le sedute con bonus IMMATURO (vedi
    _smart_immaturo): 02/09 (tutto-NaN) e 03/09 (scala gonfiata, nessun +5) -> l'avvio usa la prima
    seduta affidabile (04/09). Senza questo, smartmoney entrava su UBER/PGR/AVGO col +7 del 03/09,
    titoli a +6 (fuori filtro) gia' il 04/09.
    dip_days > 0: tiene solo i titoli in STORNO, cioe' con rendimento <= 0 sulle ultime dip_days
    sedute alla data del segnale (prezzi fino a quella chiusura, no look-ahead).
    order="dip" (richiede dip_days): ordina per rendimento delle ultime dip_days sedute, dal piu' negativo
    (i piu' scontati prima) invece che per score."""
    if dip_days:
        cache = price_cache.load()
        didx = {d.strftime("%Y-%m-%d"): i for i, d in enumerate(cache.index)}

        def ret_dip(tk, d):
            """rendimento delle ultime dip_days sedute alla data d (None se manca il prezzo)."""
            i = didx.get(d)
            if i is None or i < dip_days or tk not in cache.columns:
                return None
            col = cache.columns.get_loc(tk)
            a, b = cache.iat[i - dip_days, col], cache.iat[i, col]
            return float(b / a - 1) if pd.notna(a) and pd.notna(b) and a > 0 else None

        def in_storno(tk, d):
            m = ret_dip(tk, d)
            return m is not None and m <= 0
    rh = pd.read_csv(HISTORY)
    rh["date"] = pd.to_datetime(rh["date"]).dt.strftime("%Y-%m-%d")
    usa_smart = "smartmoney" in spec.get("all", {}) or any(
        "smartmoney" in g for g in spec.get("any", []))
    out = {}
    for d, sub in rh.groupby("date"):
        if usa_smart and _smart_immaturo(sub):
            continue                             # bonus immaturo: salto la seduta (buco/gonfiata)
        q = [(r["ticker"], -ret_dip(r["ticker"], d) if order == "dip" else r["score_100"]) for _, r in sub.iterrows()
             if _passa(r, spec) and (not dip_days or in_storno(r["ticker"], d))]
        q.sort(key=lambda x: -x[1])
        out[d] = [tk for tk, _ in q]
    return out


def rebuild(pid: str, spec: dict = None, dip_days: int = 0, order: str = "score", allow=None, start: str = START) -> dict:
    """spec: soglie da usare (default FILTER_SPEC[pid]); dip_days, order: vedi _ranking_by_date. Servono
    alle varianti che riusano lo stesso motore con regole diverse (es. smartdip).
    allow(signal_date, ticker) -> bool (25/12, STRONG MOMENTUM CLAUDE): i ribilanci e i top-5 restano quelli del
    motore; un titolo NUOVO del top-5 entra solo se allow lo approva (altrimenti il posto resta vuoto, come in QUALITY
    CLAUDE); chi e' gia' in portafoglio non si rivaluta. start: prima seduta simulata. Lo stato registra i giri in
    `rounds` (segnale, ingresso, candidati nuovi, comprati)."""
    cache = price_cache.load()
    sedute = list(cache.index)
    date_idx = {d.strftime("%Y-%m-%d"): i for i, d in enumerate(sedute)}
    bench = BENCH.get(pid, "SPY")
    bser = price_cache.series(cache, bench)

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

    rank = _ranking_by_date(spec if spec is not None else FILTER_SPEC[pid], dip_days, order)
    if SECTOR_CAP.get(pid):
        rank = _cap_sectors(rank, SECTOR_CAP[pid])

    # RIBILANCIO: si DECIDE sulla chiusura dell'ULTIMA seduta del mese PRECEDENTE (segnale noto a
    # mercato chiuso) e si ESEGUE all'APERTURA del PRIMO giorno di borsa del mese nuovo (open X+1).
    # Es. ribilancio di ottobre: ranking del 30/09 -> acquisto all'open del 01/10.
    dates = [d.strftime("%Y-%m-%d") for d in cache.index if d.strftime("%Y-%m-%d") >= start]
    rank_dates = sorted(rank)                      # date con ranking disponibile (ranking_history)
    reb_days, seen_month = [], set()
    for d in dates:
        if d[:7] in seen_month:
            continue
        # SEGNALE = ultimo ranking disponibile STRETTAMENTE PRIMA di questo primo-giorno-del-mese
        # (= ultima seduta del mese precedente). All'avvio puo' non esistercene uno prima: uso il
        # primo ranking disponibile (il forward parte col ranking del 02/09, eseguito il 03/09).
        sig_dates = [rd for rd in rank_dates if rd < d]
        if sig_dates:
            sig_date = sig_dates[-1]               # ultima seduta del mese precedente
        else:
            sig_date = next((rd for rd in rank_dates if rd >= d), None)  # avvio: primo ranking
            if sig_date is None:
                continue
        seen_month.add(d[:7])
        ei = date_idx[d] if sig_dates else date_idx[sig_date] + 1  # esegue il 1o del mese (o X+1 all'avvio)
        if ei < len(sedute):
            reb_days.append((ei, rank[sig_date], sig_date))
    open_need = [(tk, sedute[ei].strftime("%Y-%m-%d")) for ei, rk, _ in reb_days for tk in rk[:TOP_ENTRY]]
    opens = price_cache.ensure_opens(sorted(set(open_need))) if open_need else price_cache.load_opens()

    # SIMULAZIONE per seduta: posizioni (dict tk->{shares,buy_price,entry_date}), cash, flow, realized.
    positions = {}          # tk -> {shares, buy_price, buy_date}
    cash = 0.0
    history = []
    b0 = None
    realized_cum = 0.0
    versato_cum = 0.0        # capitale FRESCO messo dentro (somma dei flow positivi)
    # mappa: seduta d'esecuzione -> ranking di quel ribilancio
    reb_at = {ei: (rk, sig) for ei, rk, sig in reb_days}
    start_i = next((i for i, d in enumerate(sedute) if d.strftime("%Y-%m-%d") >= start), len(sedute))
    rounds = []
    for i in range(start_i, len(sedute)):
        d = sedute[i].strftime("%Y-%m-%d")
        flow = 0.0
        if i in reb_at:
            rk, sig_date = reb_at[i]
            cands, ok = [], []
            entry = rk[:TOP_ENTRY]
            exit_ok = set(rk[:TOP_EXIT])
            # USCITE: chi non e' piu' nel top-exit -> vende all'open, capitale nel cash
            for tk in list(positions):
                if tk not in exit_ok:
                    p = open_on(opens, tk, i) or px(tk, i - 1) or positions[tk]["buy_price"]
                    val_out = positions[tk]["shares"] * p
                    cash += val_out
                    realized_cum += positions[tk]["shares"] * (p - positions[tk]["buy_price"])
                    del positions[tk]
            # ENTRATE: EUR2000 SOLO sui titoli NUOVI del top-entry (NON gia' posseduti): niente
            # accumulo, cosi' un titolo presente in piu' portafogli non viene sovrappesato. Chi e'
            # gia' dentro resta com'e'. L'acquisto paga PRIMA dal cuscinetto (cash dalle vendite),
            # versa fresco solo lo scoperto. Se si vende piu' di quanto si compra, il cash resta
            # parcheggiato (abbassa il rischio).
            for tk in entry:
                if tk in positions:
                    continue                         # gia' posseduto: non reinvestire
                cands.append(tk)
                if allow is not None and not allow(sig_date, tk):
                    continue                         # scartato dalla valutazione: il posto resta vuoto
                ok.append(tk)
                p = open_on(opens, tk, i)
                if not p:
                    continue
                amount = POSITION_EUR
                coperto = min(cash, amount)
                flow += amount - coperto
                cash -= coperto
                add_sh = amount / p
                buy = {"date": d, "amount": round(amount, 2), "price": round(p, 4),
                       "shares": round(add_sh, 6)}
                positions[tk] = {"shares": add_sh, "buy_price": p, "buy_date": d, "buys": [buy]}
            rounds.append({"signal": sig_date, "entry": d, "candidates": cands, "bought": ok})

        # valorizzazione giornaliera (chiusure)
        holds, val = [], cash
        for tk, pos in positions.items():
            p = px(tk, i) or pos["buy_price"]
            val += pos["shares"] * p
            holds.append({"ticker": tk, "shares": round(pos["shares"], 6),
                          "price": round(p, 4), "buy_price": round(pos["buy_price"], 4)})

        bp = bser[bser.index <= sedute[i]]
        bp = float(bp.iloc[-1]) if len(bp) else None
        if b0 is None and bp is not None:
            b0 = bp
        versato_cum += flow      # flow = capitale fresco versato in questa seduta
        # INVESTED = capitale nelle POSIZIONI APERTE ora (EUR2000 x n. posizioni), tenuto DISTINTO
        # dal CASH (cuscinetto parcheggiato). VALUE = posizioni + cash. Il versato cumulato (fresco
        # messo di tasca) puo' essere > INVESTED+CASH se una vendita in perdita ha richiesto fresco
        # extra: quella differenza e' il REALIZED negativo.
        invested = POSITION_EUR * len(positions)
        point = {"date": d, "value": round(val, 2), "invested": round(invested, 2), "realized": round(realized_cum, 2),
                 "cash": round(cash, 2),
                 "holdings": sorted(holds, key=lambda x: -x["shares"] * x["price"]),
                 "bench": round(bp, 4) if bp else None, "bench_ticker": bench}
        if flow:
            point["flow"] = round(flow, 2)
        history.append(point)

    last_i = len(sedute) - 1
    pos_out = {tk: {"shares": pos["shares"], "buy_price": pos["buy_price"],
                    "buy_date": pos["buy_date"], "last_price": px(tk, last_i) or pos["buy_price"],
                    # capitale VERSATO su questo titolo (somma degli acquisti) + storico acquisti
                    "cost": round(sum(b["amount"] for b in pos.get("buys", [])), 2),
                    "buys": pos.get("buys", [])}
               for tk, pos in positions.items()}

    return {"capital0": CAPITAL0, "cash": round(cash, 2), "positions": pos_out,
            "history": history, "rounds": rounds,
            "_last_val": history[-1]["value"] if history else 0.0,
            "last_rebalance": max(seen_month) if seen_month else None,
            "candidates": candidates(rank_dates[-1], rank[rank_dates[-1]], TOP_ENTRY, TOP_EXIT) if rank_dates else None,
            "cand_hist": cand_hist({d: candidates(d, rank[d], TOP_ENTRY, TOP_EXIT) for d in rank_dates})}


def main():
    for pid in ["core", "aggressive", "smartmoney", "smartdef"]:
        st = rebuild(pid)
        with open(data(f"portfolio_state_{pid}.json"), "w") as f:
            json.dump(st, f, indent=2)
        perf = real_pct(st) or 0.0
        print(f"[{pid}] ricostruito: {len(st['history'])} sedute, {len(st['positions'])} posizioni, "
              f"cash EUR{st['cash']:.0f}, rendimento {perf:+.2f}% (REAL)")


if __name__ == "__main__":
    main()
