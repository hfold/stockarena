"""
export_buyback.py — Genera web/buyback.json per la sezione approfondimento buyback.

Statistiche di rendimento sugli annunci di buyback: collettiva + per azienda, finestre
1m/2m/3m/6m con alpha vs SPY. Da buyback_stats.compute().
"""
import json
import math
import os

import pandas as pd

from src.paths import web, WEB_DIR
from src.collect import buyback_stats

OUT = web("buyback.json")


def _clean(o):
    """Converte i NaN/Infinity (float) in None: JSON.parse del browser RIFIUTA NaN/Infinity
    (non sono JSON validi), e un solo NaN nel file blocca TUTTO il render della pagina."""
    if isinstance(o, float):
        return None if (math.isnan(o) or math.isinf(o)) else o
    if isinstance(o, dict):
        return {k: _clean(v) for k, v in o.items()}
    if isinstance(o, list):
        return [_clean(v) for v in o]
    return o


def main():
    res = buyback_stats.compute()
    tickers = [t for t in res["per_ticker"] if any(t.get(tf) for tf in res["timeframes"])]
    data = {
        "updated": pd.Timestamp.today().strftime("%Y-%m-%d"),
        "n_tickers": len(tickers),
        "timeframes": res["timeframes"],
        "overall": res["overall"],
        "tickers": tickers,
        # cronologia caso-per-caso (tab RECENT), come per i politici
        "recent": res.get("recent", []),
    }
    os.makedirs(WEB_DIR, exist_ok=True)
    with open(OUT, "w") as f:
        # allow_nan=False: se un NaN sfugge al _clean, FALLISCE qui invece di scrivere un JSON
        # che il browser non puo' parsare (fail-fast > pagina muta in produzione).
        json.dump(_clean(data), f, separators=(",", ":"), allow_nan=False)
    print(f"Salvato {OUT}: {len(tickers)} aziende con annunci buyback.")


if __name__ == "__main__":
    main()
