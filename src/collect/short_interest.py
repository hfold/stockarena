"""
short_interest.py — Scarica lo storico dello short interest da FINRA (bisettimanale, gratuito).

FINRA API: api.finra.org/data/group/otcMarket/name/consolidatedShortInterest. Per ogni titolo
la serie bisettimanale con: settlementDate, currentShortPositionQuantity (n. azioni shortate),
daysToCoverQuantity (short/volume medio = pressione), changePercent (variazione vs periodo prima).

Serve per l'analisi: la serie dello short interest e' correlata alla serie del PREZZO del titolo
stesso? (in anticipo/ritardo). yfinance dava solo lo snapshot corrente -> FINRA da' lo storico.

Uso:  python -m src.collect.short_interest --since 2025-01-01
Output: data/short_interest_hist.csv (ticker, date, short_qty, days_to_cover, change_pct).
"""
import argparse
import csv
import io
import json
import os
import ssl
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

import certifi
import pandas as pd

from src.paths import data, edgar_ua

CONSTITUENTS = data("sp500_constituents.csv")
OUT = data("short_interest_hist.csv")
URL = "https://api.finra.org/data/group/otcMarket/name/consolidatedShortInterest"
UA = edgar_ua()
_SSL = ssl.create_default_context(cafile=certifi.where())
MIN_INTERVAL = 0.15                     # ~6-7 req/s (gentile con FINRA)
_lock = threading.Lock()
_last = [0.0]


def _post(body: dict, retries: int = 3) -> bytes:
    for attempt in range(retries + 1):
        with _lock:
            wait = MIN_INTERVAL - (time.time() - _last[0])
            if wait > 0:
                time.sleep(wait)
            _last[0] = time.time()
        try:
            req = urllib.request.Request(URL, data=json.dumps(body).encode(),
                                         headers={"User-Agent": UA, "Content-Type": "application/json"})
            return urllib.request.urlopen(req, timeout=45, context=_SSL).read()
        except urllib.error.HTTPError as e:
            if e.code in (429, 503) and attempt < retries:
                time.sleep(2 ** attempt)
                continue
            if attempt == retries:
                raise
        except Exception:
            if attempt == retries:
                raise
            time.sleep(1.0)


def fetch_ticker(tk: str, since: str) -> list:
    """Storico short interest di un ticker da `since`. -> [{ticker,date,short_qty,days_to_cover,change_pct}]."""
    body = {"limit": 200,
            "compareFilters": [
                {"compareType": "EQUAL", "fieldName": "symbolCode", "fieldValue": tk},
                {"compareType": "GTE", "fieldName": "settlementDate", "fieldValue": since}]}
    try:
        txt = _post(body).decode("utf-8", "ignore")
    except Exception:
        return []
    out = []
    for r in csv.DictReader(io.StringIO(txt)):
        try:
            out.append({"ticker": tk, "date": r["settlementDate"],
                        "short_qty": int(r["currentShortPositionQuantity"]),
                        "days_to_cover": float(r["daysToCoverQuantity"] or 0),
                        "change_pct": float(r["changePercent"] or 0)})
        except (ValueError, KeyError):
            continue
    return out


PROBE = "AAPL"                          # titolo sempre presente: dice se FINRA ha pubblicato una data nuova


def new_date_published(last: str) -> bool:
    """FINRA ha una rilevazione dopo `last`? Una sola richiesta (27/12: prima ~500 richieste e ~75 s a ogni giro, ma
    le date nuove escono solo due volte al mese, ~8 giorni lavorativi dopo il 15 e la fine del mese). Se la
    richiesta fallisce si risponde True: meglio un aggiornamento in piu' che una data persa."""
    nxt = (pd.Timestamp(last) + pd.Timedelta(days=1)).strftime("%Y-%m-%d")
    body = {"limit": 5, "fields": ["settlementDate", "symbolCode"],
            "compareFilters": [{"compareType": "EQUAL", "fieldName": "symbolCode", "fieldValue": PROBE},
                               {"compareType": "GTE", "fieldName": "settlementDate", "fieldValue": nxt}]}
    try:
        return "settlementDate" in _post(body, retries=1).decode("utf-8", "ignore")
    except Exception:
        return True


def main(since: str, force: bool = False):
    if not force and os.path.exists(OUT):
        try:
            last = str(pd.read_csv(OUT, usecols=["date"])["date"].max())
        except Exception:
            last = ""
        if last and not new_date_published(last):
            print(f"Short interest: nessuna rilevazione FINRA dopo il {last}, storico invariato")
            return
    cons = pd.read_csv(CONSTITUENTS)
    tickers = cons["Symbol"].str.replace(".", "-", regex=False).tolist()
    t0 = time.time()
    rows, done = [], 0
    with ThreadPoolExecutor(max_workers=6) as ex:
        for res in ex.map(lambda tk: fetch_ticker(tk, since), tickers):
            rows.extend(res)
            done += 1
            if done % 50 == 0:
                print(f"  {done}/{len(tickers)} ({time.time()-t0:.0f}s, {len(rows)} righe)", flush=True)
    df = pd.DataFrame(rows)
    if len(df):
        # MERGE con lo storico esistente (l'aggiornamento incrementale non cancella la storia)
        if os.path.exists(OUT):
            df = pd.concat([pd.read_csv(OUT), df], ignore_index=True)
        df = df.drop_duplicates(subset=["ticker", "date"], keep="last").sort_values(["ticker", "date"])
        df.to_csv(OUT, index=False)
    print(f"\nStorico short interest: {len(df)} righe, {df['ticker'].nunique() if len(df) else 0} ticker "
          f"in {OUT} ({time.time()-t0:.0f}s)")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--since", default="2025-01-01", help="scarica da questa data (YYYY-MM-DD)")
    ap.add_argument("--force", action="store_true", help="scarica anche se FINRA non ha date nuove")
    args = ap.parse_args()
    main(args.since, args.force)
