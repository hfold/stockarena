"""
refresh_congress.py — Segnale "politici" da House Periodic Transaction Reports (PTR).

Fonte: disclosures-clerk.house.gov (ufficiale, gratuita). Indice annuale ZIP +
un PDF per PTR. Senato escluso (EFD dietro anti-bot).

Timing — differenza chiave rispetto agli insider:
  I PTR arrivano con RITARDO fino a ~45gg dalla transazione (Pelosi: comprato INTC
  il 24 lug, depositato il 21 ago). Quindi NON si filtra sulla data di transazione
  (non troveresti mai niente in finestra breve) ma sulla data di DEPOSITO.
  La finestra e' 1 SETTIMANA dal deposito: "quali trade sono appena diventati
  pubblici". E' quando anche il mercato lo scopre e puo' reagire (il "Pelosi trade"
  funziona alla disclosure, non alla transazione).

Dati imprecisi per natura: la Camera pubblica solo FASCE di importo ($250.001-500.000),
non il valore esatto. Uso il PUNTO MEDIO della fascia come proxy dell'entita'.
Direzione: P (purchase) = +, S (sale) = -. Solo ticker in S&P 500.

Output: congress_edgar.csv con [ticker, congress_net_musd, n_buy, n_sell, filers, fetched_at].
Fuso con l'insider in un unico fattore "smart money" da build_ranking (vedi merge_smart_money).
"""
import argparse
import datetime
import io
import re
import ssl
import urllib.request
import zipfile

import certifi
import pandas as pd
from pypdf import PdfReader

import os
from src.paths import data, edgar_ua
CONSTITUENTS = data("sp500_constituents.csv")
CACHE = data("congress_edgar.csv")
TRADES = data("congress_trades.csv")   # storico permanente delle singole transazioni
UA = edgar_ua()

_SSL = ssl.create_default_context(cafile=certifi.where())

CONGRESS_DAYS = 7           # finestra: 1 settimana dalla DATA DI DEPOSITO (non transazione)
YEAR = 2026

# (TICKER) [CODE] TYPE transdate+notifdate(attaccate) $low - $high
# Catturo anche la data di TRANSAZIONE (la prima delle due date attaccate).
TXN_RE = re.compile(
    r"\(([A-Z]{1,5})\)\s*\[[A-Z]{1,3}\]\s*([PSE])\s+"
    r"(\d{2}/\d{2}/\d{4})\d{2}/\d{2}/\d{4}"
    r"\$([\d,]+)\s*-\s*\$([\d,]+)"
)


def _get(url: str) -> bytes:
    return urllib.request.urlopen(
        urllib.request.Request(url, headers={"User-Agent": UA}), timeout=60, context=_SSL).read()


def _mid(lo: str, hi: str) -> float:
    return (int(lo.replace(",", "")) + int(hi.replace(",", ""))) / 2


def recent_filings(days: int, today: datetime.date) -> list[tuple]:
    """PTR (FilingType 'P') depositati negli ultimi `days` giorni. -> [(docid, filer, filed_date)]."""
    z = zipfile.ZipFile(io.BytesIO(_get(
        f"https://disclosures-clerk.house.gov/public_disc/financial-pdfs/{YEAR}FD.zip")))
    lines = z.read(f"{YEAR}FD.txt").decode("utf-8", "ignore").splitlines()[1:]
    cut = today - datetime.timedelta(days=days)
    out = []
    for l in lines:
        f = l.split("\t")
        if len(f) < 9 or f[4] != "P":
            continue
        try:
            fd = datetime.datetime.strptime(f[7], "%m/%d/%Y").date()
        except ValueError:
            continue
        if fd >= cut:
            out.append((f[8], f"{f[1]} {f[2]}".strip(), fd))
    return out


def parse_ptr(docid: str) -> list[dict]:
    """Estrae le transazioni azionarie (P/S) da un PDF PTR. -> [{ticker, type, mid, txn_date}]."""
    url = f"https://disclosures-clerk.house.gov/public_disc/ptr-pdfs/{YEAR}/{docid}.pdf"
    try:
        raw = _get(url)
        txt = "\n".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(raw)).pages)
    except Exception:
        return []
    flat = re.sub(r"\s+", " ", txt)
    rows = []
    for tk, ty, td, lo, hi in TXN_RE.findall(flat):
        if ty not in ("P", "S"):
            continue
        try:
            txn = datetime.datetime.strptime(td, "%m/%d/%Y").date()
        except ValueError:
            txn = None
        rows.append({"ticker": tk, "type": ty, "mid": _mid(lo, hi), "txn_date": txn})
    return rows


def _checkpoint_days(today: datetime.date) -> int:
    """Giorni da coprire = da (max filed_date nello storico - margine) a oggi. CHECKPOINT
    AUTO-DERIVATO: riparte dall'ultimo PTR gia' salvato, cosi' recupera qualsiasi buco se il
    cron ha saltato giorni (lo ZIP annuale e' gia' scaricato tutto -> allargare non costa).
    Margine di 3gg per ri-processare gli ultimi (dedup evita i duplicati)."""
    try:
        h = pd.read_csv(TRADES)
        last = pd.to_datetime(h["filed_date"], errors="coerce").max().date()
        return max((today - last).days + 3, CONGRESS_DAYS)
    except Exception:
        return CONGRESS_DAYS


def main(force: bool = False, backfill_days: int = None):
    sp = set(pd.read_csv(CONSTITUENTS)["Symbol"].str.replace(".", "-", regex=False))
    today = datetime.date.today()
    now_ts = pd.Timestamp(today)

    # backfill: popolamento storico iniziale (finestra larga, 1 volta). Altrimenti finestra
    # AUTO-DERIVATA dal checkpoint (ultima filed_date nello storico): riprende da dove si e'
    # fermato e recupera i buchi. ACCUMULA nello storico (dedup sulle transazioni).
    window = backfill_days if backfill_days else _checkpoint_days(today)
    filings = recent_filings(window, today)
    print(f"Congress PTR depositati ultimi {window}gg (dal checkpoint): {len(filings)}")

    agg = {}          # ticker -> {net, n_buy, n_sell, filers}  (per il fattore smart money)
    trades = []       # singole transazioni (per lo STORICO / approfondimento politici)
    for docid, filer, filed in filings:
        for t in parse_ptr(docid):
            tk = t["ticker"]
            if tk not in sp:
                continue
            a = agg.setdefault(tk, {"net": 0.0, "n_buy": 0, "n_sell": 0, "filers": set()})
            if t["type"] == "P":
                a["net"] += t["mid"]; a["n_buy"] += 1
            else:
                a["net"] -= t["mid"]; a["n_sell"] += 1
            a["filers"].add(filer)
            trades.append({
                "filer": filer, "ticker": tk, "type": t["type"],
                "txn_date": t["txn_date"].isoformat() if t["txn_date"] else "",
                "filed_date": filed.isoformat(),
                "amount_mid": t["mid"], "docid": docid,
            })

    # 1. Cache aggregato (fattore smart money) — invariato, l'ultima settimana
    rows = [{
        "ticker": tk,
        "congress_net_musd": a["net"] / 1e6,
        "n_buy": a["n_buy"],
        "n_sell": a["n_sell"],
        "filers": "; ".join(sorted(a["filers"])),
        "fetched_at": now_ts,
    } for tk, a in agg.items()]
    pd.DataFrame(rows).to_csv(CACHE, index=False)
    print(f"Salvato {CACHE}: {len(rows)} titoli S&P mossi da politici (ultima settimana).")

    # 2. STORICO PERMANENTE delle singole transazioni (per l'approfondimento politici).
    #    Append incrementale: unisco alle transazioni gia' note e dedup su (filer,ticker,txn,filed,type).
    if trades:
        new = pd.DataFrame(trades)
        if os.path.exists(TRADES):
            old = pd.read_csv(TRADES, dtype=str)
            new = pd.concat([old, new.astype(str)], ignore_index=True)
        key = ["filer", "ticker", "type", "txn_date", "filed_date"]
        new = new.drop_duplicates(subset=key, keep="first")
        new.to_csv(TRADES, index=False)
        print(f"Salvato {TRADES}: {len(new)} transazioni totali (storico politici).")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--backfill", type=int, metavar="DAYS",
                    help="popolamento storico iniziale: scarica i PTR degli ultimi DAYS giorni "
                         "(es. --backfill 365 per tutto l'anno). Poi il refresh normale accumula.")
    args = ap.parse_args()
    main(force=args.force, backfill_days=args.backfill)
