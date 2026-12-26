"""
export_insider.py — Genera web/insider.json per la sezione approfondimento insider.

Statistiche di rendimento sugli acquisti insider (Form 4): collettiva (gli insider buy in media
battono il mercato?) + per azienda (su quali titoli gli acquisti insider rendono di piu'),
su finestre 1m/2m/3m/6m con alpha vs SPY. Da insider_stats.compute().
"""
import json
import os

import pandas as pd

from src.paths import web, WEB_DIR
from src.collect import insider_stats

OUT = web("insider.json")


def main():
    res = insider_stats.compute()
    # per_ticker: tengo solo aziende con almeno un timeframe maturo, ordinabile nel frontend
    tickers = [t for t in res["per_ticker"]
               if any(t.get(tf) for tf in res["timeframes"])]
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
        json.dump(data, f, separators=(",", ":"))
    print(f"Salvato {OUT}: {len(tickers)} aziende con acquisti insider.")


if __name__ == "__main__":
    main()
