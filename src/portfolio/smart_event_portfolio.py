"""
smart_event_portfolio.py — Portafoglio SMART MONEY in modalita' EVENT-DRIVEN (forward test).

Variante dello smartmoney (che ribilancia mensile su top-5): qui il titolo entra appena il
segnale smart money e' presente ed esce appena svanisce, senza aspettare il ribilancio di
calendario. L'analisi (1 mese, indicativa) ha mostrato che per lo smart money il TIMING conta:
entrare/uscire sul segnale ha reso molto piu' del ribilancio mensile (+15% vs ~+1% alpha) —
i segnali smart money arrivano e scadono in momenti precisi, e coglierli subito fa la differenza.

  REGOLE dal 12/11 (versione "B", scelta con l'utente; unico portafoglio smart live):
  ENTRATA: il titolo passa smart_bonus>=7 AND value_p>=30 AND upside_p>=30 AND e' in STORNO (rendimento
           dell'ultimo mese, DIP_DAYS sedute, <= 0) per >=2 SEDUTE CONSECUTIVE (conferma anti-lampo), e oggi
           e' fra i primi TOP_N per score_100 di quella lista. Si compra solo se non gia' detenuto.
  TENERE:  finche' resta il segnale smart (smart_bonus>=7): storno, value e upside servono solo per entrare
           (se l'uscita segue lo storno si vende proprio al rimbalzo: prova -6.9%).
  USCITA:  smart_bonus<7 per >=2 SEDUTE CONSECUTIVE (assenza confermata).
  Prove sul forward test 1/9-11/11 (SMART DIP mensile +9.5%): questa +-0.5% (vol 13%, DD -4%, 7.4 titoli
  medi, max 10); comprare tutti senza top 5 -4.3%; con tetto di 5 titoli +3.1%; uscire a fine storno -6.9%;
  la vecchia regola (smart>=7 + value>=30 + upside>=30, entra/esce sul filtro) +0.2%. No look-ahead: il
  ranking di un giorno e' noto a mercato chiuso; si esegue all'open della seduta dopo.
  PESO:    equal-weight fisso POSITION_EUR, posizioni ILLIMITATE (il top 5 limita gli ingressi, non le posizioni).

Forward test dal 2026-09-01, formato stato identico agli altri -> export e frontend lo mostrano
uguale. Ricostruito da zero a ogni run dal ranking_history (idempotente): lo stato E' funzione
pura dello storico dei profili, non append-only.

Uso:  python -m src.portfolio.smart_event_portfolio
"""
import json
import os

import pandas as pd

from src.paths import data
from src.rank import price_cache
from src.portfolio.perf import real_pct

PID = "smartevent"
BENCHMARK = "SPY"
START = "2026-09-01"
POSITION_EUR = 2000.0
CAPITAL0 = 10000.0

SMART_MIN = 7       # smart_bonus >= 7 (segnale forte: doppio o politico ammesso)
# 12/11 (deciso con l'utente, stessi filtri di SMART MONEY TOP 5): value_p >= 30 + upside_p >= 30. Prima
# value >= 50 + growth >= 50 (GARP): REAL -1.7% -> +0.2% sul forward test, 7 titoli medi invece di 6.4.
VALUE_MIN = 30      # value_p >= 30 (non caro)
UPSIDE_MIN = 30     # upside_p >= 30 (spazio fino al target degli analisti)
DIP_DAYS = 21       # storno: chiusura di oggi <= chiusura di 21 sedute fa (come SMART DIP)
TOP_N = 5           # si compra solo se fra i primi 5 per score_100 dei titoli che passano l'ingresso

HISTORY = data("ranking_history.csv")


def _passa(row) -> bool:
    return (row["smart_bonus"] >= SMART_MIN
            and row["value_p"] >= VALUE_MIN and row["upside_p"] >= UPSIDE_MIN)


def _sets(cache) -> tuple:
    """Dal ranking_history: (hold, entry, top) per data.
    hold[d]  = titoli col segnale smart (smart_bonus >= SMART_MIN): si tengono finche' ci restano;
    entry[d] = titoli che passano l'ingresso (smart + value + upside + storno di DIP_DAYS sedute);
    top[d]   = i primi TOP_N di entry[d] per score_100 (gli unici che si possono comprare quel giorno)."""
    if not os.path.exists(HISTORY):
        return {}, {}, {}
    rh = pd.read_csv(HISTORY)
    rh["date"] = pd.to_datetime(rh["date"]).dt.strftime("%Y-%m-%d")
    didx = {d.strftime("%Y-%m-%d"): i for i, d in enumerate(cache.index)}

    def in_storno(tk, i):
        if i is None or i < DIP_DAYS or tk not in cache.columns:
            return False
        col = cache.columns.get_loc(tk)
        a, b = cache.iat[i - DIP_DAYS, col], cache.iat[i, col]
        return bool(pd.notna(a) and pd.notna(b) and a > 0 and b <= a)

    hold, entry, top = {}, {}, {}
    for d, sub in rh.groupby("date"):
        sm = sub[sub["smart_bonus"] >= SMART_MIN]
        hold[d] = set(sm["ticker"])
        i = didx.get(d)
        ok = [(r["score_100"], r["ticker"]) for _, r in sm.iterrows()
              if _passa(r) and in_storno(r["ticker"], i)]
        entry[d] = {t for _, t in ok}
        top[d] = {t for _, t in sorted(ok, key=lambda x: -x[0])[:TOP_N]}
    return hold, entry, top


def build_state() -> dict:
    cache = price_cache.load()
    if not len(cache):
        raise RuntimeError("price cache vuoto: rigenera il cache prima di costruire il portfolio")
    date_idx = {d.strftime("%Y-%m-%d"): i for i, d in enumerate(cache.index)}
    bser = price_cache.series(cache, BENCHMARK)

    def px(tk, d):
        """CHIUSURA di tk alla data d (valorizzazione)."""
        s = cache[tk].dropna() if tk in cache.columns else None
        if s is None:
            return None
        s = s[s.index <= pd.Timestamp(d)]
        return float(s.iloc[-1]) if len(s) else None

    def open_at(opens, tk, d):
        """APERTURA di tk alla data d (esecuzione all'open della seduta DOPO il segnale).
        Fallback alla chiusura se l'open manca."""
        o = price_cache.open_price(opens, tk, d)
        return o if o is not None else px(tk, d)

    qbd, entry, top = _sets(cache)     # qbd = tenuta/uscita (segnale smart); entry/top = ingresso
    # Le sedute su cui iterare sono quelle del PRICE CACHE da START (come gli altri portafogli),
    # NON solo le date del ranking_history: cosi' il forward test parte dal 2026-09-01 anche se i
    # segnali (ranking storicizzato) iniziano il 02 -> il benchmark SPY e' ancorato allo stesso
    # giorno degli altri portafogli (altrimenti smart event mostrava SPY +1.8% vs +2.3% per aver
    # iniziato un giorno dopo). Nei giorni prima del primo segnale il portafoglio e' vuoto.
    date = [d.strftime("%Y-%m-%d") for d in cache.index
            if d.strftime("%Y-%m-%d") >= START]

    # CONFERMA (anti-lampo): un titolo entra solo se passa il filtro per >=2 sedute consecutive.
    # Un segnale che appare per UNA sola seduta e sparisce (es. il 03/09, smart_bonus salito a 7
    # e sceso a 6 il giorno dopo per molti titoli) e' rumore, non un vero ingresso: comprarlo e
    # rivenderlo subito aggiunge trade senza segnale. Quindi "attivo" = passa il filtro OGGI E lo
    # passava anche IERI. Ritarda l'ingresso di 1 seduta, ma solo su segnali confermati.
    # SIMMETRIA sull'uscita: un titolo esce solo se il segnale manca per >=2 SEDUTE CONSECUTIVE
    # (NON passa oggi E non passava ieri). Cosi' un calo momentaneo di 1 giorno (es. GOOG col
    # momentum che oscilla intorno a 80) non fa vendere-e-ricomprare: si esce solo su assenza
    # confermata. Entrata = passa oggi E ieri ; Uscita = assente oggi E ieri.
    # Dal 12/11 l'ingresso usa la lista d'ingresso (entry, con lo storno) e i primi TOP_N di oggi; la tenuta
    # e l'uscita usano solo il segnale smart (qbd).
    entra_ok = {}
    for k, d in enumerate(date):
        ieri = entry.get(date[k - 1], set()) if k > 0 else set()
        entra_ok[d] = top.get(d, set()) & ieri       # fra i primi 5 oggi E in lista anche ieri -> ENTRA

    # scarico gli OPEN: si ESEGUE all'apertura della seduta DOPO il segnale (open X+1). Per ogni
    # giorno-segnale d conosco i candidati-ingresso (entra_ok[d]); per le uscite non lo so in
    # anticipo (dipende dalle posizioni aperte), quindi scarico gli open per TUTTI i (candidato,
    # giorno dopo) e per i titoli del ranking (possibili uscite) alla seduta dopo.
    open_need = []
    for k, d in enumerate(date[:-1]):
        nxt = date[k + 1]
        for tk in entra_ok[d] | qbd.get(d, set()):   # candidati ingresso + presenti (per uscite)
            open_need.append((tk, nxt))
    opens = price_cache.ensure_opens(sorted(set(open_need))) if open_need else price_cache.load_opens()

    # posizioni: {ticker: {shares, buy_price, buy_date}}. flow = + entrate, - uscite (REAL).
    # ESECUZIONE RITARDATA: la decisione (entra/esci) e' presa a chiusura della seduta d, ma si
    # esegue all'APERTURA della seduta SUCCESSIVA. Quindi a ogni iterazione k eseguo prima le
    # entrate/uscite DECISE alla seduta k-1, all'open di oggi (date[k]).
    # CUSCINETTO: le uscite parcheggiano il ricavato in `cash`; i nuovi ingressi pagano PRIMA dal
    # cash e versano fresco solo lo scoperto. Senza, ogni uscita ritira capitale e ogni ingresso ne
    # versa di nuovo: alla lunga il beta esce DEFORMATO (capitale mai davvero esposto). Le USCITE
    # vanno eseguite PRIMA degli ingressi (riempiono il cash che gli ingressi poi consumano).
    positions = {}
    b0 = None
    history = []
    realized_cum = 0.0        # profit REALIZZATO cumulato dalle posizioni gia' chiuse
    cash = 0.0                # cuscinetto: ricavato delle vendite non ancora reimpiegato
    versato_cum = 0.0         # capitale FRESCO versato cumulato = INVESTED
    pend_entry, pend_exit = set(), set()      # decisi ieri, da eseguire all'open di oggi
    for k, d in enumerate(date):
        if d not in date_idx or d < START:
            continue
        oggi = qbd.get(d, set())
        ieri = qbd.get(date[k - 1], set()) if k > 0 else set()
        flow = 0.0
        # 1. ESEGUO all'OPEN di oggi le decisioni prese IERI (open X+1). USCITE PRIMA (riempiono il
        #    cuscinetto), poi INGRESSI (pagano dal cuscinetto, fresco solo lo scoperto).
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
        versato_cum += flow
        # 2. DECIDO oggi (a chiusura) cosa eseguire domani all'open
        pend_entry = {tk for tk in entra_ok[d] if tk not in positions}
        pend_exit = {tk for tk in positions if tk not in oggi and tk not in ieri}

        holds, val = [], cash          # il cash fa parte del valore del portafoglio
        for tk, pos in positions.items():
            p = px(tk, d) or pos["buy_price"]
            val += pos["shares"] * p
            holds.append({"ticker": tk, "shares": round(pos["shares"], 6),
                          "price": round(p, 4), "buy_price": round(pos["buy_price"], 4)})

        bp = bser[bser.index <= pd.Timestamp(d)]
        bp = float(bp.iloc[-1]) if len(bp) else None
        if b0 is None and bp is not None:
            b0 = bp
        # INVESTED = capitale nelle POSIZIONI APERTE ora (EUR2000 x n. aperte; positions e' gia'
        # dinamico), distinto dal CASH (cuscinetto). VALUE = posizioni + cash.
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

    return {"capital0": CAPITAL0, "cash": round(cash, 2), "positions": pos_out,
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
