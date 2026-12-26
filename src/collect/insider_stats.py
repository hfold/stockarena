"""
insider_stats.py — Statistiche di rendimento sugli acquisti INSIDER (Form 4).

Legge lo storico insider_trades.csv e, per ogni ACQUISTO (code P), calcola il rendimento su
finestre fisse 1m/2m/3m/6m dalla data di filing. A differenza dei politici NON c'e' ritardo di
deposito: il Form 4 esce entro ~2gg dalla transazione, quindi filed_date ~= data reale.

Aggregazione (scelta utente): COLLETTIVA (gli insider buy in media battono il mercato?) +
per AZIENDA (su quali titoli gli acquisti insider rendono di piu'). Alpha vs SPY su ogni finestra.
Solo BUY. Prezzi dal price cache.
"""
import pandas as pd

from src.paths import data
from src.rank import price_cache

TRADES = data("insider_trades.csv")
TIMEFRAMES = {"1m": 30, "2m": 61, "3m": 91, "6m": 182}
MIN_VALUE = 50_000     # ignora micro-acquisti sotto $50k (rumore)


def _price_on_or_after(series, day):
    s = series[series.index >= day]
    return float(s.iloc[0]) if len(s) else None


def _stats(rets, alphas, effects=None):
    if not rets:
        return None
    d = {"n": len(rets), "avg": round(sum(rets) / len(rets), 1),
         "hit": round(sum(1 for x in rets if x > 0) / len(rets) * 100, 0)}
    if alphas:
        d["alpha"] = round(sum(alphas) / len(alphas), 1)
        d["beat"] = round(sum(1 for x in alphas if x > 0) / len(alphas) * 100, 0)
    if effects:
        # EVENT STUDY: effetto = ALPHA post - ALPHA pre (vs SPY, stessa durata). Market-neutral.
        # Isola l'effetto insider dal trend di base: se il titolo ACCELERA dopo l'acquisto
        # (effect>0) il segnale insider aggiunge; se andava gia' cosi' e' solo trend.
        d["effect"] = round(sum(effects) / len(effects), 1)
    return d


def compute(cache=None) -> dict:
    """{'overall':{tf:stats}, 'per_ticker':[...], 'timeframes':[...]}."""
    try:
        df = pd.read_csv(TRADES, dtype=str)
    except FileNotFoundError:
        return {"overall": {}, "per_ticker": [], "timeframes": list(TIMEFRAMES)}
    if not len(df):
        return {"overall": {}, "per_ticker": [], "timeframes": list(TIMEFRAMES)}

    if cache is None:
        cache = price_cache.load()
    last_day = cache.index.max() if len(cache) else pd.Timestamp.today()
    spy = price_cache.series(cache, "SPY")

    def _win(s, entry, filed, days):
        target = filed + pd.Timedelta(days=days)
        if target > last_day:
            return None
        p = _price_on_or_after(s, target)
        return (p / entry - 1) * 100 if p else None

    def _pre(s, filed, days):
        """Rendimento del titolo nei `days` giorni PRIMA dell'acquisto (trend di base)."""
        p0 = _price_on_or_after(s, filed - pd.Timedelta(days=days))
        p1 = _price_on_or_after(s, filed)
        return (p1 / p0 - 1) * 100 if (p0 and p1 and p0 > 0) else None

    collective = {tf: {"rets": [], "alphas": [], "effects": []} for tf in TIMEFRAMES}
    by_ticker = {}
    for _, r in df.iterrows():
        if r.get("code") != "P":
            continue
        try:
            if float(r["value"]) < MIN_VALUE:
                continue
        except (ValueError, TypeError):
            continue
        tk = r["ticker"]
        s = price_cache.series(cache, tk)
        if not len(s):
            continue
        filed = pd.Timestamp(r["filed_date"])
        entry = _price_on_or_after(s, filed)
        if not entry or entry <= 0:
            continue
        spy_entry = _price_on_or_after(spy, filed) if len(spy) else None
        bt = by_ticker.setdefault(tk, {"ticker": tk, "n": 0,
                                       "tf": {tf: {"rets": [], "alphas": [], "effects": []} for tf in TIMEFRAMES}})
        bt["n"] += 1
        for tf, days in TIMEFRAMES.items():
            rv = _win(s, entry, filed, days)
            if rv is None:
                continue
            sv = _win(spy, spy_entry, filed, days) if spy_entry else None
            collective[tf]["rets"].append(rv)
            bt["tf"][tf]["rets"].append(rv)
            if sv is not None:
                collective[tf]["alphas"].append(rv - sv)
                bt["tf"][tf]["alphas"].append(rv - sv)
            # EFFECT = ALPHA post - ALPHA pre (vs SPY, pari durata): isola il segnale insider SIA dal
            # trend proprio del titolo (pre vs post) SIA dal regime di mercato tra le due finestre.
            pre = _pre(s, filed, days)
            spy_pre = _pre(spy, filed, days) if len(spy) else None
            if pre is not None and sv is not None and spy_pre is not None:
                collective[tf]["effects"].append((rv - sv) - (pre - spy_pre))
                bt["tf"][tf]["effects"].append((rv - sv) - (pre - spy_pre))

    overall = {tf: _stats(collective[tf]["rets"], collective[tf]["alphas"], collective[tf]["effects"])
               for tf in TIMEFRAMES}

    per_ticker = []
    for bt in by_ticker.values():
        row = {"ticker": bt["ticker"], "n_buys": bt["n"]}
        for tf in TIMEFRAMES:
            row[tf] = _stats(bt["tf"][tf]["rets"], bt["tf"][tf]["alphas"], bt["tf"][tf]["effects"])
        per_ticker.append(row)

    return {"overall": overall, "per_ticker": per_ticker, "timeframes": list(TIMEFRAMES),
            "recent": recent_events(cache)}


def recent_events(cache=None, n: int = 120) -> list:
    """Ultimi N ACQUISTI insider, caso per caso (come i 'recent trades' dei politici).

    Le stats aggregate dicono se il segnale funziona; questa e' la cronologia: chi ha
    comprato cosa, quando, per quanto, e com'e' andata DA ALLORA. Le vendite restano fuori
    (l'analisi le ha mostrate non predittive: sono programmate 10b5-1).
    Rendimento dalla DATA DI DEPOSITO, l'unica replicabile."""
    try:
        df = pd.read_csv(TRADES, dtype=str)
    except FileNotFoundError:
        return []
    if not len(df):
        return []
    if cache is None:
        cache = price_cache.load()
    df = df[df["code"] == "P"].copy()                    # solo acquisti
    df["value"] = pd.to_numeric(df["value"], errors="coerce")
    df = df[df["value"] >= MIN_VALUE]                    # sotto soglia = rumore
    df["filed_date"] = pd.to_datetime(df["filed_date"], errors="coerce")
    df = df.dropna(subset=["filed_date"]).sort_values("filed_date", ascending=False).head(n)

    spy = price_cache.series(cache, "SPY")
    out = []
    for _, r in df.iterrows():
        d = r["filed_date"]
        s = price_cache.series(cache, r["ticker"])
        entry = _price_on_or_after(s, d)
        if not entry:
            continue
        now = float(s.iloc[-1]) if len(s) else None
        se = _price_on_or_after(spy, d)
        snow = float(spy.iloc[-1]) if len(spy) else None
        ret = (now / entry - 1) * 100 if now else None
        bret = (snow / se - 1) * 100 if (snow and se) else None
        out.append({"ticker": r["ticker"], "insider": r.get("insider"),
                    "filed_date": d.strftime("%Y-%m-%d"),
                    "value_musd": round(float(r["value"]) / 1e6, 2),
                    "entry_price": round(entry, 2),
                    "now_price": round(now, 2) if now else None,
                    "ret_now": round(ret, 1) if ret is not None else None,
                    # alpha vs S&P sulla stessa finestra: separa il merito dal mercato
                    "alpha_now": round(ret - bret, 1) if (ret is not None and bret is not None) else None})
    return out


if __name__ == "__main__":
    res = compute()
    print(f"Titoli con acquisti insider: {len(res['per_ticker'])}")
    print("\n=== COLLETTIVO insider buy (per timeframe) ===")
    print(f"  {'tf':4} {'n':>5} {'avg':>7} {'hit':>6} {'alpha':>7} {'beat':>6}")
    for tf in res["timeframes"]:
        d = res["overall"][tf]
        if d:
            print(f"  {tf:4} {d['n']:>5} {d['avg']:>+6.1f}% {d['hit']:>5.0f}% "
                  f"{d.get('alpha',0):>+6.1f}% {d.get('beat',0):>5.0f}%")
    print("\n=== TOP aziende per ALPHA insider a 3m (>=3 buy) ===")
    ranked = [t for t in res["per_ticker"] if t.get("3m") and t["3m"].get("alpha") is not None and t["3m"]["n"] >= 3]
    ranked.sort(key=lambda x: -x["3m"]["alpha"])
    for t in ranked[:15]:
        d = t["3m"]
        print(f"  {t['ticker']:6} n={d['n']:3} ret {d['avg']:+6.1f}% alpha {d['alpha']:+6.1f}% beat {d.get('beat',0):.0f}%")
