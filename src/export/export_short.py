"""export_short.py — Genera web/short.json per la sezione SHORT WARNING (faccia bearish smart money).

Stessa struttura dati delle altre sezioni smart money (insider/buyback): event study collettivo
per timeframe 1m/2m/3m/6m + raggruppamento per azienda, piu' la cronologia recent (caso per caso).
"""
import json
import os

import pandas as pd

from src.paths import web, WEB_DIR
from src.collect import short_stats

OUT = web("short.json")


def main():
    res = short_stats.compute()
    data = {"updated": pd.Timestamp.today().strftime("%Y-%m-%d"),
            "n_active": res["n_active"],
            "timeframes": res["timeframes"],
            "overall": res["overall"],
            "tickers": res["per_ticker"],
            "recent": res["recent"]}
    os.makedirs(WEB_DIR, exist_ok=True)
    with open(OUT, "w") as f:
        json.dump(data, f, separators=(",", ":"))
    print(f"Salvato {OUT}: {len(res['per_ticker'])} aziende, {len(res['recent'])} spike recenti.")


if __name__ == "__main__":
    main()
