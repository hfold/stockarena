"""
export_congress.py — Genera web/politicians.json per la sezione approfondimento politici.

Statistiche di rendimento sugli ACQUISTI dei politici (House PTR), calcolate dalla data di
DEPOSITO (replicabile). Da congress_stats.compute(): classifica per politico + trade recenti.

Genera anche web/politicians/<slug>.json: un file per politico con TUTTI i suoi acquisti, per
la pagina dedicata politician.html?f=<slug> (holdings attivi + venduti in base all'intervallo).
"""
import json
import os
import re

import pandas as pd

from src.paths import web, WEB_DIR
from src.collect import congress_stats

OUT = web("politicians.json")
MAX_TRADES = 200   # trade recenti mostrati nella tab globale (i piu' nuovi)


def slug(filer: str) -> str:
    """Nome politico -> slug per il file/URL (solo alfanumerici)."""
    return re.sub(r"[^A-Za-z0-9]", "", filer)


def _export_filer_pages(res):
    """Un file per politico (tutti quelli con almeno un acquisto) con TUTTI i suoi trade. Ogni
    file e' piccolo e caricato on-demand dalla pagina politician.html, che decide attivi/venduti
    in base all'intervallo scelto. Ordino le pagine per alpha 3m (le piu' rilevanti prima)."""
    buys_by_filer = {}
    for t in res["per_trade"]:
        buys_by_filer.setdefault(t["filer"], []).append(t)

    def a3(f):
        d = f.get("3m")
        return d["alpha"] if (d and d.get("alpha") is not None) else -1e9
    ordinati = sorted(res["per_filer"], key=a3, reverse=True)

    out_dir = os.path.join(WEB_DIR, "politicians")
    os.makedirs(out_dir, exist_ok=True)
    pages = []
    for f in ordinati:
        filer = f["filer"]
        buys = buys_by_filer.get(filer)
        if not buys:
            continue                       # nessun acquisto tracciato -> niente pagina
        payload = {"filer": filer, "stats": {tf: f.get(tf) for tf in res["timeframes"]},
                   "stats_txn": f.get("by_txn"),          # le stesse dalla data dell'operazione
                   "timeframes": res["timeframes"], "trades": buys}
        with open(os.path.join(out_dir, f"{slug(filer)}.json"), "w") as fh:
            json.dump(payload, fh, separators=(",", ":"))
        pages.append(filer)
    return pages


def main():
    res = congress_stats.compute()
    # limito i trade ai piu' recenti (gia' ordinati per filed_date desc)
    trades = res["per_trade"][:MAX_TRADES]
    pages = _export_filer_pages(res)
    data = {
        "updated": pd.Timestamp.today().strftime("%Y-%m-%d"),
        "n_trades": len(res["per_trade"]),
        "n_filers": len(res["per_filer"]),
        "timeframes": res["timeframes"],   # ['1m','3m','6m','1y']
        "overall": res["overall"],         # statistica COLLETTIVA per timeframe (+ alpha vs SPY)
        "overall_txn": res["overall_txn"], # la stessa dalla data dell'OPERAZIONE (non replicabile)
        "filers": res["per_filer"],        # classifica per politico, per timeframe
        "trades": trades,                  # trade recenti (con rets per timeframe)
        "pages": [slug(f) for f in pages], # politici con pagina dedicata (slug)
    }
    os.makedirs(WEB_DIR, exist_ok=True)
    with open(OUT, "w") as f:
        json.dump(data, f, separators=(",", ":"))
    print(f"Salvato {OUT}: {len(res['per_filer'])} politici, {len(res['per_trade'])} trade.")
    print(f"  pagine dedicate per politico: {len(pages)}")


if __name__ == "__main__":
    main()
