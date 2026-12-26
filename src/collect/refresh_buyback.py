"""
refresh_buyback.py — ANNUNCI di buyback da 8-K (non l'esecuzione contabile).

Cambio di approccio (deciso con l'analisi dei dati):
  Il buyback ESEGUITO (cumulato XBRL) NON discrimina: il 68% dell'indice ricompra qualcosa,
  e il buyback contabile passato non predice il prezzo per-titolo. Il segnale utile e'
  invece l'ANNUNCIO di un nuovo programma consistente (es. Apple, 30 apr 2026: "authorized
  an additional program to repurchase up to $100 billion"). L'annuncio ha effetto nel MESE
  SUCCESSIVO (pressione d'acquisto attesa, effetto EPS, riduzione volatilita').

Fonte: 8-K su EDGAR. L'annuncio sta nel testo del comunicato (item 2.02 earnings o 8.01),
non in un item dedicato. Pipeline efficiente (verifica LLM sui soli candidati):
  1. filtro ITEM: solo 8-K con item 2.02 o 8.01 (gli altri non annunciano buyback)   [gratis]
  2. filtro KEYWORD: il testo contiene "repurchase"+"authorized"? altrimenti scarta   [gratis]
  3. estrazione IMPORTO: regex "up to $X billion/million"; poi verifica LLM dei candidati
  4. SOGLIA: annuncio consistente se importo autorizzato > 3% della market cap -> +1

Finestra: ultimo mese (l'effetto e' sul mese successivo all'annuncio).
Output: buyback_edgar.csv con [ticker, buyback_announce_musd, pct_mktcap, filed, fetched_at].
"""
import argparse
import datetime
import html as _html
import json
import re
import ssl
import time
import urllib.request

import certifi
import pandas as pd

from src.paths import data, edgar_ua
CONSTITUENTS = data("sp500_constituents.csv")
CACHE = data("buyback_edgar.csv")
UA = edgar_ua()
_SSL = ssl.create_default_context(cafile=certifi.where())

ANNOUNCE_DAYS = 91            # finestra: ~3 mesi. L'event study mostra che l'effetto dell'annuncio
                             # buyback matura nel trimestre (effect 1m -2.9% NEGATIVO -> 3m +9.6%):
                             # a 1 mese l'effetto e' addirittura negativo, quindi un segnale che
                             # scade a 1 mese catturerebbe il pezzo sbagliato. Dura ~3 mesi.
MIN_PCT_MKTCAP = 0.03         # annuncio consistente se autorizzato > 3% della market cap
MAX_PLAUSIBLE_PCT = 0.40      # oltre il 40% mktcap = falso positivo (numero spazzatura)
ITEMS_OK = ("2.02", "8.01")   # solo 8-K con questi item possono contenere l'annuncio
KEYWORDS = ("repurchase", "buyback")

# L'importo del NUOVO annuncio, NON il totale storico cumulato. Il testo tipico e':
#   "authorized an ADDITIONAL program to repurchase up to $100 billion"
#   "INCREASED the share repurchase authorization BY $500 million"
#   "NEW $2 billion repurchase program"
# Trappola: "in addition to the previously authorized repurchases of up to $8.1 billion"
# e' il CUMULATO storico, da NON prendere. Cerco prima i pattern dell'incremento nuovo;
# solo se assenti, fallback sul primo importo vicino a "authoriz...repurchase".
# Cattura "up to $X billion/million" e "increased ... by $X"; poi il contesto a monte
# scarta i match del cumulato storico ("previously authorized ... $8.1 billion").
ANNOUNCE_RES = [
    re.compile(r"up to (?:an additional )?\$\s*([\d.,]+)\s*(billion|million)", re.IGNORECASE),
    re.compile(r"(?:increas\w*|authoriz\w*)[^.$]{0,40}?by\s*\$\s*([\d.,]+)\s*(billion|million)",
               re.IGNORECASE),
    re.compile(r"(?:new|additional|approv\w*)[^.$]{0,30}?\$\s*([\d.,]+)\s*(billion|million)"
               r"[^.$]{0,25}?repurchase", re.IGNORECASE),
]
# se il match e' preceduto (entro ~45 char) da "previously authorized" -> cumulato, da scartare
CUMULATIVE_HINT = re.compile(r"previously\s+authoriz", re.IGNORECASE)


def _get(url: str) -> bytes:
    return urllib.request.urlopen(
        urllib.request.Request(url, headers={"User-Agent": UA}), timeout=30, context=_SSL).read()


def _clean(raw: bytes) -> str:
    txt = raw.decode("utf-8", "ignore")
    txt = re.sub(r"<[^>]+>", " ", txt)
    txt = _html.unescape(txt)          # decodifica &#160; (nbsp) &amp; ecc. -> altrimenti
                                       # "$500.0&#160;million" spezza il pattern importo+unita'
    return re.sub(r"\s+", " ", txt)


def announce_amount(cik: int, days: int, today: datetime.date) -> dict:
    """Cerca un annuncio di buyback negli 8-K dell'ultimo mese. -> {musd, filed} o musd=None."""
    d = json.loads(_get(f"https://data.sec.gov/submissions/CIK{cik:010d}.json"))
    r = d["filings"]["recent"]
    cutoff = today - datetime.timedelta(days=days)
    best = {"musd": None, "filed": None, "snippet": None}

    for i, f in enumerate(r["form"]):
        if f != "8-K":
            continue
        fd = datetime.date.fromisoformat(r["filingDate"][i])
        if fd < cutoff:
            continue
        items = r.get("items", [""])[i] or ""
        if not any(it in items for it in ITEMS_OK):     # filtro 1: item
            continue
        acc = r["accessionNumber"][i].replace("-", "")
        base = f"https://www.sec.gov/Archives/edgar/data/{cik}/{acc}/"
        try:
            idx = json.loads(_get(base + "index.json"))
            docs = [x["name"] for x in idx["directory"]["item"]
                    if x["name"].endswith((".htm", ".txt")) and "R1" not in x["name"]]
            for doc in docs:
                txt = _clean(_get(base + doc)).lower()
                if not (any(k in txt for k in KEYWORDS) and "authoriz" in txt):
                    continue                            # filtro 2: keyword
                musd, snippet = _extract_announce(txt)  # importo + estratto del NUOVO annuncio
                if musd is None:
                    continue
                if best["musd"] is None or musd > best["musd"]:
                    best = {"musd": musd, "filed": r["filingDate"][i], "snippet": snippet}
                break
        except Exception:
            continue
        time.sleep(0.05)
    return best


def _extract_announce(txt: str):
    """(importo_musd, snippet) del NUOVO annuncio di buyback, evitando il cumulato storico.
    Lo snippet (~contesto attorno al match) serve alla verifica Gemini a valle. -> (None, None)."""
    for rx in ANNOUNCE_RES:
        for m in rx.finditer(txt):
            # scarta se il match e' nel contesto "previously authorized" (cumulato storico)
            ctx = txt[max(0, m.start() - 40):m.start()]
            if CUMULATIVE_HINT.search(ctx):
                continue
            val = float(m.group(1).replace(",", ""))
            unit = m.group(2).lower()
            musd = val * 1000 if unit.startswith("b") else val
            snippet = txt[max(0, m.start() - 160):m.start() + 120]
            return musd, snippet
    return None, None


def main(max_age_days: int = 7, force: bool = False, skip_verify: bool = False):
    cons = pd.read_csv(CONSTITUENTS)[["Symbol", "CIK"]].dropna()
    cons["CIK"] = cons["CIK"].astype(int)
    cons["ticker"] = cons["Symbol"].str.replace(".", "-", regex=False)

    # market cap dal cache raw (gia' scaricato da factor_ranking), per la soglia %
    try:
        mc = pd.read_csv(data("sp500_factor_raw.csv"))[["ticker", "marketCap"]]
        mc = dict(zip(mc["ticker"], mc["marketCap"]))
    except Exception:
        mc = {}

    try:
        cache = pd.read_csv(CACHE)
        cache["fetched_at"] = pd.to_datetime(cache["fetched_at"], errors="coerce")
    except (FileNotFoundError, KeyError):
        cache = pd.DataFrame(columns=["ticker", "buyback_announce_musd", "pct_mktcap",
                                      "filed", "fetched_at"])

    today = datetime.date.today()
    now_ts = pd.Timestamp(today)
    fresh_cut = now_ts - pd.Timedelta(days=max_age_days)
    have = {r["ticker"]: r["fetched_at"] for _, r in cache.iterrows()} if len(cache) else {}

    to_do = [(r["ticker"], r["CIK"]) for _, r in cons.iterrows()
             if force or r["ticker"] not in have or pd.isna(have[r["ticker"]])
             or have[r["ticker"]] < fresh_cut]
    print(f"Buyback ANNUNCI 8-K: {len(to_do)}/{len(cons)} ticker da controllare "
          f"(max_age={max_age_days}gg, force={force})")

    rows = []
    t0 = time.time()
    for i, (tk, cik) in enumerate(to_do, 1):
        try:
            a = announce_amount(cik, ANNOUNCE_DAYS, today)
        except Exception:
            a = {"musd": None, "filed": None}
        pct = None
        if a["musd"] and mc.get(tk):
            pct = a["musd"] * 1e6 / mc[tk]
            # Sanity check: nessuna azienda annuncia un buyback > 40% della market cap.
            # Oltre = falso positivo (numero spazzatura preso da boilerplate XBRL, es. IVZ
            # "field allows up to 17 characters" -> 256800). Scarta.
            if pct > MAX_PLAUSIBLE_PCT:
                a["musd"], pct, a["filed"] = None, None, None
        rows.append({
            "ticker": tk,
            "buyback_announce_musd": a["musd"],
            "pct_mktcap": pct,
            "filed": a["filed"],
            "snippet": a.get("snippet"),        # estratto testo per verifica Gemini a valle
            "fetched_at": now_ts,
        })
        if i % 25 == 0 or i == len(to_do):
            print(f"  [{i}/{len(to_do)}] {time.time()-t0:.0f}s")

    new = pd.DataFrame(rows)
    if len(cache):
        cache = cache[~cache["ticker"].isin(new["ticker"])]
        out = pd.concat([cache, new], ignore_index=True)
    else:
        out = new
    out.to_csv(CACHE, index=False)

    hits = out[out["pct_mktcap"].notna() & (out["pct_mktcap"] >= MIN_PCT_MKTCAP)]
    print(f"\nSalvato {CACHE}: {len(out)} ticker, {len(hits)} candidati regex "
          f"(>{MIN_PCT_MKTCAP:.0%} mktcap).")

    # ── Verifica LLM (PARTE DEL FLUSSO, non un passo separato) ──
    # La regex e' imprecisa: prende cumulati storici, consuntivi, numeri spazzatura.
    # L'LLM giudica i candidati sul testo reale e ripulisce il cache, tenendo solo i NUOVI
    # annunci nel periodo. Senza questo passo il cache resta sporco.
    if not skip_verify:
        try:
            from src.collect import verify_buyback_llm as vb
            print("\n── Verifica LLM dei candidati ──")
            if not vb.main():
                print("\nATTENZIONE: verifica LLM fallita. Cache lasciato coi candidati regex NON "
                      "verificati. Lancia 'python -m src.collect.verify_buyback_llm' a mano.")
        except Exception as e:
            print(f"\nATTENZIONE: verifica LLM fallita ({e}). Cache lasciato coi candidati "
                  f"regex NON verificati. Lancia 'python -m src.collect.verify_buyback_llm' a mano.")
    else:
        print("\n(verifica LLM saltata: --no-verify)")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--max-age", type=int, default=7)
    ap.add_argument("--no-verify", action="store_true", help="salta la verifica Gemini")
    args = ap.parse_args()
    main(max_age_days=args.max_age, force=args.force, skip_verify=args.no_verify)
