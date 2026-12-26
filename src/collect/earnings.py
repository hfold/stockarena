"""
earnings.py — Date delle trimestrali (passate e prossima) per ogni titolo dell'S&P 500.

Servono a due cose:
  1. sul GRAFICO, marcare quando sono uscite: sono l'evento che ricalcola value, quality e
     growth. Un salto di score senza spiegazione apparente spesso e' semplicemente una
     trimestrale (HPE e CSCO il 2026-09-03: prezzo fermo, fondamentali rifatti).
  2. in HOME, dire QUANDO E' LA PROSSIMA: un titolo che riporta domani puo' cambiare profilo
     da un giorno all'altro, e vale la pena saperlo prima di guardarne il ranking.

Fonte: yfinance `earnings_dates` — 25 righe per ticker, passate + quella annunciata. NON
EDGAR: li' il 10-Q arriva DOPO l'annuncio (a volte giorni), mentre il prezzo si muove il
giorno dell'annuncio. La data che conta e' quella.

Cache in data/earnings_dates.csv: le date passate sono immutabili, la prossima si sposta di
rado. Refresh settimanale, non giornaliero.

Uso:  python -m src.collect.earnings            # stato del cache
      python -m src.collect.earnings --refresh  # riscarica (505 ticker, ~3 min)
"""
import os
import time
from concurrent.futures import ThreadPoolExecutor

import pandas as pd
import yfinance as yf

from src.paths import data

CACHE = data("earnings_dates.csv")
CONSTITUENTS = data("sp500_constituents.csv")
MAX_AGE_DAYS = 1          # refresh giornaliero (il cron gira ogni sera dopo chiusura mercato)
WORKERS = 10


def load() -> pd.DataFrame:
    """Cache completo: colonne ticker, date, kind ('past' | 'next')."""
    if not os.path.exists(CACHE):
        return pd.DataFrame(columns=["ticker", "date", "kind"])
    d = pd.read_csv(CACHE)
    d["date"] = pd.to_datetime(d["date"], errors="coerce")
    return d.dropna(subset=["date"])


def _classify(d: pd.DataFrame) -> pd.DataFrame:
    """Riclassifica in memoria: 'next' con data <= oggi diventa 'past'.
    Il file su disco non viene toccato — viene corretto al prossimo refresh settimanale."""
    today = pd.Timestamp.today().normalize()
    mask = (d["kind"] == "next") & (d["date"] <= today)
    if mask.any():
        d = d.copy()
        d.loc[mask, "kind"] = "past"
    return d


NEXT_EARLY_DAYS = 10          # un 8-K 2.02 fino a 10 giorni prima della data attesa = trimestrale anticipata


def next_dates() -> dict:
    """{ticker: 'YYYY-MM-DD'} della PROSSIMA trimestrale annunciata."""
    d = _classify(load())
    if not len(d):
        return {}
    nxt = d[d["kind"] == "next"]
    out = {r["ticker"]: r["date"].strftime("%Y-%m-%d") for _, r in nxt.iterrows()}
    # RISULTATI GIA' USCITI in anticipo: se c'e' un 8-K 2.02 nei NEXT_EARLY_DAYS giorni prima della data
    # attesa, la trimestrale c'e' gia' stata e il badge REPORTING SOON non ha piu' senso (BE: attesa il
    # 27/10, uscita il 22). Solo a ridosso della data: un 2.02 settimane prima non e' la trimestrale
    # (TSLA lo usa per le consegne, 19 giorni prima).
    try:
        from src.collect import filings
        res = filings.results_dates(strict=True)
    except Exception:
        res = {}
    today = pd.Timestamp.today().normalize()
    for tk, nd in list(out.items()):
        lo = (pd.Timestamp(nd) - pd.Timedelta(days=NEXT_EARLY_DAYS)).strftime("%Y-%m-%d")
        if any(lo <= x <= nd and pd.Timestamp(x) <= today for x in res.get(tk, [])):
            del out[tk]
    return out


def past_dates() -> dict:
    """{ticker: [date...]} delle trimestrali gia' uscite (badge REP, big movers, POST EARNING, grafico).
    Dal periodo coperto dall'archivio dei depositi (src.collect.filings) la data e' quella VERA dell'8-K
    item 2.02, il deposito ufficiale dei risultati: il calendario sbaglia (ITW segnata al 23/10, uscita il
    27; UHS al 26, non ancora uscita) e considerava gia' uscite le trimestrali con la data di OGGI.
    Prima dell'archivio restano le date del calendario. Le date FUTURE (next_dates) restano dal calendario:
    e' l'unica fonte sul futuro."""
    d = _classify(load())
    cal = {} if not len(d) else {tk: sorted(g["date"].dt.strftime("%Y-%m-%d"))
                                 for tk, g in d[d["kind"] == "past"].groupby("ticker")}
    try:
        from src.collect import filings
        res, start = filings.results_dates(), filings.coverage_start()
    except Exception:
        res, start = {}, None
    if not res or not start:
        return cal
    out = {}
    for tk in set(cal) | set(res):
        ds = [x for x in cal.get(tk, []) if x < start] + [x for x in res.get(tk, []) if x >= start]
        if ds:
            out[tk] = sorted(ds)
    return out


def _fetch(tk: str) -> list:
    t = yf.Ticker(tk)
    try:
        e = t.earnings_dates
    except Exception:
        e = None
    if e is None or not len(e):
        # ~68 ticker su 503 non hanno earnings_dates (DIS, TMO, TJX...), ma il `calendar`
        # espone comunque la PROSSIMA data. Meglio avere solo quella che niente: e' il dato
        # che serve in home, e i marker storici semplicemente non ci saranno per loro.
        try:
            cal = t.calendar or {}
            ed = cal.get("Earnings Date")
            if ed:
                d0 = ed[0] if isinstance(ed, (list, tuple)) else ed
                return [{"ticker": tk, "date": pd.Timestamp(d0).strftime("%Y-%m-%d"),
                         "kind": "next"}]
        except Exception:
            pass
        return []
    now = pd.Timestamp.now(tz=e.index.tz) if e.index.tz else pd.Timestamp.now()
    out = []
    for ts in e.index:
        # 'next' solo la PRIMA futura: yfinance a volte ne elenca piu' d'una stimata, e le
        # stime oltre la prossima non sono affidabili
        out.append({"ticker": tk, "date": ts.strftime("%Y-%m-%d"),
                    "kind": "next" if ts > now else "past"})
    fut = [o for o in out if o["kind"] == "next"]
    if len(fut) > 1:
        keep = min(fut, key=lambda o: o["date"])
        for o in out:
            if o["kind"] == "next" and o is not keep and o["date"] != keep["date"]:
                o["kind"] = "estimate"
    return [o for o in out if o["kind"] in ("past", "next")]


def refresh(tickers=None, verbose=True) -> int:
    if tickers is None:
        cons = pd.read_csv(CONSTITUENTS)
        col = "Symbol" if "Symbol" in cons.columns else cons.columns[0]
        tickers = [str(t).replace(".", "-") for t in cons[col]]
    t0 = time.time()
    rows = []
    with ThreadPoolExecutor(max_workers=WORKERS) as ex:
        for i, res in enumerate(ex.map(_fetch, tickers), 1):
            rows.extend(res)
            if verbose and i % 100 == 0:
                print(f"  earnings: {i}/{len(tickers)} ({time.time()-t0:.0f}s)", flush=True)
    if not rows:
        if verbose:
            print("  earnings: nessuna data scaricata (yfinance non risponde?)")
        return 0
    df = pd.DataFrame(rows).drop_duplicates(subset=["ticker", "date"]).sort_values(
        ["ticker", "date"])
    df.to_csv(CACHE, index=False)
    # STORICO (04/12): il file si riscrive; le date ATTESE che cambiano e le passate che Yahoo smette di dare
    # restano in data/history/earnings_seen.csv
    try:
        from src.collect import input_history
        input_history.log_earnings(df)
    except Exception as e:
        print(f"  [WARN] registro date dei risultati non aggiornato ({e})")
    if verbose:
        n_next = (df["kind"] == "next").sum()
        print(f"  earnings: {len(df)} date per {df['ticker'].nunique()} ticker "
              f"({n_next} con la prossima) in {time.time()-t0:.0f}s")
    return len(df)


def is_stale() -> bool:
    """True se il cache manca o e' piu' vecchio di MAX_AGE_DAYS."""
    if not os.path.exists(CACHE):
        return True
    age = (time.time() - os.path.getmtime(CACHE)) / 86400
    return age > MAX_AGE_DAYS


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--refresh", action="store_true", help="riscarica da yfinance")
    a = ap.parse_args()
    if a.refresh:
        refresh()
    else:
        d = load()
        if not len(d):
            print("Cache vuoto. Lancia: python -m src.collect.earnings --refresh")
        else:
            nx = next_dates()
            print(f"earnings_dates.csv: {len(d)} date, {d['ticker'].nunique()} ticker")
            print(f"  con prossima annunciata: {len(nx)}")
            print(f"  cache {'DA RINFRESCARE' if is_stale() else 'fresco'}")
            imminenti = sorted(nx.items(), key=lambda x: x[1])[:10]
            print("\n  prossime trimestrali in arrivo:")
            for tk, dt in imminenti:
                gg = (pd.Timestamp(dt) - pd.Timestamp.today().normalize()).days
                print(f"    {dt}  {tk:6} fra {gg} giorni")
