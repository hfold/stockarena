"""
audit_events.py — Storico degli 8-K su REVISORI e BILANCI CORRETTI (14/12/2026, per il criterio 8 "Clean accounts"
della pagina titolo, src/rank/stock_criteria.py):
  item 4.01  cambio del revisore contabile
  item 4.02  i bilanci passati non sono piu' affidabili (correzione / restatement)

filings_edgar.csv ha gli 8-K con gli item solo da giugno 2026 (BACKFILL_SINCE di filings.py, serve alle date dei
risultati); qui un recupero UNA TANTUM degli anni prima dall'elenco depositi di ogni societa' (data.sec.gov/submissions:
la parte recente + le pagine piu' vecchie). Gli 8-K nuovi arrivano gia' in filings_edgar.csv col giro giornaliero:
stock_criteria legge i due file insieme.

File: data/audit_events.csv  (stesse colonne di filings_edgar.csv, solo 8-K con 4.01 o 4.02)
Uso:  python -m src.collect.audit_events            # recupero dal 2014
"""
import argparse
import json
import time

import pandas as pd

from src.paths import data
from src.collect import context_collector as cc
from src.collect import filings

OUT = data("audit_events.csv")
SINCE = "2014-01-01"
ITEMS = {"4.01", "4.02"}


def _rows(block: dict, cik: int, tickers: list, since: str) -> list:
    out = []
    for form, fdate, acc, items in zip(block.get("form", []), block.get("filingDate", []),
                                       block.get("accessionNumber", []), block.get("items", [])):
        if form != "8-K" or fdate < since:
            continue
        it = set(str(items).split(",")) - {""}
        if not it & ITEMS:
            continue
        for tk in tickers:
            out.append({"ticker": tk, "cik": cik, "form": form, "items": ",".join(sorted(it)), "accepted": None,
                        "date": fdate, "accession": acc})
    return out


def backfill(since: str = SINCE) -> int:
    rows, by_cik = [], filings._by_cik()
    for k, (cik, tks) in enumerate(by_cik.items()):
        try:
            j = json.loads(cc._get(f"https://data.sec.gov/submissions/CIK{cik:010d}.json", ua=cc.UA_EDGAR))
            rows += _rows(j.get("filings", {}).get("recent", {}), cik, tks, since)
            for p in j.get("filings", {}).get("files", []):          # pagine piu' vecchie
                if str(p.get("filingTo", "9999")) < since:
                    continue
                time.sleep(0.12)
                rows += _rows(json.loads(cc._get(f"https://data.sec.gov/submissions/{p['name']}", ua=cc.UA_EDGAR)),
                              cik, tks, since)
        except Exception as e:
            print(f"  audit_events {tks}: saltato ({e})")
        time.sleep(0.12)                 # EDGAR: massimo 10 richieste al secondo
        if k % 100 == 99:
            print(f"  audit_events: {k + 1}/{len(by_cik)} societa'", flush=True)
    d = pd.DataFrame(rows, columns=filings.COLS).drop_duplicates(["ticker", "accession"])
    d.sort_values(["date", "ticker"]).to_csv(OUT, index=False)
    print(f"  audit_events: dal {since}, {len(d)} 8-K con item 4.01/4.02 "
          f"({d['items'].str.contains('4.01').sum()} cambi di revisore, {d['items'].str.contains('4.02').sum()} correzioni)")
    return len(d)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--since", default=SINCE)
    backfill(ap.parse_args().since)
