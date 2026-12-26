"""
export_movers.py — Genera web/movers.json per la sezione BIG MOVERS.

Cronologia dei titoli che hanno fatto un salto di score, con il profilo che l'ha causato.
E' un evento datato: quando ci sara' abbastanza storico si potra' misurare cosa succede DOPO
un big move (continua o fa reversal?), come per le altre sezioni smart money.
"""
import json
import os

import pandas as pd

from src.paths import web, WEB_DIR
from src.rank import big_movers, price_cache

OUT = web("movers.json")
MAX_EVENTS = None          # tutto lo storico (dal 18/12: il limite a 300, sulle due finestre insieme, tagliava la 1d al 09/11)
HORIZON = 90               # sedute di percorso per evento (filtro "effetto a N sedute" della pagina)


def _returns(cache, ticker: str, day: str) -> dict:
    """Rendimento FRUIBILE dal salto a oggi, e alpha vs SPY.
    Base = seduta SUCCESSIVA al balzo, non quella del balzo: il ranking del giorno `day` e'
    calcolato a mercato chiuso e diventa visibile solo il giorno dopo, quindi chi vede il
    segnale puo' agire al piu' presto alla chiusura successiva. Partire dal prezzo del giorno
    stesso (COO: -20% post-earning il 09-10/09) intascherebbe un movimento gia' avvenuto e non
    piu' catturabile -> falserebbe l'event study 'e' servito a qualcosa?'."""
    s = price_cache.series(cache, ticker)
    spy = price_cache.series(cache, "SPY")
    ts = pd.Timestamp(day)
    e = s[s.index > ts]        # dalla seduta SUCCESSIVA (segnale fruibile solo il giorno dopo)
    b = spy[spy.index > ts]
    if not len(e) or not len(b) or not len(s) or not len(spy):
        return {}
    ret = (float(s.iloc[-1]) / float(e.iloc[0]) - 1) * 100
    bret = (float(spy.iloc[-1]) / float(b.iloc[0]) - 1) * 100
    out = {"ret_since": round(ret, 1), "alpha_since": round(ret - bret, 1)}
    # PERCORSO per il filtro "orizzonte" della pagina: rendimento cumulato dalla stessa base dopo 1, 2, ...
    # HORIZON sedute (sulle sedute di SPY, buchi del titolo riempiti col prezzo precedente). L'alpha la
    # calcola la pagina con la serie di SPY comune (spy_path), cosi' il JSON porta un solo numero per seduta.
    px = s.reindex(b.index).ffill()
    if pd.notna(px.iloc[0]) and px.iloc[0] > 0:
        p = (px.iloc[1:HORIZON + 1] / float(px.iloc[0]) - 1) * 100
        out["base"] = b.index[0].strftime("%Y-%m-%d")
        out["path"] = [None if pd.isna(v) else round(float(v), 1) for v in p]
    return out


def _earning_map(cache) -> dict:
    """{ticker: [Timestamp, ...]} degli earning passati, per rilevare balzi earning-driven.
    La finestra e' in SEDUTE (come il balzo): un earning del 09/09 spiega un balzo 1d del 09/09
    o un balzo 5d che parte dal 04/09 (l'earning cade nella finestra). Usiamo il price cache
    per convertire la finestra da sedute a data-from."""
    try:
        from src.collect import earnings
        past = earnings.past_dates()
    except Exception:
        return {}
    sedute = list(cache.index)
    out = {}
    for tk, dates in past.items():
        out[tk] = [pd.Timestamp(d) for d in dates]
    return out


def main():
    mv = big_movers.load()
    cache = price_cache.load()
    earn_map = _earning_map(cache)
    try:
        from src.collect import filings
        filed_map = {tk: [pd.Timestamp(d) for d in ds] for tk, ds in filings.filed_dates().items()}
    except Exception:
        filed_map = {}
    sedute = list(cache.index)

    events = []
    if len(mv):
        mv = mv.sort_values("date", ascending=False)
        if MAX_EVENTS:
            mv = mv.head(MAX_EVENTS)
        for _, r in mv.iterrows():
            ev = {"date": r["date"], "window": r["window"], "ticker": r["ticker"],
                  "score_from": int(r["score_from"]), "score_to": int(r["score_to"]),
                  "delta": int(r["delta"]),
                  "rank_from": int(r["rank_from"]), "rank_to": int(r["rank_to"]),
                  "driver": r["driver"]}
            ev.update(_returns(cache, r["ticker"], r["date"]))
            # EARNING DRIVEN: earning caduto nella finestra del balzo.
            # 1d -> 2 sedute (il ricalcolo fondamentali avviene max il giorno dopo l'earning)
            # 5d -> WINDOW sedute (la finestra coincide con quella del mover)
            tk_earns = earn_map.get(r["ticker"], [])
            if tk_earns:
                day_ts = pd.Timestamp(r["date"])
                day_idx = next((i for i, d in enumerate(sedute) if d >= day_ts), None)
                lag = 2 if r["window"] == "1d" else big_movers.WINDOW
                if day_idx is not None and day_idx >= lag:
                    from_ts = sedute[day_idx - lag]
                    if any(from_ts <= e <= day_ts for e in tk_earns):
                        ev["earning_driven"] = True
            # FILED: bilancio (10-Q / 10-K) depositato nella finestra del balzo -> i fondamentali si sono
            # aggiornati: spiega i balzi dei fattori che arrivano DOPO i risultati (CPRT: 19 giorni dopo)
            tk_filed = filed_map.get(r["ticker"], [])
            if tk_filed:
                day_ts = pd.Timestamp(r["date"])
                day_idx = next((i for i, d in enumerate(sedute) if d >= day_ts), None)
                lag = 2 if r["window"] == "1d" else big_movers.WINDOW
                if day_idx is not None and day_idx >= lag:
                    from_ts = sedute[day_idx - lag]
                    if any(from_ts <= e <= day_ts for e in tk_filed):
                        ev["filed_driven"] = True
            events.append(ev)

    # SPY sulle sedute dalla prima base in poi: la pagina ne ricava l'alpha a N sedute di ogni percorso
    spy_path = {}
    bases = [e["base"] for e in events if e.get("base")]
    if bases:
        spy = price_cache.series(cache, "SPY")
        spy = spy[spy.index >= pd.Timestamp(min(bases))]
        spy_path = {"d": [d.strftime("%Y-%m-%d") for d in spy.index], "c": [round(float(v), 2) for v in spy]}

    os.makedirs(WEB_DIR, exist_ok=True)
    with open(OUT, "w") as f:
        json.dump({"updated": pd.Timestamp.today().strftime("%Y-%m-%d"),
                   "thresholds": {"1d": big_movers.MIN_1D, "5d": big_movers.MIN_5D},
                   "horizon": HORIZON, "spy_path": spy_path,
                   "n_events": len(events), "events": events},
                  f, separators=(",", ":"))
    print(f"Salvato {OUT}: {len(events)} eventi.")


if __name__ == "__main__":
    main()
