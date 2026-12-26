"""
big_movers_portfolio.py — Portafoglio EVENT-DRIVEN sui big movers (forward test dal vivo).

Diverso dagli altri portafogli (core/aggressive/smartmoney), che ribilanciano in blocco il
primo del mese su filtri di ranking. Qui ogni titolo entra ed esce PER CONTO SUO:

  ENTRATA: quando un titolo diventa big mover con un driver che l'event study ha mostrato
           predittivo. Dall'analisi (1 mese di storico, indicativa):
             - value  -> solo balzi POSITIVI (titolo crollato post-earning che rimbalza: +11%/100%)
             - upside -> ENTRAMBE le direzioni (riflette il prezzo recente; neg = titolo in corsa)
             - momentum -> ENTRAMBE le direzioni
           ESCLUSI: smart money (il balzo NON anticipa il rendimento, -0.6%) e growth (lento, ~0).
           + FILTRO TREND: solo titoli con rendimento 12 mesi FORTE (>30%) alla data del balzo.
           Il big mover funziona solo su titoli in forte uptrend annuale; su un titolo debole e'
           un falso segnale (rimbalzo che poi ricade). Dai dati: 12m>30% -> +16% alpha vs +10% a 0.
           + FILTRO RISCHIO: esclude la coda ULTRA-volatile (lowrisk_p < 5 alla data del balzo, il
           5% piu' volatile dell'S&P500). I big mover sono volatili per natura, quindi si taglia
           solo l'estremo (un filtro alto svuoterebbe il portafoglio): +9.7% vs +2.7%, vol e DD
           migliori, tenendo ~14 titoli.
           Un titolo entra UNA volta sola (il primo balzo qualificante); un ri-balzo mentre e'
           gia' dentro viene ignorato (niente reset del timer).
  PREZZO:  chiusura del giorno del balzo. Si entra la seduta DOPO il segnale (no look-ahead:
           il ranking di un giorno e' noto solo a mercato chiuso).
  USCITA:  dopo HOLD sedute (1 mese di borsa). Holding fisso per-titolo.
  PESO:    equal-weight fisso POSITION_EUR per posizione, numero di posizioni ILLIMITATO.

Forward test: parte il 2026-09-01 come gli altri (confrontabile). Lo stato (history giornaliera
+ posizioni) e' nello stesso formato degli altri -> l'export e il frontend lo mostrano uguale.
Rigenerato da zero a ogni run DALLO STORICO dei big movers (deterministico, idempotente): non
e' append-only come big_movers.csv, perche' qui lo stato E' funzione pura dello storico eventi.

Uso:  python -m src.portfolio.big_movers_portfolio
"""
import json
import os

import pandas as pd

from src.paths import data
from src.rank import price_cache, big_movers
from src.portfolio.perf import real_pct

PID = "bigmovers"
BENCHMARK = "SPY"
START = "2026-09-01"
HOLD = 21                 # sedute di borsa = ~1 mese
POSITION_EUR = 2000.0     # quota fissa per posizione (come gli altri portafogli)
CAPITAL0 = 10000.0        # base dell'indice (coerente con gli altri)

# driver ammessi e la direzione del balzo che qualifica l'entrata
#   value: solo delta>0 ; momentum: entrambe le direzioni
# SCELTA 2026-10-22 (valutata in EQUAL-WEIGHT, la metrica onesta sulla selezione): solo VALUE+ e
# MOMENTUM. L'UPSIDE (il driver piu' numeroso, 144 balzi) e' RUMOROSO: i suoi risultati ballano
# molto coi filtri e dipendono da singoli titoli (STX) - non dava indicazioni pulite. SMART MONEY
# resta escluso (contro-indicatore). value+ (titoli crollati che rimbalzano) e momentum (sia
# accelerazione sia decelerazione: i momentum NEGATIVI sono difensivi anti-ciclici a beta ~0) sono
# due segnali DIVERSI e complementari che insieme si bilanciano: STOCKS +18.8%, beta 1.01 (quasi
# market, non esplosivo), vol 22%, maxDD -3.8%, 11 titoli. SENZA filtri trend/lowrisk: aggiungerli
# o riporta la volatilita' (trend>30 -> beta 3.4) o svuota il pool. growth/quality/lowrisk come
# driver sono esclusi: 1-3 balzi ciascuno, troppo rari.
QUALIFY = {"value": "up", "momentum": "both"}

# FILTRI TREND e LOWRISK DISATTIVATI (soglie a -inf). Valutato in equal-weight: coi soli driver
# value+/momentum la BASE senza filtri e' gia' ottimale (beta 1.01, DD -3.8%). Il filtro trend>30
# RIPORTA la volatilita' (beta 3.4: seleziona i titoli in forte corsa, i piu' volatili), il lowrisk
# svuota il pool. I due driver value+/momentum si bilanciano da soli (value = rimbalzi a beta alto,
# momentum neg = difensivi a beta ~0). Le costanti restano (il loop le usa) ma non filtrano nulla.
TREND_DAYS = 365
TREND_MIN = -1e9           # disattivato: nessun requisito di uptrend annuale
LOWRISK_MIN = -1e9         # disattivato: nessun floor di volatilita'
HISTORY = data("ranking_history.csv")


def _qualifica(driver: str, delta: int) -> bool:
    rule = QUALIFY.get(driver)
    if rule is None:
        return False
    if rule == "up":
        return delta > 0
    return True            # both


def _entries() -> pd.DataFrame:
    """Prima entrata per ticker: il primo balzo qualificante nello storico big movers."""
    bm = big_movers.load()
    if not len(bm):
        return pd.DataFrame(columns=["date", "ticker", "driver", "delta"])
    q = bm[bm.apply(lambda r: _qualifica(r["driver"], r["delta"]), axis=1)]
    if not len(q):
        return pd.DataFrame(columns=["date", "ticker", "driver", "delta"])
    return q.sort_values("date").drop_duplicates("ticker", keep="first")[
        ["date", "ticker", "driver", "delta"]]


def build_state() -> dict:
    """Ricostruisce lo stato del forward test dallo storico eventi + prezzi cache."""
    cache = price_cache.load()
    if not len(cache):
        raise RuntimeError("price cache vuoto: rigenera il cache prima di costruire il portfolio")
    sedute = list(cache.index)
    date_idx = {d.strftime("%Y-%m-%d"): i for i, d in enumerate(sedute)}

    def px_on(tk, i):
        """CHIUSURA di tk alla seduta con indice i (None se assente): per la valorizzazione."""
        if tk not in cache.columns or i < 0 or i >= len(sedute):
            return None
        v = cache.iat[i, cache.columns.get_loc(tk)]
        return float(v) if pd.notna(v) else None

    def open_on(opens, tk, i):
        """APERTURA di tk alla seduta i: prezzo d'esecuzione (compra/vendi all'open della seduta
        DOPO il segnale). Fallback alla chiusura se l'open manca (robustezza)."""
        if i < 0 or i >= len(sedute):
            return None
        o = price_cache.open_price(opens, tk, sedute[i].strftime("%Y-%m-%d"))
        return o if o is not None else px_on(tk, i)

    def trend_ret(tk, i):
        """Rendimento TREND_DAYS alla seduta i (prezzo di i vs ~1 anno prima). None se la storia
        non arriva indietro. Usa SOLO dati fino a i -> niente look-ahead (il trend all'entrata
        e' noto quel giorno)."""
        if tk not in cache.columns:
            return None
        s = cache[tk].iloc[:i + 1].dropna()
        if len(s) < 2:
            return None
        target = sedute[i] - pd.Timedelta(days=TREND_DAYS)
        past = s[s.index <= target]
        if not len(past):
            return None
        return (float(s.iloc[-1]) / float(past.iloc[-1]) - 1) * 100

    entries = _entries()
    # lowrisk_p alla data del balzo (dal ranking_history): per il filtro di rischio. {(tk,data): lowrisk_p}
    lowrisk = {}
    if os.path.exists(HISTORY):
        rh = pd.read_csv(HISTORY)
        rh["date"] = pd.to_datetime(rh["date"]).dt.strftime("%Y-%m-%d")
        lowrisk = {(r.ticker, r.date): r.lowrisk_p for r in rh.itertuples()
                   if pd.notna(r.lowrisk_p)}
    # pre-filtro i segnali validi e raccolgo le (ticker, data X+1) per scaricare gli OPEN:
    # si ENTRA all'apertura della seduta DOPO il balzo (sig+1). I filtri (trend, rischio) sono
    # valutati alla data del SEGNALE (cio' che era noto a mercato chiuso -> no look-ahead).
    valid = []            # (ticker, sig, driver, delta)
    open_need = []
    for _, e in entries.iterrows():
        d = e["date"]
        if d not in date_idx:
            continue
        sig = date_idx[d]
        if TREND_MIN > -1e8:                   # filtro trend attivo: richiede 12m noto e > soglia
            tr = trend_ret(e["ticker"], sig)
            if tr is None or tr <= TREND_MIN:
                continue
        if LOWRISK_MIN > -1e8:                  # filtro rischio attivo
            lr = lowrisk.get((e["ticker"], d))
            if lr is not None and lr < LOWRISK_MIN:
                continue
        if sig + 1 >= len(sedute):            # segnale piu' recente: aspetta la seduta nuova
            continue
        valid.append((e["ticker"], sig, e["driver"], int(e["delta"])))
        open_need.append((e["ticker"], sedute[sig + 1].strftime("%Y-%m-%d")))
    opens = price_cache.ensure_opens(open_need) if open_need else price_cache.load_opens()

    # posizioni: entra all'OPEN della seduta sig+1; HOLD sedute, esce all'open della seduta d'uscita.
    positions = {}
    for tk, sig, driver, delta in valid:
        i = sig + 1
        p = open_on(opens, tk, i)             # prezzo d'acquisto = apertura seduta dopo il segnale
        if not p:
            continue
        positions[tk] = {
            "entry_idx": i, "exit_idx": i + HOLD,
            "shares": POSITION_EUR / p, "buy_price": p, "buy_date": sedute[i].strftime("%Y-%m-%d"),
            "driver": driver, "delta": delta,
        }

    # scarico anche gli OPEN dei giorni d'USCITA (si vende all'apertura della seduta exit_idx)
    exit_need = [(tk, sedute[pos["exit_idx"]].strftime("%Y-%m-%d"))
                 for tk, pos in positions.items() if pos["exit_idx"] < len(sedute)]
    if exit_need:
        opens = price_cache.ensure_opens(exit_need)

    # benchmark per la normalizzazione
    bser = price_cache.series(cache, BENCHMARK)
    b0 = None

    # history giorno per giorno dal START: valore = posizioni APERTE + CUSCINETTO (cash).
    # CUSCINETTO: le uscite NON ritirano il capitale fuori dal portafoglio, lo parcheggiano in
    # `cash`; i nuovi ingressi pescano PRIMA dal cash e versano capitale fresco solo per lo
    # scoperto. Cosi' il realizzato finanzia i prossimi eventi invece di uscire: meno capitale
    # fresco impiegato, e il cash parcheggiato (quando si vende piu' di quanto si compra) abbassa
    # il rischio. Stesso modello dei ribilanciati (rebuild_rebal).
    start_i = date_idx.get(START, 0)
    history = []
    realized_cum = 0.0        # profit REALIZZATO cumulato: dalle posizioni gia' CHIUSE
    cash = 0.0                # cuscinetto: capitale incassato dalle vendite, non ancora reimpiegato
    versato_cum = 0.0         # capitale FRESCO versato cumulato (somma dei flow positivi) = INVESTED
    for i in range(start_i, len(sedute)):
        d = sedute[i].strftime("%Y-%m-%d")
        # 1) USCITE (exit_idx==i): vendono all'open, il ricavato va nel CASH (non esce dal portafoglio)
        for tk, pos in positions.items():
            if pos["exit_idx"] == i:
                p = open_on(opens, tk, i) or px_on(tk, i - 1) or pos["buy_price"]
                exit_val = pos["shares"] * p
                cash += exit_val
                realized_cum += exit_val - POSITION_EUR   # utile/perdita incassato su questa uscita
        # 2) INGRESSI (entry_idx==i): pagano PRIMA dal cuscinetto, versano fresco solo lo scoperto.
        #    flow = capitale FRESCO netto versato oggi (serve al REAL e a INVESTED).
        flow = 0.0
        for tk, pos in positions.items():
            if pos["entry_idx"] == i:
                coperto = min(cash, POSITION_EUR)
                cash -= coperto
                flow += POSITION_EUR - coperto
        versato_cum += flow

        aperte = [(tk, pos) for tk, pos in positions.items()
                  if pos["entry_idx"] <= i < pos["exit_idx"]]
        holds, val = [], cash          # il cash fa parte del valore del portafoglio
        for tk, pos in aperte:
            p = px_on(tk, i) or pos["buy_price"]
            v = pos["shares"] * p
            val += v
            holds.append({"ticker": tk, "shares": round(pos["shares"], 6),
                          "price": round(p, 4), "buy_price": round(pos["buy_price"], 4)})

        bp = bser[bser.index <= sedute[i]]
        bp = float(bp.iloc[-1]) if len(bp) else None
        if b0 is None and bp is not None:
            b0 = bp
        point = {"date": d, "value": round(val, 2), # INVESTED = capitale nelle POSIZIONI APERTE ora (EUR2000 x n. aperte), distinto dal
                 # CASH (cuscinetto). VALUE = posizioni + cash. VALUE - INVESTED - CASH = utile non
                 # realizzato sulle aperte; + REALIZED = profit totale.
                 "invested": round(POSITION_EUR * len(aperte), 2),
                 # REALIZED = profit incassato cumulato dalle posizioni gia' chiuse (valore d'uscita
                 # - costo). Con VALUE-INVESTED (non realizzato) ricompone il profit totale.
                 "realized": round(realized_cum, 2),
                 "cash": round(cash, 2),
                 "holdings": sorted(holds, key=lambda x: -x["shares"] * x["price"]),
                 "bench": round(bp, 4) if bp else None, "bench_ticker": BENCHMARK}
        if flow:
            point["flow"] = round(flow, 2)
        history.append(point)

    # posizioni ANCORA aperte oggi (per la tabella holdings dell'export)
    last_i = len(sedute) - 1
    pos_out = {}
    for tk, pos in positions.items():
        if pos["entry_idx"] <= last_i < pos["exit_idx"]:
            pos_out[tk] = {"shares": pos["shares"], "buy_price": pos["buy_price"],
                           "buy_date": pos["buy_date"],
                           "last_price": px_on(tk, last_i) or pos["buy_price"]}

    return {"capital0": CAPITAL0, "cash": round(cash, 2), "positions": pos_out,
            "history": history,
            "_last_val": history[-1]["value"] if history else 0.0,
            "last_rebalance": None}


def main():
    st = build_state()
    path = data(f"portfolio_state_{PID}.json")
    with open(path, "w") as f:
        json.dump(st, f, indent=2)
    n_open = len(st["positions"])
    perf = real_pct(st) or 0.0
    print(f"[{PID}] stato ricostruito: {len(st['history'])} sedute, {n_open} posizioni aperte, "
          f"rendimento {perf:+.2f}% (REAL)")


if __name__ == "__main__":
    main()
