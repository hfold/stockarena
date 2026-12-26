"""
concentration.py — Segnali sul rapporto SPY/RSP (grandi contro titolo medio) per la pagina REGIME, sezione
Concentrazione (18/12/2026).

Test 2003-2026 (rapporto giornaliero, curva 10-2 di FRED):
- RSI a 14 sedute del rapporto SOTTO 30 = il titolo medio ha corso molto. Con la curva piatta (10-2 < 0.5) le grandi
  sono tornate a guidare nei 6 mesi dopo 7 volte su 9 (+2.3 punti in media); con la curva ripida (> 1.5) quasi mai.
  Quasi tutti i casi di curva piatta sono dopo il 2015 e quelli di curva ripida prima: non si separa la curva dal
  periodo, pochi casi.
- RSI SOPRA 75 = le grandi hanno corso molto: dopo, il rapporto e' andato su e giu' come una moneta, con qualunque curva.
Le statistiche si ricalcolano a ogni giro su tutta la storia: niente numeri scritti a mano.

Storico: data/history/spy_rsp_daily.csv (SPY e RSP rettificati dal 2003). I prezzi rettificati cambiano all'indietro
a ogni dividendo: si riscarica tutto quando l'ultima seduta nel file e' di oltre 35 giorni fa (come prices_long); la
parte recente viene dal price cache, riscalata alla giunzione.
"""
import os
import time

import numpy as np
import pandas as pd

from src.paths import data

HIST = data("history/spy_rsp_daily.csv")
START = "2003-05-01"                 # nascita di RSP
MAX_AGE_DAYS = 35
RSI_N, LOW, HIGH, REARM = 14, 30, 75, 50
H = 126                              # orizzonte: 6 mesi di sedute
ACTIVE = 126                         # un segnale resta "di oggi" per 6 mesi o finche' non si riarma il contrario
BANDS = [("flat", -99, 0.5), ("mid", 0.5, 1.5), ("steep", 1.5, 99)]


def _download() -> pd.DataFrame:
    import yfinance as yf
    for attempt in range(3):
        try:
            px = yf.download(["SPY", "RSP"], start=START, interval="1d", auto_adjust=True, progress=False)["Close"]
            px.index = pd.to_datetime(px.index).tz_localize(None)
            return px[["SPY", "RSP"]].dropna()
        except Exception as e:
            print(f"  concentration: download tentativo {attempt + 1} fallito: {e}")
            time.sleep(5)
    return pd.DataFrame()


def load() -> pd.DataFrame:
    if not os.path.exists(HIST):
        return pd.DataFrame()
    return pd.read_csv(HIST, index_col=0, parse_dates=True)


def update(force: bool = False) -> pd.DataFrame:
    old = load()
    if not force and len(old) and (pd.Timestamp.today() - old.index[-1]).days <= MAX_AGE_DAYS:
        return old
    px = _download()
    if len(px) < 1000:
        print("  concentration: download vuoto, tengo il file precedente")
        return old
    os.makedirs(os.path.dirname(HIST), exist_ok=True)
    px.round(4).to_csv(HIST)
    print(f"spy_rsp_daily: {len(px)} sedute, {px.index[0].date()} -> {px.index[-1].date()}")
    return px


def long_ratio(cache: pd.DataFrame | None, hist: pd.DataFrame | None = None) -> pd.Series:
    """SPY/RSP: storico prima del price cache (riscalato alla prima seduta comune), poi il cache."""
    hist = load() if hist is None else hist
    recent = pd.Series(dtype=float)
    if cache is not None and {"SPY", "RSP"} <= set(cache.columns):
        recent = (cache["SPY"].astype(float) / cache["RSP"].astype(float)).dropna()
    if not len(hist):
        return recent
    old = (hist["SPY"] / hist["RSP"]).dropna()
    if not len(recent):
        return old
    common = old.index.intersection(recent.index)
    if not len(common):
        return recent
    j = common[0]
    k = float(recent.loc[j]) / float(old.loc[j])
    return pd.concat([old[old.index < recent.index[0]] * k, recent])


def rsi(s: pd.Series, n: int = RSI_N) -> pd.Series:
    d = s.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    return 100 - 100 / (1 + up / dn.replace(0, np.nan))


def events(r: pd.Series) -> list:
    """Primo giorno sotto LOW (riarmo sopra REARM) e primo sopra HIGH (riarmo sotto REARM): (data, 'low'|'high')."""
    out, arm_lo, arm_hi = [], True, True
    for t, v in r.dropna().items():
        if arm_lo and v < LOW:
            out.append((t, "low")); arm_lo = False
        elif not arm_lo and v > REARM:
            arm_lo = True
        if arm_hi and v > HIGH:
            out.append((t, "high")); arm_hi = False
        elif not arm_hi and v < REARM:
            arm_hi = True
    return out


def band(c) -> str | None:
    if c is None or pd.isna(c):
        return None
    return next(b for b, lo, hi in BANDS if lo <= c < hi)


def curve_series() -> pd.Series:
    p = data("macro_fred.csv")
    if not os.path.exists(p):
        return pd.Series(dtype=float)
    m = pd.read_csv(p)
    s = m[m["series"] == "T10Y2Y"].set_index("date")["value"]
    s.index = pd.to_datetime(s.index)
    return s.sort_index()


def signal(cache: pd.DataFrame | None, days: int = 756, hist: pd.DataFrame | None = None,
           curve: pd.Series | None = None) -> dict | None:
    R = long_ratio(cache, hist)
    if len(R) < 400:
        return None
    r = rsi(R)
    curve = curve_series() if curve is None else curve
    cv = curve.reindex(R.index.union(curve.index)).ffill().reindex(R.index)
    idx = {t: i for i, t in enumerate(R.index)}
    ev = []
    for t, kind in events(r.iloc[RSI_N * 3:]):           # salta le prime sedute (RSI non ancora assestato)
        i = idx[t]
        f = float((R.iloc[i + H] / R.iloc[i] - 1) * 100) if i + H < len(R) else None
        c = cv.loc[t]
        run = float((R.iloc[i] / R.iloc[max(0, i - RSI_N)] - 1) * 100)      # quanto si era mosso nelle 14 sedute prima
        ev.append({"date": t.strftime("%Y-%m-%d"), "kind": kind, "rsi": round(float(r.loc[t]), 1), "run": round(run, 2),
                   "curve": None if pd.isna(c) else round(float(c), 2), "band": band(c),
                   "fwd": None if f is None else round(f, 2)})
    # statistiche: per tipo e fascia di curva, solo eventi con i 6 mesi gia' passati
    stats = {}
    for kind, good in (("low", 1), ("high", -1)):
        for b, _, _ in BANDS + [("all", 0, 0)]:
            xs = [e["fwd"] for e in ev if e["kind"] == kind and e["fwd"] is not None and (b == "all" or e["band"] == b)]
            stats[f"{kind}_{b}"] = {"n": len(xs), "avg": round(float(np.mean(xs)), 2) if xs else None,
                                   "hit": sum(1 for x in xs if np.sign(x) == good)}
    # la curva da sola: per fascia, variazione del rapporto nei 6 mesi dopo (un campione al mese, senza segnale RSI)
    fwd = (R.shift(-H) / R - 1) * 100
    smp = pd.DataFrame({"f": fwd, "b": cv.map(band)}).dropna().iloc[::21]
    for b, _, _ in BANDS:
        x = smp.loc[smp["b"] == b, "f"]
        stats[f"curve_{b}"] = {"n": int(len(x)), "avg": round(float(x.mean()), 2) if len(x) else None,
                               "up": round(float((x > 0).mean() * 100)) if len(x) else None}
    last = R.index[-1]
    cur_c = cv.iloc[-1]
    # IL SEGNALE (18/12, utente): RSI sotto 30 CON la curva piatta (10-2 < 0.5), l'unica combinazione che ha funzionato
    for e in ev:
        e["sig"] = e["kind"] == "low" and e["band"] == "flat"
    act = None
    sig = [e for e in ev if e["sig"]]
    if sig:
        e = sig[-1]
        i = idx[pd.Timestamp(e["date"])]
        if len(R) - 1 - i <= ACTIVE:
            act = dict(e, sessions=len(R) - 1 - i, since=round(float((R.iloc[-1] / R.iloc[i] - 1) * 100), 2))
    first = R.index[max(0, len(R) - days)]
    # TUTTA LA STORIA (periodo ALL del grafico): una seduta ogni 5, piu' i giorni dei segnali e l'ultima seduta
    keep = sorted(set(range(0, len(R), 5)) | {idx[pd.Timestamp(e["date"])] for e in ev} | {len(R) - 1})
    Rl, rl, cl = R.iloc[keep], r.iloc[keep], cv.iloc[keep]
    return {"asof": last.strftime("%Y-%m-%d"), "since": R.index[0].strftime("%Y-%m-%d"),
            "rsi": round(float(r.iloc[-1]), 1), "curve": None if pd.isna(cur_c) else round(float(cur_c), 2),
            "band": band(cur_c), "low": LOW, "high": HIGH, "horizon": H,
            "bands": [[b, lo, hi] for b, lo, hi in BANDS],
            "active": act, "stats": stats,
            "events": ev,
            "long": {"ratio": [[t.strftime("%Y-%m-%d"), round(float(v), 5)] for t, v in Rl.items()],
                     "rsi": [[t.strftime("%Y-%m-%d"), round(float(v), 1)] for t, v in rl.dropna().items()],
                     "curve": [[t.strftime("%Y-%m-%d"), round(float(v), 2)] for t, v in cl.dropna().items()]},
            "rsi_daily": [[t.strftime("%Y-%m-%d"), round(float(v), 1)] for t, v in r[r.index >= first].dropna().items()],
            "curve_daily": [[t.strftime("%Y-%m-%d"), round(float(v), 2)] for t, v in cv[cv.index >= first].dropna().items()]}


if __name__ == "__main__":
    import json
    import sys
    update(force="--force" in sys.argv)
    from src.rank import price_cache
    s = signal(price_cache.load() if hasattr(price_cache, "load") else None)
    print(json.dumps({k: v for k, v in (s or {}).items() if k not in ("rsi_daily", "events")}, indent=1))
