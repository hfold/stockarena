"""
refresh_insider.py — Segnale insider da EDGAR Form 4 (fonte primaria, NON yfinance).

Perche' EDGAR e non yfinance:
  yfinance consegna il dato insider gia' vecchio di 30-50 giorni (aggregato in ritardo).
  Il segnale insider e' pero' fresco o niente: il potere predittivo e' massimo nel mese
  DOPO la transazione. Con dati vecchi di 50gg il segnale e' gia' scontato dal prezzo.
  I Form 4 SEC sono invece depositati entro 2 giorni dalla transazione (per legge):
  oggi vediamo le vendite di 4 giorni fa, non di 50.

Cosa conta (transactionCode del Form 4):
  P = Purchase open-market   -> segnale forte (acquisto = conviction, raro)
  S = Sale open-market       -> segnale
  ESCLUSI: A (award/grant, price=0, e' compenso non decisione di mercato),
           M (exercise opzioni), F (tasse), G (gift), C (conversione). Sono rumore.

Finestra: ~3 mesi (INSIDER_DAYS). L'effetto dell'acquisto matura nel trimestre (event study).
Gli acquisti pesano di piu' delle vendite (INSIDER_BUY_WEIGHT): rari e informativi.

Output: insider_edgar.csv con [ticker, insider_net_musd, n_buy, n_sell, fetched_at].
Incrementale: rifa' solo i ticker piu' vecchi di --max-age giorni (default 2, il dato
cambia in fretta) o mancanti. Pensato per cron: giornaliero o ogni pochi giorni.
"""
import argparse
import datetime
import json
import ssl
import time
import urllib.request
import xml.etree.ElementTree as ET

import certifi
import pandas as pd

import os
from src.paths import data, edgar_ua
CONSTITUENTS = data("sp500_constituents.csv")
CACHE = data("insider_edgar.csv")
TRADES = data("insider_trades.csv")   # storico permanente delle singole transazioni
UA = edgar_ua()

# CA store esplicito (certifi): il CA store di sistema aziendale ha un certificato
# malformato che fa fallire l'handshake TLS in modo intermittente su data.sec.gov.
_SSL = ssl.create_default_context(cafile=certifi.where())

INSIDER_DAYS = 91            # finestra: ~3 mesi. L'event study mostra che l'effetto insider
                            # MATURA nel trimestre (effect 1m +7.9% -> 3m +11.9%): un segnale che
                            # scade a 1 mese taglierebbe proprio il periodo in cui l'effetto si
                            # manifesta. Il segnale dura finche' l'acquisto e' entro 3 mesi.
INSIDER_BUY_WEIGHT = 3.0     # gli acquisti pesano 3x le vendite (rari, forte conviction)
INSIDER_MIN_USD = 5_000_000  # soglia rilevanza sul netto: sotto = rumore -> None (neutro).
                             # $5M tiene solo gli acquisti/vendite SERI (tra cui l'accumulo
                             # sistematico di grandi azionisti tipo Cascade/RSG), taglia i piccoli.


def _get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    return urllib.request.urlopen(req, timeout=30, context=_SSL).read()


def insider_net(cik: int, days: int, today: datetime.date, ticker: str = None) -> dict:
    """Somma netta $ delle transazioni P/S open-market nell'ultima finestra.

    Ritorna {net_musd, n_buy, n_sell, trades}. net_musd = None se nessuna transazione reale
    (solo grant/holding). trades = lista delle singole transazioni (per lo storico):
    [{ticker, insider, code, filed_date, value}]. Form 4 = pubblicato entro ~2gg dalla
    transazione, quindi filed_date ~= data reale (no ritardo come i politici).
    """
    url = f"https://data.sec.gov/submissions/CIK{cik:010d}.json"
    d = json.loads(_get(url))
    rec = d["filings"]["recent"]
    cutoff = today - datetime.timedelta(days=days)

    filings = [
        (rec["filingDate"][i], rec["accessionNumber"][i])
        for i, f in enumerate(rec["form"])
        if f == "4" and datetime.date.fromisoformat(rec["filingDate"][i]) >= cutoff
    ]

    net = 0.0
    n_buy = n_sell = 0
    trades = []
    for _fd, acc in filings:
        accn = acc.replace("-", "")
        base = f"https://www.sec.gov/Archives/edgar/data/{cik}/{accn}/"
        try:
            idx = json.loads(_get(base + "index.json"))
            xmls = [x["name"] for x in idx["directory"]["item"]
                    if x["name"].endswith(".xml") and not x["name"].startswith("xsl")]
            if not xmls:
                continue
            root = ET.fromstring(_get(base + xmls[0]).decode("utf-8", "ignore"))
            # Filtro ISSUER: tieni solo i Form 4 dove l'emittente e' QUESTO ticker.
            # Un'azienda (es. GS, banche, PE) e' spesso reporting owner/insider di
            # ALTRE societa': quei Form 4 compaiono sotto il suo CIK ma riguardano le
            # azioni altrui (GS che compra ATTO a $17). Senza questo filtro, gli acquisti
            # di GS in altre aziende venivano contati come acquisti sull'azione GS.
            issuer_cik = root.findtext(".//issuer/issuerCik")
            if issuer_cik and int(issuer_cik) != cik:
                continue
            insider_name = (root.findtext(".//reportingOwner/reportingOwnerId/rptOwnerName")
                            or "").strip()
            ndt = root.find("nonDerivativeTable")
            if ndt is None:
                continue
            for t in ndt.findall("nonDerivativeTransaction"):
                code = t.findtext(".//transactionCode")
                sh = t.findtext(".//transactionShares/value")
                pr = t.findtext(".//transactionPricePerShare/value")
                if code in ("P", "S") and sh and pr:
                    val = float(sh) * float(pr)
                    if code == "P":
                        net += val * INSIDER_BUY_WEIGHT
                        n_buy += 1
                    else:
                        net -= val
                        n_sell += 1
                    trades.append({"ticker": ticker, "insider": insider_name, "code": code,
                                   "filed_date": _fd, "value": val})
        except Exception:
            continue
        time.sleep(0.05)   # gentile con EDGAR (limite ~10 req/s)

    # Soglia di rilevanza: netto sotto $1M (in valore assoluto) = rumore -> neutro (None).
    # Evita che micro-vendite/acquisti di routine (poche migliaia di $) diventino segnale.
    if abs(net) < INSIDER_MIN_USD:
        return {"net_musd": None, "n_buy": n_buy, "n_sell": n_sell, "trades": trades}
    return {"net_musd": net / 1e6, "n_buy": n_buy, "n_sell": n_sell, "trades": trades}


def main(max_age_days: int = 2, force: bool = False, backfill_days: int = None):
    cons = pd.read_csv(CONSTITUENTS)
    cons = cons[["Symbol", "CIK"]].dropna()
    cons["CIK"] = cons["CIK"].astype(int)
    # backfill: finestra larga (1 volta) per popolare lo storico insider_trades.csv.
    window = backfill_days if backfill_days else INSIDER_DAYS
    if backfill_days:
        force = True   # backfill -> riprocessa tutti

    try:
        cache = pd.read_csv(CACHE)
        cache["fetched_at"] = pd.to_datetime(cache["fetched_at"], errors="coerce")
    except (FileNotFoundError, KeyError):
        cache = pd.DataFrame(columns=["ticker", "insider_net_musd", "n_buy", "n_sell", "fetched_at"])

    today = datetime.date.today()
    now_ts = pd.Timestamp(today)
    fresh_cut = now_ts - pd.Timedelta(days=max_age_days)

    have = {}
    if len(cache):
        for _, r in cache.iterrows():
            have[r["ticker"]] = r["fetched_at"]

    to_do = []
    for _, r in cons.iterrows():
        tk = r["Symbol"]
        if force or tk not in have or pd.isna(have[tk]) or have[tk] < fresh_cut:
            to_do.append((tk, r["CIK"]))

    print(f"Insider EDGAR: {len(to_do)}/{len(cons)} ticker da aggiornare "
          f"(max_age={max_age_days}gg, force={force})")

    rows = []
    all_trades = []
    t0 = time.time()
    for i, (tk, cik) in enumerate(to_do, 1):
        try:
            res = insider_net(cik, window, today, ticker=tk)
        except Exception as e:
            res = {"net_musd": None, "n_buy": 0, "n_sell": 0, "trades": []}
            print(f"  [{i}/{len(to_do)}] {tk}: errore {e}")
        rows.append({
            "ticker": tk,
            "insider_net_musd": res["net_musd"],
            "n_buy": res["n_buy"],
            "n_sell": res["n_sell"],
            "fetched_at": now_ts,
        })
        all_trades.extend(res.get("trades", []))
        if i % 25 == 0 or i == len(to_do):
            el = time.time() - t0
            print(f"  [{i}/{len(to_do)}] {el:.0f}s")

    # STORICO PERMANENTE delle singole transazioni (per l'approfondimento insider).
    if all_trades:
        new_t = pd.DataFrame(all_trades)
        if os.path.exists(TRADES):
            old_t = pd.read_csv(TRADES, dtype=str)
            new_t = pd.concat([old_t, new_t.astype(str)], ignore_index=True)
        new_t = new_t.drop_duplicates(subset=["ticker", "insider", "code", "filed_date", "value"],
                                      keep="first")
        new_t.to_csv(TRADES, index=False)
        print(f"Storico insider: {len(new_t)} transazioni in {TRADES}")

    new = pd.DataFrame(rows)
    if len(cache):
        cache = cache[~cache["ticker"].isin(new["ticker"])]
        out = pd.concat([cache, new], ignore_index=True)
    else:
        out = new
    out.to_csv(CACHE, index=False)

    active = out[out["insider_net_musd"].notna()]
    print(f"\nSalvato {CACHE}: {len(out)} ticker, {len(active)} con segnale attivo.")
    if len(active):
        top = active.reindex(active["insider_net_musd"].abs().sort_values(ascending=False).index).head(12)
        print("\nSegnali insider piu' forti (ultimo mese):")
        for _, r in top.iterrows():
            sgn = "BUY " if r["insider_net_musd"] > 0 else "SELL"
            print(f"  {r['ticker']:6} {sgn} ${r['insider_net_musd']:+.1f}M  "
                  f"(P={int(r['n_buy'])} S={int(r['n_sell'])})")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true", help="rifa' tutti i ticker")
    ap.add_argument("--max-age", type=int, default=2, help="giorni max eta' cache (default 2)")
    ap.add_argument("--backfill", type=int, metavar="DAYS",
                    help="popolamento storico iniziale: Form 4 degli ultimi DAYS giorni per tutti "
                         "(es. --backfill 365). LENTO. Poi il refresh normale accumula.")
    args = ap.parse_args()
    main(max_age_days=args.max_age, force=args.force, backfill_days=args.backfill)
