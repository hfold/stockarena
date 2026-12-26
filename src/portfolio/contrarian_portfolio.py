"""
contrarian_portfolio.py — Portafoglio CONTRARIAN value-stabile (forward test dal vivo).

Compra titoli di QUALITA' ed ECONOMICI quando il mercato li punisce temporaneamente: value
investing con timing di ingresso contrarian (mean-reversion). L'analisi su 6 anni di prezzi
(2021-2026) ha mostrato che questo profilo mean-reverte in modo robusto (win 64%, +1.19%/mese,
6/6 anni positivi), al contrario del contrarian sui titoli growth/tech (che trend-followano e
dove comprare i cali DISTRUGGE valore).

  ENTRATA: il titolo passa il filtro value_p>=60 AND lowrisk_p>=60 AND growth_p>=40 (economico,
           stabile, con business ancora in crescita -> NON una value-trap in declino) ED e' in
           correzione: ret 3 mesi <= 0. Tra i qualificati entrano i TOP_N piu' SCONTATI (3m piu'
           negativo: il "dip piu' profondo" ha il maggior rimbalzo). Entra la seduta in cui
           qualifica (no look-ahead). Economico + stabile + sano + molto giu' = max rimbalzo.
  HOLDING: 2 mesi, fino al ribilancio di 2 mesi dopo (lo stesso giorno degli acquisti). Il rimbalzo value e' graduale: 2 mesi e' il
           punto dolce (robustezza 5/6 anni, meglio di 1m e 3m).
  USCITA:  all'open del ribilancio di HOLD_REB mesi dopo. Un titolo entra UNA volta sola finche' e' in portafoglio.
  PESO:    equal-weight fisso POSITION_EUR, posizioni ILLIMITATE.

Forward test dal 2026-09-01, formato stato identico agli altri. Ricostruito dal ranking_history
(profili) + prezzi, idempotente. Nessun look-ahead: filtri e ret 3m a una data usano solo dati
fino a quella data.

Uso:  python -m src.portfolio.contrarian_portfolio
"""
import json
import os

import pandas as pd

from src.paths import data
from src.rank import price_cache
from src.portfolio.perf import real_pct, candidates, cand_hist

PID = "contrarian"
BENCHMARK = "SPY"
START = "2026-09-01"
HOLD_REB = 2              # USCITA dopo 2 RIBILANCI (= 2 mesi): vende all'open del ribilancio di 2 mesi dopo, lo
                          # stesso giorno in cui si compra. Prima: fisso a 42 sedute; con la partenza del 3/9 le
                          # uscite cadevano il 3/11, il giorno DOPO il ribilancio del 2/11 -> cash fermo un mese
                          # (04/11, deciso con l'utente).
POSITION_EUR = 2000.0
CAPITAL0 = 10000.0

VALUE_MIN = 60
LOWRISK_MIN = 60
GROWTH_MIN = 40
RET3M_MAX = 0.0           # in correzione: rendimento 3 mesi <= 0
TOP_N = 5                 # a inizio mese entrano al piu' i TOP_N piu' SCONTATI (3m piu' negativo)
                          # tra i qualificati: comprare "il dip piu' profondo" tra i value sani
                          # massimizza il rimbalzo. CONCENTRARE aiuta: nel forward live top-5 rende
                          # +1.14% vs top-8 +0.64% (i titoli PIU' scontati sono i migliori, l'8o
                          # dilui­sce). top-5 allinea anche ai portafogli principali (portfolio.py,
                          # TOP_ENTRY=5). top-3 renderebbe di piu' (+3.41%) ma 3 titoli/mese = troppa
                          # varianza su poche posizioni. Backtest 6 anni validava top-8 vs ~56.

HISTORY = data("ranking_history.csv")


def _passa_kpi(row) -> bool:
    return (row["value_p"] >= VALUE_MIN and row["lowrisk_p"] >= LOWRISK_MIN
            and row["growth_p"] >= GROWTH_MIN)


def build_state(allow=None, start: str = START, sell=None) -> dict:
    """allow(signal_date, ticker) -> bool (25/12, CONTRARIAN CLAUDE): i ribilanci e i 5 scelti restano quelli di
    CONTRARIAN, si compra solo chi passa allow (gli altri posti restano vuoti). start: prima seduta simulata.
    sell(signal_date, ticker) -> bool (25/12): un titolo gia' in portafoglio riproposto al giro e valutato SCARTA si vende
    all'apertura del giro (rounds[].sold)."""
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

    # QUALIFICATI per data: dal ranking_history (filtri KPI) + ret 3m<=0 (prezzi). Tra i
    # qualificati tengo i TOP_N piu' SCONTATI (ret 3m piu' negativo): sono quelli col maggior
    # spazio di rimbalzo, e limita il numero di posizioni.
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
                    cand.append((r["ticker"], rt))
            cand.sort(key=lambda x: x[1])          # ret 3m crescente: piu' scontato primo
            qbd[d] = {tk for tk, _ in cand[:TOP_N]}
            ordered[d] = [tk for tk, _ in cand]

    # posizioni con holding fisso: GLI INGRESSI AVVENGONO SOLO IL PRIMO GIORNO DI BORSA DEL MESE
    # (come il backtest su 6 anni, che valutava i candidati una volta al mese). Entra i TOP_N
    # scontati di quel giorno, li tiene fino al ribilancio di 2 mesi dopo. Valutare ogni giorno sarebbe piu' attivo ma
    # non e' la strategia validata. Un titolo entra una volta sola finche' e' aperto.
        date = [d.strftime("%Y-%m-%d") for d in cache.index if d.strftime("%Y-%m-%d") >= start]
    # ingresso MENSILE, timing IDENTICO a core/aggr/smart (rebuild_rebal): si DECIDE sulla
    # chiusura dell'ULTIMA seduta del mese PRECEDENTE (segnale noto a mercato chiuso) e si ENTRA
    # all'APERTURA del PRIMO giorno di borsa del mese nuovo (open X+1). Es. ribilancio di ottobre:
    # qualificazione sul 30/09 -> acquisto all'open del 01/10. All'AVVIO non c'e' un ranking prima:
    # uso il primo disponibile (ranking 02/09 -> acquisto 03/09). Si esce all'apertura di exit_idx.
    rank_dates = sorted(qbd)        # date con ranking disponibile (= chiavi di qbd)
    seen_month = set()
    reb_eis = []            # seduta d'esecuzione di ogni ribilancio mensile, in ordine
    sched = []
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
