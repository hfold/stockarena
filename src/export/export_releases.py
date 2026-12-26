"""
export_releases.py — Comunicati ufficiali di ogni titolo per la sua pagina (stock.html, sezione "Comunicati ufficiali";
18/12/2026, chiesto dall'utente).

Per ogni titolo: gli 8-K con un VOTO del modello (data/release_scores.csv, src/brief/release_score.py), con le voci
dell'8-K da data/filings_edgar.csv. Solo quelli votati (18/12, deciso con l'utente): i letti senza fatti ("nessun
fatto"), quelli non letti e i bilanci 10-Q/10-K (il modello non li legge) non si mostrano.
File: web/releases/<TICKER>.json, dal piu' recente. Si riscrive solo se cambia (niente commit inutili).

NOTIZIE del titolo (18/12, sezione "Notizie" della pagina): i titoli degli articoli degli ultimi NEWS_DAYS giorni
raccolti ogni giorno (data/news/news_YYYY-MM.csv: Yahoo Finance, Google News; esclusi i depositi EDGAR, che sono
nei comunicati), etichettati col titolo o che lo citano (colonna extra), SOLO se il titolo dell'articolo nomina la
societa' (nome o ticker): gli altri sono articoli generici (liste, ETF, mercato) che Yahoo lega al titolo, rumore.
File: web/tnews/<TICKER>.json.

Uso:  python -m src.export.export_releases
"""
import json
import os
import re

import pandas as pd

from src.brief.release_score import _key_event
from src.paths import data, web

OUT_DIR = web("releases")
NEWS_DIR = web("tnews")
NEWS_DAYS = 30
# parole che da sole non identificano la societa' (nome "American Express" -> non basta "American")
_GENERIC = {"american", "general", "united", "first", "national", "international", "global", "the", "new", "southern",
            "western", "eastern", "northern", "public", "royal", "digital", "energy", "health", "capital", "financial",
            "realty", "group", "corporation", "company", "holdings", "technologies", "systems", "services", "trust"}
_SUFFIX = re.compile(r"(?i)[,.]?\s+(inc|corp|corporation|company|co|plc|ltd|n\.?v|s\.?a|holdings?|group|the|class [a-c])\.?$")
FORMS = ("8-K",)


def _num(v):
    return None if pd.isna(v) else int(v) if float(v).is_integer() else float(v)


def build() -> dict:
    f = pd.read_csv(data("filings_edgar.csv"), dtype=str)
    f = f[f["form"].isin(FORMS)].copy()
    sc = pd.read_csv(data("release_scores.csv"), dtype={"accessions": str}) if os.path.exists(data("release_scores.csv")) else pd.DataFrame()
    # voto per accession: una riga dei voti puo' coprire piu' 8-K dello stesso giorno (stesso voto per tutti)
    by_acc, scored_since = {}, None
    if len(sc):
        scored_since = str(sc["day"].min())
        for _, r in sc.iterrows():
            try:
                asp = json.loads(r["aspects"]) if isinstance(r["aspects"], str) and r["aspects"] else {}
            except ValueError:
                asp = {}
            try:   # riga dei fatti rifatta coi dettagli: le regole di _key_event valgono anche per i voti vecchi
                facts = _key_event(asp, json.loads(r["details"])) if isinstance(r["details"], str) else None
            except (ValueError, TypeError, KeyError):
                facts = None
            v = {"score": _num(r["score"]), "aspects": asp,
                 "facts": facts or (r["key_event"] if isinstance(r["key_event"], str) else None),
                 "reason": r["reason"] if isinstance(r["reason"], str) else None}
            for a in str(r["accessions"] or "").split(","):
                if a.strip():
                    by_acc[(r["ticker"], a.strip())] = v
    out = {}
    for tk, g in f.sort_values(["accepted", "accession"], ascending=False).groupby("ticker", sort=False):
        rows = []
        for _, r in g.iterrows():
            acc = r["accession"]
            row = {"date": r["date"], "form": r["form"],
                   "items": [i for i in str(r["items"] or "").split(",") if i and i != "nan" and i != "9.01"],
                   "url": f"https://www.sec.gov/Archives/edgar/data/{int(r['cik'])}/{acc.replace('-', '')}/{acc}-index.htm"}
            s = by_acc.get((tk, acc))
            if s and s["score"] is not None:
                row.update(s)
                rows.append(row)
        out[tk] = {"ticker": tk, "filings": rows}
    # "votati dal": data del primo 8-K votato (il giro del 26/10 ha votato anche quelli del venerdi' 23/10)
    first = min((r["date"] for d in out.values() for r in d["filings"]), default=scored_since)
    for d in out.values():
        d["scored_since"] = first
    return out


def _patterns(tk: str, name: str) -> re.Pattern:
    """Il titolo dell'articolo nomina la societa': ticker come parola maiuscola, nome senza suffissi, o la prima
    parola del nome se distintiva (Albemarle si', American no)."""
    nm = (name or "").strip()
    for _ in range(3):
        nm = _SUFFIX.sub("", nm).strip()
    alts = [r"[\s\-\u2013]+".join(map(re.escape, re.split(r"[\s\-\u2013]+", nm)))] if nm else []   # Brown-Forman = Brown Forman
    w = nm.split()[0] if nm else ""
    if len(w) >= 4 and w.lower() not in _GENERIC:
        alts.append(re.escape(w))
    pat = r"(?i:" + "|".join(alts) + r")\b|" if alts else ""
    return re.compile(pat + r"\b" + re.escape(tk) + r"\b")


def build_news(asof: pd.Timestamp | None = None) -> dict:
    files = sorted(f for f in os.listdir(data("news")) if f.startswith("news_") and f.endswith(".csv"))[-3:]
    if not files:
        return {}
    n = pd.concat([pd.read_csv(os.path.join(data("news"), f), dtype=str) for f in files], ignore_index=True)
    n = n[n["source"] != "edgar"].dropna(subset=["title", "published"])
    n["ts"] = pd.to_datetime(n["published"], utc=True, errors="coerce")
    asof = asof or n["ts"].max()
    n = n[n["ts"] >= asof - pd.Timedelta(days=NEWS_DAYS)].sort_values("ts", ascending=False)
    try:
        names = {s["ticker"]: s.get("name") for s in json.load(open(web("ranking.json"), encoding="utf-8"))["stocks"]}
    except (OSError, ValueError, KeyError):
        names = {}
    rows = {}
    for r in n.itertuples(index=False):
        tks = {r.ticker} if isinstance(r.ticker, str) else set()
        if isinstance(r.extra, str):
            tks |= {t.strip() for t in r.extra.split(",") if t.strip()}
        for tk in tks:
            if tk in names:
                rows.setdefault(tk, []).append(r)
    out = {}
    for tk, rs in rows.items():
        pat, seen, items = _patterns(tk, names.get(tk)), set(), []
        for r in rs:
            key = re.sub(r"\W+", " ", r.title.lower()).strip()
            if key in seen or not pat.search(r.title):
                continue
            seen.add(key)
            items.append({"t": r.ts.strftime("%Y-%m-%dT%H:%MZ"), "title": r.title, "pub": r.publisher if isinstance(r.publisher, str) else None,
                          "url": r.url if isinstance(r.url, str) else None})
        out[tk] = {"ticker": tk, "since": (asof - pd.Timedelta(days=NEWS_DAYS)).strftime("%Y-%m-%d"), "news": items}
    return out


def _write(out_dir: str, out: dict) -> int:
    os.makedirs(out_dir, exist_ok=True)
    n = 0
    for tk, d in out.items():
        p = os.path.join(out_dir, f"{tk}.json")
        txt = json.dumps(d, separators=(",", ":"), ensure_ascii=False)
        if os.path.exists(p) and open(p, encoding="utf-8").read() == txt:
            continue
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(txt)
        n += 1
    # titoli senza piu' notizie nella finestra: il file vecchio si toglie
    for f in os.listdir(out_dir):
        if f.endswith(".json") and f[:-5] not in out:
            os.remove(os.path.join(out_dir, f))
    return n


def main():
    out = build()
    print(f"releases/: {len(out)} titoli, {_write(OUT_DIR, out)} file riscritti")
    nw = build_news()
    print(f"tnews/: {len(nw)} titoli, {_write(NEWS_DIR, nw)} file riscritti")


if __name__ == "__main__":
    main()
