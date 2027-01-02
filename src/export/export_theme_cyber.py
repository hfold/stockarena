"""
export_theme_cyber.py — Dati del tema CYBERSECURITY della pagina MACRO THEMES (web/theme_cyber.html, 02/01/2027).

Domanda del tema (web/themes.json): attacchi fatti con l'AI e sicurezza degli agenti; la spesa in sicurezza cresce piu'
del resto del software? E quanto e' gia' nel prezzo?

CONTENUTO
  prezzi    ETF della sicurezza (HACK dal 2014, CIBR dal 2015, BUG dal 2019) contro software (IGV), tecnologia (XLK) e
            S&P 500 (SPY), prezzi settimanali aggiustati (yfinance).
  corsa     forza relativa a 12 mesi di HACK su SPY, mese per mese, e cosa e' successo nei 12 mesi dopo per fasce
            (misurato: piu' e' alta la corsa, peggio va l'anno dopo; la fascia oltre +20% ha pochissimi episodi).
            Corse di un mese (+15% in 21 sedute, a distanza di almeno 63) e cosa e' successo dopo.
  ipervenduto  regola degli ETF di settore (RSI 14 < 30 o 2,5 deviazioni sotto la media a 20 giorni) su HACK: cosa e'
            successo dopo (su HACK non da' vantaggio su SPY: 24 episodi dal 2014).
  crescita  ricavi dai bilanci EDGAR (data/fundamentals_pit) dei titoli della sicurezza nell'S&P 500 contro il resto del
            software dell'S&P (sotto-industrie Application e Systems Software): crescita mediana a/a e margine operativo
            mediano, trimestre per trimestre.
  titoli    paniere di titoli della sicurezza (anche fuori S&P 500): rendimenti, distanza dal massimo e dalla media a 200
            sedute, RSI; per quelli dell'S&P il ranking (target degli analisti, prezzo/ricavi, percentili dei fattori) e la
            crescita dei ricavi dell'ultimo trimestre.
  notizie   titoli delle notizie sulla sicurezza informatica degli ultimi 45 giorni (data/news).
  lettura   testo datato scritto in sessione (READING).

ATTENZIONE: il paniere e' fatto con le aziende di oggi (CyberArk, comprata da Palo Alto, manca): per la storia si usano
gli ETF, che non hanno questo difetto.

Uso:  python -m src.export.export_theme_cyber      -> web/theme_cyber.json   (scarica i prezzi: lanciare a mano)
"""
import glob
import json
import os
import re

import numpy as np
import pandas as pd

from src.paths import data, ROOT_DIR

# (ticker, nome) — sicurezza pura o quasi; i titoli dell'S&P 500 hanno anche ranking e bilanci
BASKET = [("PANW", "Palo Alto Networks"), ("CRWD", "CrowdStrike"), ("FTNT", "Fortinet"), ("ZS", "Zscaler"),
          ("NET", "Cloudflare"), ("OKTA", "Okta"), ("S", "SentinelOne"), ("CHKP", "Check Point"), ("QLYS", "Qualys"),
          ("TENB", "Tenable"), ("RPD", "Rapid7"), ("VRNS", "Varonis"), ("GEN", "Gen Digital"), ("AKAM", "Akamai")]
ETFS = [("HACK", "HACK"), ("CIBR", "CIBR"), ("BUG", "BUG"), ("IGV", "IGV"), ("XLK", "XLK"), ("SPY", "SPY")]
CYBER_SP = ["PANW", "CRWD", "FTNT", "OKTA", "GEN"]                 # sicurezza nell'S&P 500 (Akamai e' per meta' rete)
SOFT_SUBS = ["Application Software", "Systems Software"]
START = "2014-11-01"
NEWS_RE = r"cyber|\bhack(?:s|ed|er|ers|ing)?\b|breach|ransomware|malware|phishing|Artex|Unit 42|CrowdStrike|Palo Alto Net|Fortinet|Zscaler|Okta|SentinelOne|Cloudflare"
NEWS_NOT = r"hackathon|growth hack|life ?hack"
# fasce della forza relativa a 12 mesi (HACK su SPY, %)
BANDS = [(-1e9, -10, "lag"), (-10, 0, "flat"), (0, 10, "ahead"), (10, 20, "run"), (20, 1e9, "extreme")]
READING = {
    "date": "2027-01-02",
    "en": "The theme is real: in December 2026 attacks built with AI tools (above all Artex, a testing tool that "
          "criminals copied) hit US states and agencies, banks and hospitals in Asia and Google's Gemini code, and "
          "security budgets are rising (Gartner: 276 bn in 2027, +11.6%). But the price already runs ahead of it: HACK "
          "is about 85 points above the S&P 500 over 12 months, more than three times the previous record (January 2021), almost "
          "every stock sits above the analysts' target, and revenue grows far less than the price. In the history, the "
          "higher the 12-month lead, the worse the following year against the S&P 500; the sector-ETF oversold rule "
          "gives no edge here. A theme to follow, not to chase after a run like this one.",
    "it": "Il tema e' vero: a dicembre 2026 attacchi costruiti con strumenti di AI (soprattutto Artex, uno strumento di "
          "test copiato dai criminali) hanno colpito stati ed enti americani, banche e ospedali in Asia e il codice di "
          "Gemini di Google, e i budget per la sicurezza crescono (Gartner: 276 mld nel 2027, +11,6%). Ma il prezzo e' "
          "gia' molto avanti: HACK e' circa 85 punti sopra l'S&P 500 a 12 mesi, oltre tre volte il record precedente (gennaio "
          "2021), quasi tutti i titoli stanno sopra il target degli analisti e i ricavi crescono molto meno del prezzo. "
          "Nella storia, piu' e' alto il vantaggio a 12 mesi, peggio va l'anno dopo contro l'S&P 500; la regola "
          "dell'ipervenduto degli ETF di settore qui non da' vantaggio. Un tema da seguire, non da inseguire dopo una "
          "corsa cosi'.",
}


def _r(v, n=1):
    return None if v is None or not np.isfinite(v) else round(float(v), n)


def download() -> pd.DataFrame:
    import yfinance as yf
    tks = [t for t, _ in BASKET] + [t for t, _ in ETFS]
    px = yf.download(tks, start=START, auto_adjust=True, progress=False, threads=True)["Close"]
    return px.dropna(how="all")


def rsi14(s: pd.Series) -> pd.Series:
    d = s.diff()
    up = d.clip(lower=0).ewm(alpha=1 / 14, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / 14, adjust=False).mean()
    return 100 - 100 / (1 + up / dn)


def weekly(px: pd.DataFrame) -> dict:
    w = px[[t for t, _ in ETFS]].resample("W-FRI").last()
    w = w[w.index >= "2015-01-01"]
    w.iloc[-1] = px[[t for t, _ in ETFS]].ffill().iloc[-1]          # ultima settimana: ultima seduta
    d = list(w.index.strftime("%Y-%m-%d"))
    d[-1] = px.index[-1].strftime("%Y-%m-%d")
    return {"d": d, **{t: [_r(v, 3) for v in w[t]] for t, _ in ETFS}}


def band_of(v):
    return None if v is None or not np.isfinite(v) else next(b for lo, hi, b in BANDS if lo <= v < hi)


def run_history(px: pd.DataFrame) -> dict:
    """Forza relativa a 12 mesi (HACK / SPY) a fine mese e rendimenti dei 6 e 12 mesi dopo, per fascia."""
    m = px[["HACK", "SPY", "IGV"]].resample("ME").last().dropna(subset=["HACK", "SPY"])
    rel = ((m.HACK / m.HACK.shift(12)) / (m.SPY / m.SPY.shift(12)) - 1) * 100
    rel_sw = ((m.IGV / m.IGV.shift(12)) / (m.SPY / m.SPY.shift(12)) - 1) * 100
    f6 = ((m.HACK.shift(-6) / m.HACK) / (m.SPY.shift(-6) / m.SPY) - 1) * 100
    f12 = ((m.HACK.shift(-12) / m.HACK) / (m.SPY.shift(-12) / m.SPY) - 1) * 100
    a12 = (m.HACK.shift(-12) / m.HACK - 1) * 100
    rows = []
    for d in m.index:
        if not np.isfinite(rel[d]):
            continue
        rows.append({"m": d.strftime("%Y-%m"), "rel": _r(rel[d]), "rel_sw": _r(rel_sw[d]), "band": band_of(rel[d]),
                     "f6": _r(f6[d]), "f12": _r(f12[d]), "a12": _r(a12[d])})
    stats = {}
    for _, _, b in BANDS:
        xs = [r for r in rows if r["band"] == b and r["f12"] is not None]
        if not xs:
            continue
        ep = sum(1 for k, r in enumerate(rows) if r["band"] == b and r["f12"] is not None
                 and (k == 0 or rows[k - 1]["band"] != b))
        stats[b] = {"n": len(xs), "episodes": ep, "f6": _r(float(np.median([r["f6"] for r in xs if r["f6"] is not None]))),
                    "f12": _r(float(np.median([r["f12"] for r in xs]))), "pos12": _r(100 * float(np.mean([r["f12"] > 0 for r in xs])), 0),
                    "a12": _r(float(np.median([r["a12"] for r in xs])))}
    xs = [r for r in rows if r["f12"] is not None]
    stats["all"] = {"n": len(xs), "f12": _r(float(np.median([r["f12"] for r in xs]))),
                    "f6": _r(float(np.median([r["f6"] for r in xs if r["f6"] is not None]))),
                    "pos12": _r(100 * float(np.mean([r["f12"] > 0 for r in xs])), 0), "a12": _r(float(np.median([r["a12"] for r in xs])))}
    prev = max((r["rel"] for r in rows if r["m"] < "2026-01"), default=None)
    prev_m = next((r["m"] for r in rows if r["rel"] == prev), None)
    return {"rows": rows, "stats": stats, "record_before_2026": prev, "record_before_2026_m": prev_m}


def surges(px: pd.DataFrame, th: float = 0.15) -> list:
    h, s = px["HACK"].dropna(), px["SPY"]
    s = s.reindex(h.index).ffill()
    r21 = h / h.shift(21) - 1
    out, last = [], -999
    for i in range(len(h)):
        if r21.iloc[i] >= th and i - last > 63:
            last = i
            f = lambda k: _r((h.iloc[i + k] / h.iloc[i] - 1) * 100) if i + k < len(h) else None
            x = lambda k: _r(((h.iloc[i + k] / h.iloc[i]) / (s.iloc[i + k] / s.iloc[i]) - 1) * 100) if i + k < len(h) else None
            out.append({"d": h.index[i].strftime("%Y-%m-%d"), "run": _r(r21.iloc[i] * 100), "a63": f(63), "x63": x(63),
                        "a126": f(126), "x126": x(126), "a252": f(252), "x252": x(252)})
    return out


def oversold(px: pd.DataFrame) -> dict:
    h, s = px["HACK"].dropna(), px["SPY"]
    s = s.reindex(h.index).ffill()
    rsi = rsi14(h)
    z = (h - h.rolling(20).mean()) / h.rolling(20).std()
    sig = (rsi < 30) | (z < -2.5)
    ev, last = [], -999
    for i in range(len(h)):
        if sig.iloc[i] and i - last > 20:
            ev.append(i)
        if sig.iloc[i]:
            last = i
    fa = lambda i, k: (h.iloc[i + k] / h.iloc[i] - 1) * 100
    fx = lambda i, k: ((h.iloc[i + k] / h.iloc[i]) / (s.iloc[i + k] / s.iloc[i]) - 1) * 100
    done = [i for i in ev if i + 63 < len(h)]
    base = [(h.iloc[i + 63] / h.iloc[i] - 1) * 100 for i in range(len(h) - 63)]
    basex = [((h.iloc[i + 63] / h.iloc[i]) / (s.iloc[i + 63] / s.iloc[i]) - 1) * 100 for i in range(len(h) - 63)]
    med = lambda xs: _r(float(np.median(xs))) if xs else None
    ma200 = h.rolling(200).mean()
    return {"n": len(done), "last": h.index[ev[-1]].strftime("%Y-%m-%d") if ev else None,
            "a21": med([fa(i, 21) for i in done]), "a63": med([fa(i, 63) for i in done]),
            "x21": med([fx(i, 21) for i in done]), "x63": med([fx(i, 63) for i in done]),
            "pos63": _r(100 * float(np.mean([fa(i, 63) > 0 for i in done])), 0) if done else None,
            "xpos63": _r(100 * float(np.mean([fx(i, 63) > 0 for i in done])), 0) if done else None,
            "base_a63": med(base), "base_x63": med(basex), "base_pos63": _r(100 * float(np.mean([v > 0 for v in base])), 0),
            "now": {"rsi": _r(rsi.iloc[-1]), "z": _r(z.iloc[-1], 2), "ma200": _r((h.iloc[-1] / ma200.iloc[-1] - 1) * 100)}}


def growth() -> dict:
    """Ricavi dai bilanci EDGAR: sicurezza dell'S&P contro il resto del software dell'S&P (mediana dei titoli)."""
    from src.collect import fundamentals_pit as FP
    from src.export.export_theme_memory import company, metrics
    con = pd.read_csv(data("sp500_constituents.csv"))
    con["t"] = con["Symbol"].str.replace(".", "-", regex=False)
    soft = [t for t in con[con["GICS Sub-Industry"].isin(SOFT_SUBS)]["t"] if t not in CYBER_SP]
    tks = CYBER_SP + soft
    pit = FP.load(tks)
    per = {}
    for tk in tks:
        d = pit[pit["ticker"] == tk]
        if len(d):
            q = company(tk, d)
            if len(q) >= 5:
                per[tk] = metrics(q)
    def med(group, key):
        qs = sorted({q for t in group if t in per for q in per[t]["q"]})
        out = {}
        for q in qs:
            v = [per[t][key][per[t]["q"].index(q)] for t in group if t in per and q in per[t]["q"]]
            v = [x for x in v if x is not None]
            if len(v) >= 3:
                out[q] = _r(float(np.median(v)))
        return out
    cy, sw = med(CYBER_SP, "yoy"), med(soft, "yoy")
    qs = sorted(q for q in set(cy) | set(sw) if q >= "2016Q1")
    last = {t: {"q": per[t]["q"][-1], "yoy": per[t]["yoy"][-1], "om": per[t]["om"][-1]} for t in per}
    return {"q": qs, "cyber_yoy": [cy.get(q) for q in qs], "soft_yoy": [sw.get(q) for q in qs],
            "cyber_om": [med(CYBER_SP, "om").get(q) for q in qs], "soft_om": [med(soft, "om").get(q) for q in qs],
            "cyber": [t for t in CYBER_SP if t in per], "soft": [t for t in soft if t in per], "last": last}


def stocks(px: pd.DataFrame, gr: dict) -> list:
    rk = pd.read_csv(data("sp500_factor_ranking.csv")).set_index("ticker")
    out = []
    for tk, name in BASKET:
        if tk not in px.columns:
            continue
        s = px[tk].dropna()
        if len(s) < 260:
            continue
        p = s.iloc[-1]
        r = lambda k: _r((p / s.iloc[-1 - k] - 1) * 100) if len(s) > k else None
        ytd = s[s.index < f"{s.index[-1].year}-01-01"]
        row = {"tk": tk, "name": name, "sp": tk in rk.index, "price": _r(p, 2), "r21": r(21), "r63": r(63), "r126": r(126),
               "r252": r(252), "ytd": _r((p / ytd.iloc[-1] - 1) * 100) if len(ytd) else None,
               "hi": _r((p / s.iloc[-252:].max() - 1) * 100), "ma200": _r((p / s.iloc[-200:].mean() - 1) * 100),
               "rsi": _r(rsi14(s).iloc[-1], 0)}
        if tk in rk.index:
            x = rk.loc[tk]
            row.update({"tp": _r(x["tp_upside"] * 100) if pd.notna(x["tp_upside"]) else None, "n_an": int(x["n_analysts"]) if pd.notna(x["n_analysts"]) else None,
                        "ps": _r(x["priceToSalesTrailing12Months"]) if pd.notna(x["priceToSalesTrailing12Months"]) else None,
                        "mom_p": _r(x["momentum_p"], 0), "val_p": _r(x["value_p"], 0), "grw_p": _r(x["growth_p"], 0), "score": _r(x["score"], 0)})
        lg = gr["last"].get(tk)
        if lg:
            row.update({"rev_q": lg["q"], "rev_yoy": lg["yoy"], "om": lg["om"]})
        out.append(row)
    return out


def news(days: int = 45, n: int = 24) -> list:
    fs = sorted(glob.glob(data(os.path.join("news", "news_*.csv"))))[-3:]
    if not fs:
        return []
    d = pd.concat([pd.read_csv(f) for f in fs], ignore_index=True)
    d["pub"] = pd.to_datetime(d["published"], errors="coerce", utc=True)
    d = d[d["pub"] >= d["pub"].max() - pd.Timedelta(days=days)]
    t = d["title"].fillna("")
    d = d[t.str.contains(NEWS_RE, case=False, regex=True) & ~t.str.contains(NEWS_NOT, case=False, regex=True)]
    d["k"] = d["title"].str.lower().str.replace(r"[^a-z0-9 ]", "", regex=True).str[:70]
    d = d.sort_values("pub", ascending=False).drop_duplicates("k")
    return [{"d": r.pub.strftime("%Y-%m-%d"), "title": r.title, "pub": r.publisher if isinstance(r.publisher, str) else "",
             "url": r.url if isinstance(r.url, str) else "", "tk": r.ticker if isinstance(r.ticker, str) else ""}
            for r in d.head(n).itertuples()]


def build() -> dict:
    px = download()
    rh = run_history(px)
    h, s = px["HACK"].dropna(), px["SPY"].dropna()
    rel_now = ((h.iloc[-1] / h.iloc[-253]) / (s.iloc[-1] / s.iloc[-253]) - 1) * 100
    igv = px["IGV"].dropna()
    rel_sw_now = ((igv.iloc[-1] / igv.iloc[-253]) / (s.iloc[-1] / s.iloc[-253]) - 1) * 100
    gr = growth()
    st = stocks(px, gr)
    sp = [x for x in st if x.get("tp") is not None]
    return {"asof": px.index[-1].strftime("%Y-%m-%d"), "weekly": weekly(px), "run": rh, "surges": surges(px), "oversold": oversold(px),
            "now": {"rel12": _r(rel_now), "band": band_of(rel_now), "rel12_sw": _r(rel_sw_now),
                    "above_target": sum(1 for x in sp if x["tp"] < 0), "n_target": len(sp),
                    "near_high": sum(1 for x in st if x["hi"] is not None and x["hi"] > -5), "n": len(st),
                    "med_r21": _r(float(np.median([x["r21"] for x in st if x["r21"] is not None])))},
            "growth": gr, "stocks": st, "news": news(), "reading": READING}


def main():
    out = build()
    with open(os.path.join(ROOT_DIR, "web", "theme_cyber.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, separators=(",", ":"))
    n = out["now"]
    print(f"theme_cyber.json al {out['asof']}: HACK su SPY a 12 mesi {n['rel12']}% (fascia {n['band']}; software {n['rel12_sw']}%), "
          f"sopra il target {n['above_target']}/{n['n_target']}, vicino al massimo {n['near_high']}/{n['n']}")
    print("  dopo le fasce (HACK su SPY nei 12 mesi dopo):", json.dumps(out["run"]["stats"]))
    print("  ipervenduto:", json.dumps({k: v for k, v in out["oversold"].items() if k != "now"}), "oggi", out["oversold"]["now"])
    g = out["growth"]
    print(f"  crescita ricavi mediana ultimi trimestri: sicurezza {g['cyber_yoy'][-4:]} software {g['soft_yoy'][-4:]} ({g['q'][-4:]})")
    print(f"  notizie: {len(out['news'])}, titoli: {len(out['stocks'])}")


if __name__ == "__main__":
    main()
