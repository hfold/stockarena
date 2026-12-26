"""
factor_raw_history.py — Storico giornaliero dei VALORI GREZZI dei fattori (18/12/2026, chiesto dall'utente).

ranking_history.csv conserva solo i punteggi 0-100. Qui, per ogni seduta e titolo, le misure da cui nascono
(P/E, P/B, P/S, utile sulla capitalizzazione oggi e storico, ROE, ROA, margine, passivita'/patrimonio, rendimenti a
12 e 6 mesi, volatilita', calo massimo, crescita dei ricavi e sua oscillazione, upside, prezzo obiettivo, prezzo,
numero di analisti), col settore di quel giorno. Serve alla pagina del titolo: col selettore "Punteggi del" su una
seduta passata, i tooltip dei fattori mostrano i valori di QUELLA seduta e le mediane di allora.

Parte dal 18/12/2026: le sedute prima non si salvano (si potrebbero ricostruire dal 4/12 con
input_history.inputs_on, deciso di no). Un file al mese: data/history/factor_raw_YYYY-MM.csv (~80 KB a seduta).
Idempotente: una seduta gia' registrata viene sostituita.

Uso:  python -m src.rank.factor_raw_history            # registra la seduta corrente dai file del giro
"""
import glob
import os

import numpy as np
import pandas as pd

from src.paths import data

DIR = data("history")
# nome nel file -> colonna del ranking (factor_ranking.rank)
COLS = ["trailingPE", "priceToBook", "priceToSalesTrailing12Months", "ey_current", "ey_hist_median",
        "returnOnEquity", "returnOnAssets", "profitMargins", "debtToEquity",
        "momentum_12m", "momentum_6m", "volatility", "max_drawdown", "growth_wmean", "growth_consistency",
        "upside", "target_price", "price", "n_analysts"]


def _path(day: str) -> str:
    return os.path.join(DIR, f"factor_raw_{day[:7]}.csv")


def snapshot(ranking: pd.DataFrame, day: str) -> pd.DataFrame:
    out = pd.DataFrame({"date": day, "ticker": ranking["ticker"].values,
                        "sector": ranking["GICS Sector"].values if "GICS Sector" in ranking else None})
    for c in COLS:
        v = pd.to_numeric(ranking[c], errors="coerce") if c in ranking else pd.Series(np.nan, index=ranking.index)
        out[c] = v.replace([np.inf, -np.inf], np.nan).round(4).values
    return out


def append(ranking: pd.DataFrame, day: str, verbose: bool = True) -> int:
    """Registra la seduta `day` (sostituisce se c'e' gia')."""
    snap = snapshot(ranking, day)
    p = _path(day)
    os.makedirs(DIR, exist_ok=True)
    old = pd.read_csv(p, dtype={"date": str}) if os.path.exists(p) else None
    out = pd.concat([old[old["date"] != day], snap], ignore_index=True) if old is not None else snap
    out.sort_values(["date", "ticker"]).to_csv(p, index=False)
    if verbose:
        print(f"  factor_raw_history: {len(snap)} titoli per {day} ({os.path.basename(p)})")
    return len(snap)


def load(since: str | None = None) -> pd.DataFrame:
    files = sorted(glob.glob(os.path.join(DIR, "factor_raw_*.csv")))
    if since:
        files = [f for f in files if os.path.basename(f)[11:18] >= since[:7]]
    if not files:
        return pd.DataFrame(columns=["date", "ticker", "sector", *COLS])
    d = pd.concat([pd.read_csv(f, dtype={"date": str}) for f in files], ignore_index=True)
    return d[d["date"] >= since] if since else d


def main():
    """Seduta corrente dai file del giro (ranking + fondamentali EDGAR per ROA, margine e passivita'/patrimonio, che
    il CSV del ranking non porta). Il giro normale registra da factor_ranking, con tutte le colonne in memoria."""
    from src.rank import price_cache
    r = pd.read_csv(data("sp500_factor_ranking.csv"))
    f = pd.read_csv(data("fundamentals_edgar.csv"), usecols=["ticker", "roa", "profit_margin", "debt_to_equity"])
    f = f.drop_duplicates("ticker", keep="last").rename(columns={"roa": "returnOnAssets", "profit_margin": "profitMargins",
                                                                 "debt_to_equity": "debtToEquity"})
    r = r.merge(f, on="ticker", how="left")
    day = price_cache.load().index.max().strftime("%Y-%m-%d")
    append(r, day)


if __name__ == "__main__":
    main()
