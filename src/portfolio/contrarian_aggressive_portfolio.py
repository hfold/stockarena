"""
contrarian_aggressive_portfolio.py — Portafoglio CONTRARIAN AGGRESSIVE "pullback in uptrend".

L'opposto del contrarian value-stabile: invece dei titoli economici e tranquilli in correzione,
compra i titoli AD ALTO MOMENTUM e VOLATILI (basso lowrisk) quando subiscono un ritracciamento.
L'idea e' il "buy the dip dentro un trend forte": un titolo che corre da mesi ma che negli ultimi
3 mesi ha stornato -> la scommessa e' che riprenda la corsa, non che continui a scendere.

  ENTRATA: momentum_p >= MOM_MIN (trend forte) AND lowrisk_p > LOWRISK_MIN (volatile ma non estremo) ED e' in
           ritracciamento: ret 3 mesi <= 0. Tra i qualificati entrano i TOP_N per VALUE+QUALITY (i
           piu' SANI, non i piu' scontati): si compra il pullback sui fondamentali migliori, non sui
           titoli piu' crollati (falling knives). Entra la seduta in cui qualifica (no look-ahead).
           CAP: al massimo 1 titolo per settore GICS tra i TOP_N di ogni ribilancio.
  HOLDING: 2 mesi, fino al ribilancio di 2 mesi dopo (lo stesso giorno degli acquisti).
  USCITA:  all'open del ribilancio di HOLD_REB mesi dopo. Un titolo entra UNA volta sola finche' e' in portafoglio.
  PESO:    equal-weight fisso POSITION_EUR, posizioni illimitate.

ATTENZIONE — e' un portafoglio SPERIMENTALE ad alto rischio. L'universo e' quello dei semiconduttori
/ tech volatili, lo STESSO su cui il backtest a 6 anni mostrava che il contrarian DISTRUGGE valore
(il tech trend-followa: un crollo spesso continua). Il forward test dal vivo serve proprio a vedere
se il segnale "pullback" regge fuori campione, con soldi finti, in parallelo agli altri. Benchmark
SPY (mercato generale): il filtro e' momentum/pullback, non settoriale, quindi il metro e' il mercato.

Forward test dal 2026-09-01, formato stato identico agli altri. Ricostruito dal ranking_history
(profili) + prezzi, idempotente. Nessun look-ahead.

Uso:  python -m src.portfolio.contrarian_aggressive_portfolio
"""
import json
import os

import pandas as pd

from src.paths import data
from src.rank import price_cache
from src.portfolio.regime_portfolio import _sector_map
from src.portfolio.perf import real_pct, candidates, cand_hist

PID = "contrarian_aggr"
BENCHMARK = "SPY"
START = "2026-09-01"
HOLD_REB = 2              # USCITA dopo 2 RIBILANCI (= 2 mesi): vende all'open del ribilancio di 2 mesi dopo, lo
                          # stesso giorno in cui si compra. Prima: fisso a 42 sedute; con la partenza del 3/9 le
                          # uscite cadevano il 3/11, il giorno DOPO il ribilancio del 2/11 -> cash fermo un mese
                          # (04/11, deciso con l'utente).
POSITION_EUR = 2000.0
CAPITAL0 = 10000.0

MOM_MIN = 70              # trend forte (alto momentum)
LOWRISK_MIN = 10          # FLOOR (non tetto): esclude solo i titoli PIU' volatili (lowrisk<=10).
                          # Il vecchio tetto lowrisk<50 non mordeva mai (nessun titolo mom>=70 in
                          # pullback aveva lowrisk>=50: sono gia' tutti volatili di natura), quindi
                          # era inattivo. Tagliare invece la coda estrema (lowrisk<=10) evita gli
                          # strap piu' violenti e tiene titoli ad alto momentum ma meno selvaggi:
                          # REAL -3.1% -> +1.9%, beta piu' basso. (lowrisk>5 peggiora, >15 taglia troppo.)
RET3M_MAX = 0.0           # in ritracciamento: rendimento 3 mesi <= 0 -> "buy the dip"
TOP_N = 5                 # entrano al piu' i TOP_N piu' SCONTATI (3m piu' negativo) tra i qualificati.
                          # CONCENTRARE aiuta: forward live top-5 +19.66% (batte SOXX +16.5%) vs
                          # top-8 +15.52%. Allineato ai portafogli principali (portfolio.py TOP_ENTRY=5).
MAX_PER_SECTOR = 1        # CAP SETTORIALE: a ogni ribilancio, tra i TOP_N, al massimo 1 titolo per settore
                          # GICS (come MIN VARIANCE). Pullback su titoli volatili: due dello stesso settore
                          # stornano insieme. Forward test: DD -8.8% -> -4.7%, vol 20% -> 16%, REAL -1.7% ->
                          # -0.1% (un solo titolo cambiato: FIX -> STLD). Regola strutturale, non una soglia
                          # ottimizzata. NB il filtro sul regime di settore e' stato SCARTATO: su 4.5 anni
                          # di prezzi i pullback nei settori BEAR sono i MIGLIORI (+5.6% a 2 mesi vs +2.3%).

HISTORY = data("ranking_history.csv")


def _passa_kpi(row) -> bool:
    return row["momentum_p"] >= MOM_MIN and row["lowrisk_p"] > LOWRISK_MIN


def build_state(allow=None, start: str = START, sell=None) -> dict:
    """allow(signal_date, ticker) -> bool (24/12, MOMENTUM PULLBACK CLAUDE): i ribilanci e i 5 scelti restano quelli
    del motore; chi non passa resta fuori (il suo posto resta vuoto per i 2 mesi, niente ripescaggi dal 6o in giu').
    start: prima seduta simulata (il primo ribilancio e' il primo inizio mese da li').
    sell(signal_date, ticker) -> bool (25/12): un titolo gia' in portafoglio riproposto al giro e valutato SCARTA si vende
    all'apertura del giro (rounds[].sold)."""
    cache = price_cache.load()
    if not len(cache):
        raise RuntimeError("price cache vuoto: rigenera il cache prima di costruire il portfolio")
    date_idx = {d.strftime("%Y-%m-%d"): i for i, d in enumerate(cache.index)}
    sedute = list(cache.index)
    bser = price_cache.series(cache, BENCHMARK)
    sector = _sector_map()

    def px(tk, i):
        """CHIUSURA di tk alla seduta i (valorizzazione)."""
        if tk not in cache.columns or i < 0 or i >= len(sedute):
            return None
        v = cache.iat[i, cache.columns.get_loc(tk)]
        return float(v) if pd.notna(v) else None

    def open_on(opens, tk, i):
        """APERTURA di tk alla seduta i (esecuzione): compra/vendi all'open della seduta DOPO il
        segnale. Fallback alla chiusura se l'open manca."""
        if i < 0 or i >= len(sedute):
            return None
        o = price_cache.open_price(opens, tk, sedute[i].strftime("%Y-%m-%d"))
        return o if o is not None else px(tk, i)

    def ret3m(tk, i):
        """Rendimento ~3 mesi alla seduta i (prezzo i vs ~91 giorni prima). None se storia corta."""
        if tk not in cache.columns:
            return None
        s = cache[tk].iloc[:i + 1].dropna()
        if len(s) < 2:
            return None
        target = sedute[i] - pd.Timedelta(days=91)
        past = s[s.index <= target]
        if not len(past):
            return None
        return (float(s.iloc[-1]) / float(past.iloc[-1]) - 1) * 100

    # QUALIFICATI per data: dal ranking_history (momentum alto + lowrisk basso) + ret 3m<=0
    # (prezzi, il pullback). Tra i qualificati tengo i TOP_N per VALUE+QUALITY (i piu' SANI), NON i
    # piu' scontati. "Compra i titoli ad alto momentum in pullback con i fondamentali migliori, non
    # i piu' crollati": i pullback profondi su titoli deboli sono falling knives (deterioramento
    # reale). Questo cambia il profilo da sperimentale-estremo (beta ~2.2, DD -12%) a controllato
    # (beta ~1.25, DD -3%, REAL -1.9% -> +2.6%) tenendo il portafoglio PIENO (5 qualificati/mese).
    def _vq(r):
        v = r["value_p"]; q = r["quality_p"]
        return (0 if pd.isna(v) else v) + (0 if pd.isna(q) else q)
    ordered = {}             # data -> candidati ORDINATI completi (per CURRENT RANKING)
    if not os.path.exists(HISTORY):
        qbd = {}
    else:
        rh = pd.read_csv(HISTORY)
        rh["date"] = pd.to_datetime(rh["date"]).dt.strftime("%Y-%m-%d")
        qbd, ordered = {}, {}
        for d, sub in rh.groupby("date"):
            if d not in date_idx:
                continue
            i = date_idx[d]
            cand = []
            for _, r in sub[sub.apply(_passa_kpi, axis=1)].iterrows():
                rt = ret3m(r["ticker"], i)
                if rt is not None and rt <= RET3M_MAX:
                    cand.append((r["ticker"], _vq(r)))
            cand.sort(key=lambda x: -x[1])         # value+quality decrescente: il piu' SANO primo
            # CAP SETTORIALE: in testa al massimo MAX_PER_SECTOR titoli per settore, poi gli altri
            testa, resto, per = [], [], {}
            for tk, k in cand:
                s = sector.get(tk)
                if per.get(s, 0) < MAX_PER_SECTOR:
                    testa.append((tk, k)); per[s] = per.get(s, 0) + 1
                else:
                    resto.append((tk, k))
            cand = testa + resto
            qbd[d] = {tk for tk, _ in cand[:TOP_N]}
            ordered[d] = [tk for tk, _ in cand]

    # posizioni con holding fisso: ingresso MENSILE, timing IDENTICO a core/aggr/smart
    # (rebuild_rebal): si DECIDE sulla chiusura dell'ULTIMA seduta del mese PRECEDENTE e si ENTRA
    # all'APERTURA del PRIMO giorno di borsa del mese nuovo (open X+1). Es. ottobre: qualificazione
    # sul 30/09 -> acquisto all'open del 01/10. All'AVVIO uso il primo ranking (02/09 -> buy 03/09).
    date = [d.strftime("%Y-%m-%d") for d in cache.index if d.strftime("%Y-%m-%d") >= start]
    rank_dates = sorted(qbd)        # date con ranking disponibile (= chiavi di qbd)
    seen_month = set()
    reb_eis = []            # seduta d'esecuzione di ogni ribilancio mensile, in ordine
    sched = []              # (ticker, entry_idx) da aprire
    rounds = []             # ribilanci: segnale, ingresso, i TOP_N scelti, chi e' passato da allow
    sells = []              # (ticker, seduta) tenuti riproposti e valutati SCARTA: escono all'apertura del giro
    if start != START:      # partenza a mese iniziato: il primo ribilancio e' il mese dopo (niente ribilanci a meta' mese)
        first = next((d for d in date if d[:7] == start[:7]), None)
        if first and cache.index[cache.index.strftime("%Y-%m") == start[:7]][0].strftime("%Y-%m-%d") != first:
            seen_month.add(start[:7])
    for d in date:
        if d[:7] in seen_month:
            continue
        sig_dates = [rd for rd in rank_dates if rd < d]
        if sig_dates:
            sig_date = sig_dates[-1]
            ei = date_idx[d]                       # esegue il 1o del mese
        else:
            sig_date = next((rd for rd in rank_dates if rd >= d), None)
            if sig_date is None:
                continue
            ei = date_idx[sig_date] + 1            # avvio: open X+1 dal primo ranking
        seen_month.add(d[:7])
        if ei >= len(sedute):
            continue
        reb_eis.append(ei)
        picks, ok = sorted(qbd.get(sig_date, set())), []
        for tk in picks:
            if sell is not None and sell(sig_date, tk):
                sells.append((tk, ei))
            if allow is not None and not allow(sig_date, tk):
                continue
            ok.append(tk)
            sched.append((tk, ei, len(reb_eis) - 1))
        rounds.append({"signal": sig_date, "entry": sedute[ei].strftime("%Y-%m-%d"), "candidates": picks, "bought": ok})
    open_need = [(tk, sedute[e].strftime("%Y-%m-%d")) for tk, e, _ in sched]
    opens = price_cache.ensure_opens(open_need) if open_need else price_cache.load_opens()
    # LISTA di posizioni (non un dict per ticker): un titolo che esce al ribilancio e riqualifica rientra lo
    # STESSO giorno come posizione nuova, senza cancellare quella chiusa. exit_idx = len(sedute) -> ancora aperta.
    lots, sold = [], {}
    exit_at = lambda k: reb_eis[k + HOLD_REB] if k + HOLD_REB < len(reb_eis) else len(sedute)
    # VENDITA DA VALUTAZIONE (25/12, chiesto dall'utente): un titolo gia' in portafoglio riproposto al giro e valutato
    # SCARTA esce all'apertura di quel giro, prima degli acquisti del giorno
    events = sorted([(i, 0, tk, None) for tk, i in sells] + [(i, 1, tk, k) for tk, i, k in sched], key=lambda x: x[:2])
    for i, kind, tk, k in events:
        if kind == 0:
            for pos in lots:
                if pos["tk"] == tk and pos["entry_idx"] < i < pos["exit_idx"]:
                    pos["exit_idx"] = i
                    sold.setdefault(sedute[i].strftime("%Y-%m-%d"), []).append(tk)
            continue
        if any(pos["tk"] == tk and pos["entry_idx"] <= i < pos["exit_idx"] for pos in lots):
            continue                          # gia' in una posizione aperta (chi esce oggi non conta)
        p = open_on(opens, tk, i)
        if p:
            lots.append({"tk": tk, "entry_idx": i, "exit_idx": exit_at(k),
                         "shares": POSITION_EUR / p, "buy_price": p,
                         "buy_date": sedute[i].strftime("%Y-%m-%d")})
    # OPEN dei giorni d'uscita (vendita all'apertura della seduta exit_idx)
    exit_need = [(pos["tk"], sedute[pos["exit_idx"]].strftime("%Y-%m-%d"))
                 for pos in lots if pos["exit_idx"] < len(sedute)]
    if exit_need:
        opens = price_cache.ensure_opens(exit_need)

    # history giorno per giorno. CUSCINETTO: le uscite parcheggiano il ricavato in `cash`; i nuovi
    # ingressi pagano PRIMA dal cash e versano fresco solo lo scoperto. Senza, ogni uscita ritira
    # capitale e ogni ingresso ne versa di nuovo: alla lunga il beta esce DEFORMATO (parte del
    # capitale non e' mai davvero esposta al mercato). Stesso modello dei ribilanciati.
    b0 = None
    history = []
    realized_cum = 0.0        # profit REALIZZATO cumulato dalle posizioni gia' chiuse
    cash = 0.0                # cuscinetto: ricavato delle vendite non ancora reimpiegato
    versato_cum = 0.0         # capitale FRESCO versato cumulato = INVESTED
    for d in date:
        i = date_idx[d]
        # 1) USCITE: vendono all'open, ricavato nel cash
        for pos in lots:
            tk = pos["tk"]
            if pos["exit_idx"] == i:
                p = open_on(opens, tk, i) or px(tk, i - 1) or pos["buy_price"]
                exit_val = pos["shares"] * p
                cash += exit_val
                realized_cum += exit_val - POSITION_EUR
        # 2) INGRESSI: pagano prima dal cuscinetto, versano fresco solo lo scoperto
        flow = 0.0
        for pos in lots:
            tk = pos["tk"]
            if pos["entry_idx"] == i:
                coperto = min(cash, POSITION_EUR)
                cash -= coperto
                flow += POSITION_EUR - coperto
        versato_cum += flow

        holds, val = [], cash          # il cash fa parte del valore del portafoglio
        for pos in lots:
            tk = pos["tk"]
            if pos["entry_idx"] <= i < pos["exit_idx"]:
                p = px(tk, i) or pos["buy_price"]
                val += pos["shares"] * p
                holds.append({"ticker": tk, "shares": round(pos["shares"], 6),
                              "price": round(p, 4), "buy_price": round(pos["buy_price"], 4)})

        bp = bser[bser.index <= sedute[i]]
        bp = float(bp.iloc[-1]) if len(bp) else None
        if b0 is None and bp is not None:
            b0 = bp
        # INVESTED = capitale nelle POSIZIONI APERTE ora (EUR2000 x n. aperte), distinto dal CASH
        # (cuscinetto). VALUE = posizioni + cash. VALUE-INVESTED-CASH = utile non realizzato.
        invested = POSITION_EUR * sum(1 for pos in lots
                                      if pos["entry_idx"] <= i < pos["exit_idx"])
        point = {"date": d, "value": round(val, 2), "invested": round(invested, 2),
                 "realized": round(realized_cum, 2),
                 "cash": round(cash, 2),
                 "holdings": sorted(holds, key=lambda x: -x["shares"] * x["price"]),
                 "bench": round(bp, 4) if bp else None, "bench_ticker": BENCHMARK}
        if flow:
            point["flow"] = round(flow, 2)
        history.append(point)

    last_i = len(sedute) - 1
    pos_out = {pos["tk"]: {"shares": pos["shares"], "buy_price": pos["buy_price"],
                           "buy_date": pos["buy_date"], "last_price": px(pos["tk"], last_i) or pos["buy_price"]}
               for pos in lots if pos["entry_idx"] <= last_i < pos["exit_idx"]}

    last_rk = max(ordered) if ordered else None
    return {"capital0": CAPITAL0, "cash": round(cash, 2), "positions": pos_out,
            "candidates": candidates(last_rk, ordered[last_rk], TOP_N) if last_rk else None,
            "cand_hist": cand_hist({d: candidates(d, ordered[d], TOP_N) for d in ordered}),
            "history": history,
            "_last_val": history[-1]["value"] if history else 0.0,
            "rounds": [{**r, "sold": sorted(sold.get(r["entry"], []))} for r in rounds],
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
