"""
short_stats.py — Statistiche del segnale SHORT WARNING (spike di short interest >=200%).

Stessa struttura delle altre tre sezioni smart money (politicians/insider/buyback): EVENT STUDY
su finestre fisse 1m/2m/3m/6m dalla data dello spike, con AVG RET, ALPHA vs SPY ed EFFECT
(rendimento post - rendimento pre di pari durata, isola l'effetto dello spike dal trend gia'
in corso). Aggregazione COLLETTIVA + per AZIENDA. Qui il segnale e' BEARISH: effect atteso
NEGATIVO (l'analisi 2026-09: robusto solo da spike >=200%, per questo SPIKE_MIN=200).

Espone anche recent_spikes(): la cronologia caso-per-caso (per la tab RECENT SPIKES).
Prezzi dal price cache. Storico da short_interest_hist.csv (FINRA bisettimanale).
"""
import pandas as pd

from src.paths import data
from src.rank import price_cache
from src.collect import short_signal

HIST = data("short_interest_hist.csv")
TIMEFRAMES = {"1m": 30, "2m": 61, "3m": 91, "6m": 182}
GLITCH_MAX = short_signal.GLITCH_MAX     # soglia glitch unica (definita accanto a SPIKE_MIN)


def _spikes() -> pd.DataFrame:
    """Tutti gli spike >=SPIKE_MIN dallo storico (glitch esclusi), con date parse."""
    try:
        si = pd.read_csv(HIST)
    except FileNotFoundError:
        return pd.DataFrame(columns=["ticker", "date", "change_pct", "days_to_cover"])
    si["date"] = pd.to_datetime(si["date"], errors="coerce")
    return si[(si["change_pct"] >= short_signal.SPIKE_MIN) & (si["change_pct"] <= GLITCH_MAX)].copy()


def _price_on_or_after(series, day):
    s = series[series.index >= day]
    return float(s.iloc[0]) if len(s) else None


def _stats(rets, alphas, effects):
    if not rets:
        return None
    d = {"n": len(rets), "avg": round(sum(rets) / len(rets), 1),
         "hit": round(sum(1 for x in rets if x > 0) / len(rets) * 100, 0)}
    if alphas:
        d["alpha"] = round(sum(alphas) / len(alphas), 1)
        d["beat"] = round(sum(1 for x in alphas if x > 0) / len(alphas) * 100, 0)
    if effects:
        # EVENT STUDY: effect = ALPHA post - ALPHA pre (vs SPY, pari durata). Isola lo spike dal
        # trend proprio del titolo E dal regime di mercato. Per lo short e' atteso NEGATIVO: lo
        # spike "taglia" l'alpha che il titolo aveva (payoff contro).
        d["effect"] = round(sum(effects) / len(effects), 1)
    return d


def compute(cache=None) -> dict:
    """{'overall':{tf:stats}, 'per_ticker':[...], 'timeframes':[...], 'recent':[...], 'n_active':N}."""
    if cache is None:
        cache = price_cache.load()
    sp = _spikes()
    if not len(sp):
        return {"overall": {}, "per_ticker": [], "timeframes": list(TIMEFRAMES),
                "recent": [], "n_active": 0}
    last_day = cache.index.max() if len(cache) else pd.Timestamp.today()
    spy = price_cache.series(cache, "SPY")

    def _win(s, entry, day, days):
        target = day + pd.Timedelta(days=days)
        if target > last_day:
            return None
        p = _price_on_or_after(s, target)
        return (p / entry - 1) * 100 if p else None

    def _pre(s, day, days):
        p0 = _price_on_or_after(s, day - pd.Timedelta(days=days))
        p1 = _price_on_or_after(s, day)
        return (p1 / p0 - 1) * 100 if (p0 and p1 and p0 > 0) else None

    collective = {tf: {"rets": [], "alphas": [], "effects": []} for tf in TIMEFRAMES}
    by_ticker = {}
    for _, r in sp.iterrows():
        tk, day = r["ticker"], r["date"]
        s = price_cache.series(cache, tk)
        if not len(s):
            continue
        entry = _price_on_or_after(s, day)
        if not entry or entry <= 0:
            continue
        spy_entry = _price_on_or_after(spy, day) if len(spy) else None
        bt = by_ticker.setdefault(tk, {"ticker": tk, "n": 0,
                                       "tf": {tf: {"rets": [], "alphas": [], "effects": []} for tf in TIMEFRAMES}})
        bt["n"] += 1
        for tf, days in TIMEFRAMES.items():
            rv = _win(s, entry, day, days)
            if rv is None:
                continue
            sv = _win(spy, spy_entry, day, days) if spy_entry else None
            collective[tf]["rets"].append(rv)
            bt["tf"][tf]["rets"].append(rv)
            if sv is not None:
                collective[tf]["alphas"].append(rv - sv)
                bt["tf"][tf]["alphas"].append(rv - sv)
            # EFFECT = ALPHA post - ALPHA pre (vs SPY, pari durata): isola lo spike SIA dal trend
            # proprio del titolo SIA dal regime di mercato tra le due finestre (coi rendimenti grezzi
            # un rally post gonfierebbe l'effect anche senza spike).
            pre = _pre(s, day, days)
            spy_pre = _pre(spy, day, days) if len(spy) else None
            if pre is not None and sv is not None and spy_pre is not None:
                collective[tf]["effects"].append((rv - sv) - (pre - spy_pre))
                bt["tf"][tf]["effects"].append((rv - sv) - (pre - spy_pre))

    overall = {tf: _stats(collective[tf]["rets"], collective[tf]["alphas"], collective[tf]["effects"])
               for tf in TIMEFRAMES}
    per_ticker = []
    for bt in by_ticker.values():
        row = {"ticker": bt["ticker"], "n_spikes": bt["n"]}
        for tf in TIMEFRAMES:
            row[tf] = _stats(bt["tf"][tf]["rets"], bt["tf"][tf]["alphas"], bt["tf"][tf]["effects"])
        per_ticker.append(row)

    return {"overall": overall, "per_ticker": per_ticker, "timeframes": list(TIMEFRAMES),
            "recent": recent_spikes(cache), "n_active": len(short_signal.current_signal())}


def recent_spikes(cache=None, n: int = 60) -> list:
    """Ultimi N casi di SHORT SPIKE avvenuti (>=SPIKE_MIN, storico completo, non solo gli attivi).
    Per ognuno: data, ticker, intensita' spike, days-to-cover, e il RENDIMENTO REALIZZATO a 1 mese
    e a 3 mesi dopo (com'e' andata davvero). Se lo spike e' troppo recente per avere la finestra
    piena, il ret e' None ('in progress'). Ordinati dal piu' recente."""
    if cache is None:
        cache = price_cache.load()
    sp = _spikes().sort_values("date", ascending=False).head(n)

    def _ret(px, p0, d, days):
        w = pd.Timedelta(days=days)
        pfs = px[px.index <= d + w]
        if len(pfs) and pfs.index[-1] >= d + w * 0.9 and pfs.index[-1] > d:
            return round((float(pfs.iloc[-1]) / p0 - 1) * 100, 1)
        return None

    out = []
    for _, r in sp.iterrows():
        d = r["date"]
        px = price_cache.series(cache, r["ticker"])
        ret_1m = ret_2m = None
        if len(px):
            p0s = px[px.index <= d]
            if len(p0s):
                p0 = float(p0s.iloc[-1])
                ret_1m = _ret(px, p0, d, 30)
                ret_2m = _ret(px, p0, d, 61)
        out.append({"ticker": r["ticker"], "date": d.strftime("%Y-%m-%d"),
                    "change_pct": round(float(r["change_pct"]), 0),
                    "days_to_cover": round(float(r["days_to_cover"]), 1) if pd.notna(r["days_to_cover"]) else None,
                    "ret_1m": ret_1m, "ret_2m": ret_2m})
    return out


if __name__ == "__main__":
    res = compute()
    print(f"Aziende con short spike >= {short_signal.SPIKE_MIN:.0f}%: {len(res['per_ticker'])}")
    print("\n=== COLLETTIVO short spike (per timeframe) ===")
    print(f"  {'tf':4} {'n':>4} {'avg':>7} {'hit':>6} {'alpha':>7} {'beat':>6} {'effect':>8}")
    for tf in res["timeframes"]:
        d = res["overall"].get(tf)
        if d:
            print(f"  {tf:4} {d['n']:>4} {d['avg']:>+6.1f}% {d['hit']:>5.0f}% "
                  f"{d.get('alpha', 0):>+6.1f}% {d.get('beat', 0):>5.0f}% {d.get('effect', 0):>+7.1f}%")
    print("\n=== ULTIMI SHORT SPIKE avvenuti ===")
    for a in res["recent"][:12]:
        r1 = f"{a['ret_1m']:+}%" if a["ret_1m"] is not None else "in corso"
        r2 = f"{a['ret_2m']:+}%" if a["ret_2m"] is not None else "in corso"
        print(f"  {a['date']}  {a['ticker']:6} short +{a['change_pct']:.0f}%  dtc {a['days_to_cover']}"
              f"  -> 1m {r1}  2m {r2}")
    print(f"\nwarning attivi: {res['n_active']}")
