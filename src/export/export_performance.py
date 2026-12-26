"""
export_performance.py — Indicatori di performance per la pagina STOCKS (web/performance.json).

Per ogni azione del ranking e per gli ETF del sito (indici, settori, estero, obbligazioni, materie prime, dollaro):
rendimenti a 1 seduta, 1 settimana, 1/3 mesi, da inizio anno, 1 e 3 anni (totali, prezzi rettificati per i
dividendi), differenza da SPY a 1 anno, volatilita' annua e perdita massima dell'ultimo anno, rendimento per unita'
di rischio, distanza dal massimo di 52 settimane, sopra/sotto la media a 200 sedute, RSI14.

Fonte: il price cache (chiusure giornaliere dal 12/2020), nessun download. ETF: universo e classe dal modulo degli
ETF di settore (sector_etf_portfolio: ETF_SECTOR, OTHER_ETF_LABEL, ETF_CLASS), cosi' la lista sta in un posto solo.
Nel sito un ETF si apre nella vista ETF della pagina REGIME (stock.html reindirizza: ETF_PAGES), che ha il grafico
colorato per regime: SOXX resta fuori perche' quella pagina non lo mostra (SMH copre i semiconduttori).

Uso:  python -m src.export.export_performance
"""
import json
import os

import numpy as np
import pandas as pd

from src.paths import data, WEB_DIR
from src.rank import price_cache
from src.portfolio.sector_etf_portfolio import ETF_SECTOR, OTHER_ETF_LABEL, ETF_CLASS, _rsi

OUT = os.path.join(WEB_DIR, "performance.json")
WINDOWS = {"r1d": 1, "r1w": 5, "r1m": 21, "r3m": 63, "r1y": 252, "r3y": 756}
CLASSES = ["stock", "index", "sector", "international", "bond", "commodity", "currency"]


def etf_info() -> dict:
    """{ticker: (classe, etichetta)} degli ETF mostrati nella pagina."""
    out = {t: ("sector", f"Sector: {ETF_SECTOR[t]}") for t in ETF_SECTOR}
    out.update({t: (ETF_CLASS[t], OTHER_ETF_LABEL[t]) for t in OTHER_ETF_LABEL})
    return out


def metrics(p: pd.Series, spy_r1y: float | None = None) -> dict:
    """Indicatori da una serie di chiusure (indice = sedute). None dove la storia non basta."""
    p = p.dropna().astype(float)
    if len(p) < 2:
        return {}
    last = float(p.iloc[-1])
    r = lambda n: round(last / float(p.iloc[-1 - n]) - 1, 4) if len(p) > n and p.iloc[-1 - n] > 0 else None
    out = {k: r(n) for k, n in WINDOWS.items()}
    prev_year = p[p.index.year < p.index[-1].year]
    out["ytd"] = round(last / float(prev_year.iloc[-1]) - 1, 4) if len(prev_year) else None
    y = p.iloc[-253:]
    ret = y.pct_change().dropna()
    full = len(p) > 252
    out["vol"] = round(float(ret.std() * np.sqrt(252)), 4) if full else None
    out["mdd"] = round(float((y / y.cummax() - 1).min()), 4) if full else None
    out["rv"] = round(out["r1y"] / out["vol"], 2) if out["r1y"] is not None and out["vol"] else None
    out["vs_spy"] = round(out["r1y"] - spy_r1y, 4) if out["r1y"] is not None and spy_r1y is not None else None
    out["from_high"] = round(last / float(y.max()) - 1, 4) if full else None
    if len(p) >= 200:
        ma = float(p.iloc[-200:].mean())
        out["ma200"] = round(last / ma - 1, 4)
    else:
        out["ma200"] = None
    rsi = _rsi(p).iloc[-1] if len(p) > 15 else np.nan
    out["rsi"] = round(float(rsi), 1) if pd.notna(rsi) else None
    return out


def build() -> dict:
    cache = price_cache.load()
    rk = pd.read_csv(data("sp500_factor_ranking.csv"), usecols=["ticker", "Security", "GICS Sector"])
    spy = metrics(cache["SPY"]) if "SPY" in cache.columns else {}
    rows = []
    for _, r in rk.iterrows():
        if r["ticker"] in cache.columns:
            rows.append({"ticker": r["ticker"], "cls": "stock", **metrics(cache[r["ticker"]], spy.get("r1y"))})
    for t, (cls, label) in sorted(etf_info().items()):
        if t in cache.columns:
            rows.append({"ticker": t, "cls": cls, "name": label, **metrics(cache[t], spy.get("r1y"))})
    asof = cache.index[-1].strftime("%Y-%m-%d") if len(cache) else None
    return {"meta": {"asof": asof, "classes": CLASSES, "count": len(rows)}, "rows": rows}


def main():
    out = build()
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(out, f, separators=(",", ":"))
    n = pd.Series([r["cls"] for r in out["rows"]]).value_counts().to_dict()
    print(f"performance.json: {out['meta']['count']} strumenti al {out['meta']['asof']} {n}, "
          f"{os.path.getsize(OUT) / 1e3:.0f} KB")


if __name__ == "__main__":
    main()
