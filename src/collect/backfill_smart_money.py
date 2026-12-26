"""
backfill_smart_money.py — Popolamento storico ONE-SHOT dell'insider da yfinance.

Perche' yfinance e NON EDGAR per il backfill: gli acquisti insider sono rari (~2% dei Form 4,
il resto sono vendite/grant). Scaricare tutti i ~38k Form 4/anno da EDGAR per trovarne ~230
richiederebbe ~90min (e la full-text search EDGAR non filtra per codice transazione). yfinance
`ticker.insider_transactions` restituisce GIA' le transazioni per ticker (nome, data, valore,
tipo testuale) con ~2 anni di storia -> una chiamata per ticker, parallela, ~2min totali.

Trade-off: meno preciso dei Form 4 grezzi (yfinance normalizza), ma per lo STORICO iniziale
basta (ticker+data+tipo+valore -> statistiche di rendimento). Il FATTORE e il refresh QUOTIDIANO
restano su EDGAR (preciso, event-driven). Questo modulo si lancia UNA volta.

Uso:  python -m src.collect.backfill_smart_money --insider

Output: data/insider_trades.csv (ticker, insider, code, filed_date, value).
"""
import argparse
import datetime
import re
import ssl
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

import certifi
import pandas as pd
import yfinance as yf

from src.paths import data, edgar_ua

CONSTITUENTS = data("sp500_constituents.csv")
INSIDER_TRADES = data("insider_trades.csv")
INSIDER_MIN_VALUE = 1000   # ignora righe sotto $1k (rumore)

# --- buyback (8-K) da EDGAR: throttle globale per non farsi bannare (limite ~10 req/s) ---
UA = edgar_ua()
_SSL = ssl.create_default_context(cafile=certifi.where())
MIN_INTERVAL = 0.14
_rate_lock = threading.Lock()
_last_req = [0.0]
BB_KEYWORDS = ("repurchase", "buyback")   # come refresh_buyback
# pattern di ANNUNCIO NUOVO con importo (come ANNOUNCE_RES in refresh_buyback): riduce i
# "menziona buyback" ai soli "annuncia un nuovo programma di $X" -> candidati veri per Gemini.
BB_ANNOUNCE_RES = [
    re.compile(r"up to (?:an additional )?\$\s*([\d.,]+)\s*(billion|million)", re.IGNORECASE),
    re.compile(r"(?:increas\w*|authoriz\w*)[^.$]{0,40}?by\s*\$\s*([\d.,]+)\s*(billion|million)", re.IGNORECASE),
    re.compile(r"(?:new|additional|approv\w*)[^.$]{0,30}?\$\s*([\d.,]+)\s*(billion|million)[^.$]{0,25}?repurchase", re.IGNORECASE),
]


def _edgar_get(url: str, retries: int = 3) -> bytes:
    for attempt in range(retries + 1):
        with _rate_lock:
            wait = MIN_INTERVAL - (time.time() - _last_req[0])
            if wait > 0:
                time.sleep(wait)
            _last_req[0] = time.time()
        try:
            return urllib.request.urlopen(
                urllib.request.Request(url, headers={"User-Agent": UA}), timeout=45, context=_SSL).read()
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt < retries:
                time.sleep(2 ** attempt)
                continue
            if attempt == retries:
                raise
        except Exception:
            if attempt == retries:
                raise
            time.sleep(1.0)


def _quarters(months):
    today = datetime.date.today()
    start = today - datetime.timedelta(days=months * 31)
    out, y, q = [], start.year, (start.month - 1) // 3 + 1
    while (y, q) <= (today.year, (today.month - 1) // 3 + 1):
        out.append((y, q))
        if q < 4:
            q += 1
        else:
            q, y = 1, y + 1
    return out


def _8k_index(months: int, our_ciks: set):
    """8-K dei nostri CIK dal full-index, ultimi `months` mesi. -> [{cik, date, path}]."""
    cutoff = datetime.date.today() - datetime.timedelta(days=months * 31)
    out = []
    for y, q in _quarters(months):
        try:
            txt = _edgar_get(f"https://www.sec.gov/Archives/edgar/full-index/{y}/QTR{q}/form.idx").decode("utf-8", "ignore")
        except Exception as e:
            print(f"  full-index {y}Q{q}: {e}")
            continue
        for line in txt.splitlines():
            if line[:12].strip() != "8-K":
                continue
            parts = line.split()
            try:
                cik, date, path = int(parts[-3]), parts[-2], parts[-1]
            except (ValueError, IndexError):
                continue
            if cik in our_ciks and datetime.date.fromisoformat(date) >= cutoff:
                out.append({"cik": cik, "date": date, "path": path})
    return out


def count_buyback_candidates(months: int = 1):
    """Conta gli 8-K candidati buyback (passano il filtro keyword) su `months` mesi. Per stimare
    il volume prima del backfill completo. Scarica il .txt di ogni 8-K e cerca le keyword."""
    cons = pd.read_csv(CONSTITUENTS).dropna(subset=["CIK"])
    cons["CIK"] = cons["CIK"].astype(int)
    cik2tk = dict(zip(cons["CIK"], cons["Symbol"].str.replace(".", "-", regex=False)))
    our_ciks = set(cik2tk)

    t0 = time.time()
    filings = _8k_index(months, our_ciks)
    print(f"8-K dei nostri titoli in {months} mese/i: {len(filings)} (indice in {time.time()-t0:.0f}s)")

    def check(f):
        try:
            raw = _edgar_get(f"https://www.sec.gov/Archives/{f['path']}").decode("utf-8", "ignore")
            low = raw.lower()
            if not (any(k in low for k in BB_KEYWORDS) and "authoriz" in low):
                return None                          # filtro 2: keyword
            if not any(rx.search(raw) for rx in BB_ANNOUNCE_RES):
                return None                          # filtro 3: pattern di ANNUNCIO con importo
            return {"ticker": cik2tk[f["cik"]], "date": f["date"]}
        except Exception:
            pass
        return None

    cands, done = [], 0
    with ThreadPoolExecutor(max_workers=5) as ex:
        for res in ex.map(check, filings):
            done += 1
            if res:
                cands.append(res)
            if done % 200 == 0:
                print(f"  {done}/{len(filings)} 8-K scaricati ({time.time()-t0:.0f}s, {len(cands)} candidati)", flush=True)

    print(f"\nCANDIDATI buyback in {months} mese/i: {len(cands)} su {len(filings)} 8-K "
          f"({time.time()-t0:.0f}s totali)")
    print(f"Stima 1 anno: ~{len(cands)*12//months} candidati -> {'1 chiamata Gemini OK' if len(cands)*12//months < 500 else 'valutare batch multipli'}")
    for c in cands[:15]:
        print(f"  {c['ticker']:6} {c['date']}")
    return cands


def _classify(text: str) -> str:
    """Mappa il campo Text di yfinance a un codice P (purchase) / S (sale) / None (altro)."""
    t = (text or "").lower()
    if "purchase" in t:
        return "P"
    if "sale" in t or "sold" in t:
        return "S"
    return None            # grant, gift, exercise, conversion... -> non ci interessa


def _fetch(tk: str) -> list:
    """Transazioni insider di un ticker da yfinance -> [{ticker, insider, code, filed_date, value}]."""
    try:
        df = yf.Ticker(tk).insider_transactions
    except Exception:
        return []
    if df is None or not len(df):
        return []
    out = []
    for _, r in df.iterrows():
        code = _classify(r.get("Text"))
        if code is None:
            continue
        val = r.get("Value")
        date = r.get("Start Date")
        if pd.isna(val) or pd.isna(date) or float(val) < INSIDER_MIN_VALUE:
            continue
        out.append({"ticker": tk, "insider": str(r.get("Insider", "")).strip(),
                    "code": code, "filed_date": pd.Timestamp(date).strftime("%Y-%m-%d"),
                    "value": round(float(val), 2)})
    return out


def backfill_insider():
    cons = pd.read_csv(CONSTITUENTS)
    tickers = cons["Symbol"].str.replace(".", "-", regex=False).tolist()
    t0 = time.time()
    trades, done = [], 0
    with ThreadPoolExecutor(max_workers=10) as ex:
        for res in ex.map(_fetch, tickers):
            trades.extend(res)
            done += 1
            if done % 100 == 0:
                print(f"  {done}/{len(tickers)} ({time.time()-t0:.0f}s, {len(trades)} transazioni)", flush=True)

    new = pd.DataFrame(trades)
    if len(new):
        import os
        if os.path.exists(INSIDER_TRADES):
            old = pd.read_csv(INSIDER_TRADES, dtype=str)
            new = pd.concat([old, new.astype(str)], ignore_index=True)
        new = new.drop_duplicates(subset=["ticker", "insider", "code", "filed_date", "value"])
        new.to_csv(INSIDER_TRADES, index=False)
    n_buy = (pd.DataFrame(trades)["code"] == "P").sum() if trades else 0
    print(f"\nStorico insider: {len(new)} transazioni ({n_buy} acquisti) in {INSIDER_TRADES} "
          f"({time.time()-t0:.0f}s)")


BUYBACK_CAND = data("buyback_candidates.csv")   # candidati grezzi (pre-Gemini): ticker, date, snippet


def _snippet(raw: str) -> str:
    """Estratto di ~400 char attorno al primo match di annuncio (per il giudizio Gemini)."""
    for rx in BB_ANNOUNCE_RES:
        m = rx.search(raw)
        if m:
            i = max(0, m.start() - 150)
            return re.sub(r"\s+", " ", raw[i:m.end() + 250]).strip()
    return ""


def backfill_buyback(months: int):
    """Scarica gli 8-K di `months` mesi, filtra i candidati annuncio buyback (regex) e salva
    ticker+date+snippet in buyback_candidates.csv. La verifica Gemini e' un passo separato
    (verify_buyback_llm / backfill_buyback_verify) che conferma quali sono annunci veri."""
    cons = pd.read_csv(CONSTITUENTS).dropna(subset=["CIK"])
    cons["CIK"] = cons["CIK"].astype(int)
    cik2tk = dict(zip(cons["CIK"], cons["Symbol"].str.replace(".", "-", regex=False)))
    our_ciks = set(cik2tk)

    t0 = time.time()
    filings = _8k_index(months, our_ciks)
    print(f"8-K dei nostri titoli in {months} mesi: {len(filings)}")

    def check(f):
        try:
            raw = _edgar_get(f"https://www.sec.gov/Archives/{f['path']}").decode("utf-8", "ignore")
            low = raw.lower()
            if not (any(k in low for k in BB_KEYWORDS) and "authoriz" in low):
                return None
            if not any(rx.search(raw) for rx in BB_ANNOUNCE_RES):
                return None
            return {"ticker": cik2tk[f["cik"]], "filed_date": f["date"], "snippet": _snippet(raw)}
        except Exception:
            return None

    cands, done = [], 0
    with ThreadPoolExecutor(max_workers=5) as ex:
        for res in ex.map(check, filings):
            done += 1
            if res:
                cands.append(res)
            if done % 200 == 0:
                print(f"  {done}/{len(filings)} 8-K ({time.time()-t0:.0f}s, {len(cands)} candidati)", flush=True)

    df = pd.DataFrame(cands).drop_duplicates(subset=["ticker", "filed_date"])
    df.to_csv(BUYBACK_CAND, index=False)
    print(f"\nCandidati buyback: {len(df)} in {BUYBACK_CAND} ({time.time()-t0:.0f}s). "
          f"Prossimo passo: verifica Gemini.")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--insider", action="store_true", help="backfill storico insider (yfinance)")
    ap.add_argument("--count-buyback", type=int, metavar="MONTHS",
                    help="conta gli 8-K candidati buyback su N mesi (stima volume, non salva)")
    ap.add_argument("--buyback", type=int, metavar="MONTHS",
                    help="backfill candidati buyback su N mesi -> buyback_candidates.csv (poi Gemini)")
    args = ap.parse_args()
    if args.insider:
        backfill_insider()
    elif args.count_buyback:
        count_buyback_candidates(args.count_buyback)
    elif args.buyback:
        backfill_buyback(args.buyback)
    else:
        ap.print_help()
