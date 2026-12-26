"""
buyback_stats.py — Statistiche di rendimento sugli ANNUNCI di buyback (8-K).

Legge buyback_history.csv (ticker, filed_date, amount — annunci confermati da Gemini) e, per
ogni annuncio, calcola il rendimento su finestre 1m/2m/3m/6m dalla data di deposito, con alpha
vs SPY. Aggrega COLLETTIVO (annunciare un buyback fa battere il mercato?) + per AZIENDA.

Non c'e' un "chi" (e' l'azienda che annuncia) -> niente classifica per persona.
Prezzi dal price cache.
"""
import pandas as pd

from src.paths import data
from src.rank import price_cache

HISTORY = data("buyback_history.csv")
RAW = data("sp500_factor_raw.csv")
TIMEFRAMES = {"1m": 30, "2m": 61, "3m": 91, "6m": 182}

# Soglia OPZIONALE sulla dimensione (frazione della market cap). Il fattore NON la usa piu':
# l'analisi del 2026-09-05 ha mostrato che selezionava i casi peggiori (alpha 3m: >=3% -1.3%
# su 34 casi, <3% +10.7% su 10; correlazione dimensione/alpha -0.29). Resta come parametro
# perche' e' comoda per rifare quel confronto:
#   compute(min_pct=0.03)  -> solo i grandi     compute(min_pct=None) -> tutti (default)
MIN_PCT_MKTCAP = 0.03


def _mktcap() -> dict:
    """Market cap per ticker, da sp500_factor_raw.csv.
    NB e' quella ODIERNA mentre l'annuncio e' passato: la percentuale e' quindi
    un'approssimazione. E' la stessa che usa il fattore (factor_ranking calcola
    buyback_pct_mktcap allo stesso modo), quindi sezione e ranking restano coerenti."""
    try:
        d = pd.read_csv(RAW, usecols=["ticker", "marketCap"])
    except (FileNotFoundError, ValueError):
        return {}
    d["marketCap"] = pd.to_numeric(d["marketCap"], errors="coerce")
    return d.dropna(subset=["marketCap"]).set_index("ticker")["marketCap"].to_dict()


def _apply_min_pct(df: pd.DataFrame, mc: dict, min_pct: float | None) -> pd.DataFrame:
    """Annota la percentuale sulla market cap e, se `min_pct` e' dato, filtra sopra soglia.

    min_pct=None -> NESSUN filtro: tutti gli annunci, con la loro percentuale. E' il caso
    del sito, che mostra la cronologia completa.
    min_pct=0.03 -> solo gli annunci che contano per il FATTORE: e' il taglio con cui va
    fatta l'ANALISI, altrimenti si misura un insieme diverso da quello che entra nel ranking.
    Un ticker senza market cap nota viene escluso solo quando il filtro e' attivo: senza il
    denominatore non si puo' dire se supera la soglia."""
    df = df.copy()
    df["amount_musd"] = pd.to_numeric(df["amount_musd"], errors="coerce")
    df["pct_mktcap"] = df.apply(
        lambda r: (r["amount_musd"] * 1e6 / mc[r["ticker"]])
        if (r["ticker"] in mc and pd.notna(r["amount_musd"]) and mc[r["ticker"]]) else None,
        axis=1)
    if min_pct is None:
        return df
    return df[df["pct_mktcap"].notna() & (df["pct_mktcap"] >= min_pct)]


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
        # EVENT STUDY: effetto = ALPHA post - ALPHA pre (stessa durata, vs SPY). Isola il buyback
        # dal trend proprio del titolo (pre vs post) E dal regime di mercato: effect>0 = il titolo
        # ha accelerato vs il mercato dopo l'annuncio; ~0 = andava gia' cosi' (solo trend).
        d["effect"] = round(sum(effects) / len(effects), 1)
    return d


def compute(cache=None, min_pct: float | None = None) -> dict:
    try:
        df = pd.read_csv(HISTORY, dtype=str)
    except FileNotFoundError:
        return {"overall": {}, "per_ticker": [], "timeframes": list(TIMEFRAMES)}
    if not len(df):
        return {"overall": {}, "per_ticker": [], "timeframes": list(TIMEFRAMES)}
    n_tot = len(df)
    df = _apply_min_pct(df, _mktcap(), min_pct)
    if min_pct:
        print(f"  buyback: {len(df)}/{n_tot} annunci sopra il {min_pct*100:.0f}% "
              f"della market cap (soglia del fattore)")
    if not len(df):
        return {"overall": {}, "per_ticker": [], "timeframes": list(TIMEFRAMES), "recent": []}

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
        """Rendimento del titolo nei `days` giorni PRIMA dell'annuncio (trend di base)."""
        start = filed - pd.Timedelta(days=days)
        p0 = _price_on_or_after(s, start)
        p1 = _price_on_or_after(s, filed)
        return (p1 / p0 - 1) * 100 if (p0 and p1 and p0 > 0) else None

    collective = {tf: {"rets": [], "alphas": [], "effects": []} for tf in TIMEFRAMES}
    by_ticker = {}
    for _, r in df.iterrows():
        tk = r["ticker"]
        s = price_cache.series(cache, tk)
        if not len(s):
            continue
        filed = pd.Timestamp(r["filed_date"])
        entry = _price_on_or_after(s, filed)
        if not entry or entry <= 0:
            continue
        spy_entry = _price_on_or_after(spy, filed) if len(spy) else None
        bt = by_ticker.setdefault(tk, {"ticker": tk, "n": 0, "sizes": [], "pcts": [],
                                       "tf": {tf: {"rets": [], "alphas": [], "effects": []} for tf in TIMEFRAMES}})
        bt["n"] += 1
        if pd.notna(r["amount_musd"]):
            bt["sizes"].append(float(r["amount_musd"]))
        if pd.notna(r.get("pct_mktcap")):
            bt["pcts"].append(float(r["pct_mktcap"]) * 100)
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
            # EVENT STUDY: effetto = ALPHA post - ALPHA pre (stessa durata). Usa gli ALPHA (ret - SPY),
            # non i rendimenti grezzi: cosi' neutralizza SIA il trend proprio del titolo (pre vs post)
            # SIA il regime di mercato tra le due finestre (un rally nel periodo post gonfierebbe
            # l'effect anche senza buyback). Richiede SPY sia nel pre sia nel post.
            pre = _pre(s, filed, days)
            spy_pre = _pre(spy, filed, days) if len(spy) else None
            if pre is not None and sv is not None and spy_pre is not None:
                alpha_post = rv - sv
                alpha_pre = pre - spy_pre
                collective[tf]["effects"].append(alpha_post - alpha_pre)
                bt["tf"][tf]["effects"].append(alpha_post - alpha_pre)

    overall = {tf: _stats(collective[tf]["rets"], collective[tf]["alphas"], collective[tf]["effects"])
               for tf in TIMEFRAMES}
    per_ticker = []
    for bt in by_ticker.values():
        row = {"ticker": bt["ticker"], "n_ann": bt["n"]}
        # dimensione MEDIA degli annunci di questa azienda: in valore assoluto e — quello che
        # conta davvero — in percentuale della capitalizzazione.
        if bt["sizes"]:
            row["avg_musd"] = round(sum(bt["sizes"]) / len(bt["sizes"]), 0)
        if bt["pcts"]:
            row["avg_pct"] = round(sum(bt["pcts"]) / len(bt["pcts"]), 1)
        for tf in TIMEFRAMES:
            row[tf] = _stats(bt["tf"][tf]["rets"], bt["tf"][tf]["alphas"], bt["tf"][tf]["effects"])
        per_ticker.append(row)
    return {"overall": overall, "per_ticker": per_ticker, "timeframes": list(TIMEFRAMES),
            "recent": recent_events(cache, min_pct=min_pct)}


def recent_events(cache=None, n: int = 120, min_pct: float | None = None) -> list:
    """Ultimi N ANNUNCI di buyback, caso per caso (come i 'recent trades' dei politici).

    Le stats aggregate dicono se il segnale funziona; questa e' la cronologia: chi ha
    annunciato, quando, per quanto, e com'e' andata DA ALLORA.
    Rendimento dalla DATA DI DEPOSITO dell'8-K, l'unica replicabile."""
    try:
        df = pd.read_csv(HISTORY, dtype=str)
    except FileNotFoundError:
        return []
    if not len(df):
        return []
    if cache is None:
        cache = price_cache.load()
    df = _apply_min_pct(df, _mktcap(), min_pct)   # stessa soglia dell'aggregato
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
        out.append({"ticker": r["ticker"],
                    "filed_date": d.strftime("%Y-%m-%d"),
                    "amount_musd": round(float(r["amount_musd"]), 0)
                    if pd.notna(r["amount_musd"]) else None,
                    # quanto pesa l'annuncio sulla societa': e' la misura che conta, non
                    # il valore assoluto (2 miliardi su Apple != 2 miliardi su una mid cap)
                    "pct_mktcap": round(float(r["pct_mktcap"]) * 100, 1),
                    "entry_price": round(entry, 2),
                    "now_price": round(now, 2) if now else None,
                    "ret_now": round(ret, 1) if ret is not None else None,
                    # alpha vs S&P sulla stessa finestra: separa il merito dal mercato
                    "alpha_now": round(ret - bret, 1) if (ret is not None and bret is not None) else None})
    return out


if __name__ == "__main__":
    res = compute()   # tutti gli annunci: il fattore non filtra piu' per dimensione
    print(f"Aziende con annunci buyback: {len(res['per_ticker'])}")
    print("\n=== COLLETTIVO annunci buyback (per timeframe) ===")
    for tf in res["timeframes"]:
        d = res["overall"][tf]
        if d:
            print(f"  {tf:4} n={d['n']:4} avg {d['avg']:+6.1f}% hit {d['hit']:.0f}% "
                  f"alpha {d.get('alpha',0):+6.1f}% beat {d.get('beat',0):.0f}%")
        else:
            print(f"  {tf:4} (non maturo)")
