"""
prices_long.py — Prezzi MENSILI rettificati (split e dividendi) dal 2009 per i titoli dell'archivio dei bilanci
(15/12/2026, punto 6 dei criteri del business): il price cache giornaliero copre ~6 anni, il criterio 6 (valore creato
per dollaro trattenuto) vuole 10 esercizi e la verifica dei criteri sui rendimenti a 3-5 anni vuole i prezzi di allora.

File: data/history/prices_monthly.csv.gz (righe = fine mese, colonne = ticker), ~1 MB.
I prezzi rettificati cambiano all'indietro a ogni dividendo: niente aggiunte incrementali, si riscarica tutto (un solo
download a blocchi, ~1 minuto) quando l'ultimo mese nel file e' di oltre 35 giorni fa o manca un titolo dell'archivio
(non dalla data del file: su GitHub ogni giro parte da un clone, la data sarebbe sempre oggi). Serve solo la parte
prima del price cache, che si riscala alla giunzione: un mese di ritardo non cambia nulla.

Uso:  python -m src.collect.prices_long [--force]
      long_series(daily, monthly, tk) -> serie unica: mensile prima del price cache, giornaliera dopo
"""
import os
import sys
import time

import pandas as pd

from src.paths import data

OUT = data("history/prices_monthly.csv.gz")
START = "2009-01-01"
MAX_AGE_DAYS = 35
BATCH = 100


def _download(tickers: list) -> pd.DataFrame:
    import yfinance as yf
    parts = []
    for i in range(0, len(tickers), BATCH):
        chunk = tickers[i:i + BATCH]
        for attempt in range(3):
            try:
                px = yf.download(chunk, start=START, interval="1d", auto_adjust=True, progress=False, threads=True)
                break
            except Exception as e:
                print(f"  prices_long: blocco {i} tentativo {attempt + 1} fallito: {e}")
                time.sleep(5)
        else:
            continue
        if px is None or not len(px):
            continue
        px = px["Close"] if isinstance(px.columns, pd.MultiIndex) else px[["Close"]].rename(columns={"Close": chunk[0]})
        px.index = pd.to_datetime(px.index).tz_localize(None)
        # fine mese dai giornalieri (l'intervallo "1mo" di yahoo mette la data al primo del mese)
        parts.append(px.resample("ME").last())
    return pd.concat(parts, axis=1).dropna(how="all") if parts else pd.DataFrame()


def _download_all(tickers: list) -> pd.DataFrame:
    m = _download(tickers)
    miss = [t for t in tickers if t not in m.columns or m[t].isna().all()]
    if miss:                                   # yahoo a volte salta qualche titolo nei blocchi: secondo giro
        time.sleep(3)
        r = _download(miss)
        r = r[[t for t in r.columns if r[t].notna().any()]]
        m = pd.concat([m.drop(columns=[t for t in r.columns if t in m.columns]), r], axis=1)
    return m.dropna(how="all")


def tickers() -> list:
    d = data("fundamentals_pit")
    return sorted(n.split(".")[0] for n in os.listdir(d) if n.endswith(".csv.gz"))


def load() -> pd.DataFrame:
    if not os.path.exists(OUT):
        return pd.DataFrame()
    return pd.read_csv(OUT, index_col=0, parse_dates=True)


def update(force: bool = False) -> pd.DataFrame:
    tk = tickers()
    if not force and os.path.exists(OUT):
        old = load()
        if len(old) and (pd.Timestamp.today() - old.index[-1]).days <= MAX_AGE_DAYS and set(tk) <= set(old.columns):
            return old
    t0 = time.time()
    m = _download_all(tk)
    if not len(m):
        print("  prices_long: download vuoto, tengo il file precedente")
        return load()
    old = load()
    lost = [t for t in old.columns if t not in m.columns]           # titoli che yahoo non da' piu': tengo i vecchi
    if lost:
        m = pd.concat([m, old[lost]], axis=1)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    m.round(4).to_csv(OUT, compression="gzip")
    print(f"prices_monthly: {m.shape[1]} titoli, {m.index[0].date()} -> {m.index[-1].date()}, "
          f"{os.path.getsize(OUT) / 1e6:.1f} MB, {time.time() - t0:.0f}s")
    return m


def long_series(daily: pd.Series | None, monthly: pd.Series | None) -> pd.Series | None:
    """Mensile prima dell'inizio del price cache (riscalato sul giornaliero nel mese di giunzione), poi giornaliero."""
    daily = daily.dropna() if daily is not None else None
    monthly = monthly.dropna() if monthly is not None else None
    if monthly is None or not len(monthly):
        return daily
    if daily is None or not len(daily):
        return monthly
    first = daily.index[0]
    head = monthly[monthly.index < first]
    if not len(head):
        return daily
    # giunzione: chiusura dell'ultimo giorno del primo mese nel cache contro il mensile di quel mese (i due download
    # sono rettificati in giorni diversi, i dividendi staccati in mezzo cambiano la scala)
    me_end = first + pd.offsets.MonthEnd(0)
    mv = monthly.get(me_end)
    k = 1.0
    if mv is not None and mv > 0:
        k = float(daily[daily.index <= me_end].iloc[-1]) / float(mv)
    return pd.concat([head * k, daily])


if __name__ == "__main__":
    update(force="--force" in sys.argv)
