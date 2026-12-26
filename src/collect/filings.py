"""
filings.py — Archivio dei DEPOSITI EDGAR delle societa' S&P 500: 8-K (con gli item) e 10-Q / 10-K.

Serve a tre flag con fonti diverse (deciso con l'utente, 2026-10-27):
  REPORTING SOON  risultati ATTESI nei prossimi giorni -> calendario Yahoo (earnings.next_dates): e'
                  l'unica fonte sul futuro, a volte sbaglia la data
  JUST REPORTED   risultati USCITI -> 8-K item 2.02 ("Results of Operations"), depositato il giorno del
                  comunicato (12 casi su 12 verificati). Ufficiale, a posteriori. results_dates()
  FILED           bilancio DEPOSITATO -> 10-Q / 10-K: e' li' che si aggiornano i fondamentali dei fattori
                  (giorni o settimane dopo il comunicato: CPRT 19 giorni). filed_dates()

Fonti:
  backfill()  una volta: elenco depositi di ogni societa' (data.sec.gov/submissions), dal BACKFILL_SINCE
  update()    ogni giorno: le societa' S&P con depositi negli ultimi UPDATE_DAYS giorni lavorativi
              (indice giornaliero EDGAR, completo) -> rilette dall'elenco depositi (item e ora)

File: data/filings_edgar.csv  ticker, cik, form, items, accepted (UTC), date (data di New York), accession

Uso:  python -m src.collect.filings --backfill     # prima volta
      python -m src.collect.filings                # aggiornamento giornaliero
"""
import argparse
import json
import os
import re
import time

import pandas as pd

from src.paths import data
from src.collect import context_collector as cc
from src.collect import edgar_index

HISTORY = data("filings_edgar.csv")
FORMS = {"8-K", "10-Q", "10-K"}
BACKFILL_SINCE = "2026-06-01"
UPDATE_DAYS = 3               # giorni lavorativi riletti ogni giorno (recupera un run saltato)
COLS = ["ticker", "cik", "form", "items", "accepted", "date", "accession"]


def _by_cik() -> dict:
    cons = cc._constituents()
    out = {}
    for _, r in cons.iterrows():
        out.setdefault(int(r["CIK"]), []).append(r["ticker"])
    return out


def _company_filings(cik: int, tickers: list, since: str) -> list:
    """Depositi 8-K / 10-Q / 10-K della societa' dall'elenco EDGAR (data.sec.gov/submissions)."""
    j = json.loads(cc._get(f"https://data.sec.gov/submissions/CIK{cik:010d}.json", ua=cc.UA_EDGAR))
    r = j.get("filings", {}).get("recent", {})
    out = []
    for form, fdate, acc, items, accepted in zip(r.get("form", []), r.get("filingDate", []),
                                                r.get("accessionNumber", []), r.get("items", []),
                                                r.get("acceptanceDateTime", [])):
        if form not in FORMS or fdate < since:
            continue
        # acceptanceDateTime e' in UTC ("2026-10-26T20:01:58.000Z"); la data e' quella di New York
        ts = pd.Timestamp(accepted) if accepted else pd.Timestamp(fdate)
        ts = ts.tz_localize("UTC") if ts.tzinfo is None else ts.tz_convert("UTC")
        for tk in tickers:
            out.append({"ticker": tk, "cik": cik, "form": form,
                        "items": ",".join(sorted(set(str(items).split(",")) - {""})) or None,
                        "accepted": ts.strftime("%Y-%m-%dT%H:%M:%SZ"),
                        "date": ts.tz_convert("America/New_York").strftime("%Y-%m-%d"), "accession": acc})
    return out


def load() -> pd.DataFrame:
    if not os.path.exists(HISTORY):
        return pd.DataFrame(columns=COLS)
    return pd.read_csv(HISTORY)


def _save(rows: list) -> int:
    new = pd.DataFrame(rows, columns=COLS)
    old = load()
    allr = pd.concat([old, new], ignore_index=True).drop_duplicates(["ticker", "accession"], keep="last")
    allr.sort_values(["date", "ticker"]).to_csv(HISTORY, index=False)
    return len(allr) - len(old)


def backfill(since: str = BACKFILL_SINCE) -> int:
    rows, by_cik = [], _by_cik()
    for k, (cik, tks) in enumerate(by_cik.items()):
        try:
            rows += _company_filings(cik, tks, since)
        except Exception as e:
            print(f"  filings {tks}: saltato ({e})")
        time.sleep(0.12)                 # EDGAR: massimo 10 richieste al secondo
        if k % 100 == 99:
            print(f"  filings: {k + 1}/{len(by_cik)} societa'")
    n = _save(rows)
    print(f"  filings: backfill dal {since}, {len(rows)} depositi letti, {n} nuovi in archivio")
    return n


def update(days: int = UPDATE_DAYS) -> int:
    """Societa' S&P con depositi negli ultimi `days` giorni lavorativi (dall'indice giornaliero, completo)
    -> rilette dall'elenco depositi. Pochi titoli al giorno, anche in stagione."""
    by_cik = _by_cik()
    today = pd.Timestamp.now(tz="America/New_York").normalize().tz_localize(None)
    ciks = set()
    for d in pd.bdate_range(end=today, periods=days):
        idx = edgar_index.day_index(d, lambda u: cc._get(u, ua=cc.UA_EDGAR))   # 10/12: riserva sul trimestrale
        if idx is None:
            continue                          # indice del giorno non ancora pubblicato
        for line in idx.splitlines():
            m = re.match(r"(8-K|10-Q|10-K)\s+.+?\s+(\d{3,10})\s+\d{8}\s+edgar/", line)
            if m and int(m.group(2)) in by_cik:
                ciks.add(int(m.group(2)))
        time.sleep(0.12)
    since = (today - pd.offsets.BDay(days + 2)).strftime("%Y-%m-%d")
    rows = []
    for cik in sorted(ciks):
        try:
            rows += _company_filings(cik, by_cik[cik], since)
        except Exception as e:
            print(f"  filings {by_cik[cik]}: saltato ({e})")
        time.sleep(0.12)
    n = _save(rows)
    print(f"  filings: {len(ciks)} societa' con depositi negli ultimi {days} giorni, {n} depositi nuovi")
    return n


RESULTS_ONLY = {"2.02", "7.01", "9.01"}   # 8-K "di soli risultati": comunicato, presentazione, allegati


def results_dates(strict: bool = False) -> dict:
    """{ticker: [date (New York) degli 8-K con item 2.02]}: i giorni in cui sono usciti i risultati.
    strict=True: solo gli 8-K di SOLI risultati (item dentro RESULTS_ONLY). Un 2.02 insieme ad accordi o
    altri eventi puo' non essere la trimestrale (META 21/10: 1.01+2.02+8.01, trimestrale attesa il 28)."""
    f = load()
    f = f[(f["form"] == "8-K") & f["items"].astype(str).str.contains(r"\b2\.02\b")]
    if strict:
        f = f[[set(str(x).split(",")) <= RESULTS_ONLY for x in f["items"]]]
    return {tk: sorted(set(g["date"])) for tk, g in f.groupby("ticker")}


def filed_dates() -> dict:
    """{ticker: [date (New York) dei 10-Q / 10-K]}: i giorni in cui si sono aggiornati i fondamentali."""
    f = load()
    f = f[f["form"].isin(["10-Q", "10-K"])]
    return {tk: sorted(set(g["date"])) for tk, g in f.groupby("ticker")}


def coverage_start() -> str | None:
    """Prima data coperta dall'archivio (prima di questa le date vengono dal calendario)."""
    f = load()
    return None if not len(f) else BACKFILL_SINCE


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--backfill", action="store_true")
    a = ap.parse_args()
    backfill() if a.backfill else update()
