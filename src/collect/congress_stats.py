"""
congress_stats.py — Statistiche di rendimento sugli acquisti dei politici (House PTR).

Legge lo storico congress_trades.csv e, per ogni ACQUISTO (type P), calcola il rendimento
su FINESTRE FISSE dopo la data di DEPOSITO: 1m, 3m, 6m, 1y (+ "now" = a oggi).
  - Data di DEPOSITO (non transazione): l'unica replicabile (compri solo da quando e' pubblico).
  - Finestre fisse: ogni trade e' misurato sullo STESSO orizzonte -> confrontabili (un +20%
    in 8 mesi e uno in 1 mese non finiscono piu' mescolati). Se la finestra non e' ancora
    "matura" (trade troppo recente), quel timeframe e' None per quel trade.

Aggrega per politico e PER TIMEFRAME: n. trade maturi, rendimento medio, hit rate.
Solo BUY. Prezzi dal price cache (chiusure aggiustate).

Le stesse statistiche anche dalla data dell'OPERAZIONE (txn_date, chiavi *_txn / by_txn): NON
replicabili (quel giorno l'acquisto non era pubblico), servono a vedere quanto e' bravo il politico
in se'. Ammissione e peso del segnale (qualify) restano SOLO sulla data di deposito.
"""
import pandas as pd

from src.paths import data
from src.rank import price_cache

TRADES = data("congress_trades.csv")

# timeframe: label -> offset in giorni di calendario dopo il deposito
TIMEFRAMES = {"1m": 30, "2m": 61, "3m": 91, "6m": 182}


def _price_on_or_after(series: pd.Series, day: pd.Timestamp):
    """Primo prezzo di borsa >= day (None se oltre la fine dei dati)."""
    s = series[series.index >= day]
    return float(s.iloc[0]) if len(s) else None


# regole del segnale politico (decise con l'utente)
QUALIFY_TFS = ["1m", "2m", "3m"]   # finestre BREVI su cui giudicare l'ammissione
MIN_TRADES = 3                     # servono >=3 trade maturi su una finestra per fidarsi
ALPHA_SCALE = 10.0                 # peso = best_alpha / 10 (alpha +10% -> peso 1; +20% -> 2; +5% -> 0.5)
WEIGHT_CAP = 3.0                   # cap del peso (come gli altri fattori, max ~3)


def qualify(row: dict) -> dict:
    """Applica le regole del segnale a un politico (row = stats per timeframe):
      - AMMESSO se ha alpha>0 in almeno una finestra breve (1m/2m/3m) con >=MIN_TRADES trade.
      - ORIZZONTE = la finestra (tra quelle ammissibili) col MIGLIOR alpha -> quanto dura il segnale.
      - PESO proporzionale a quell'alpha (best_alpha/ALPHA_SCALE): i bravi pesano >1, i mediocri <1.
    Ritorna {admitted, best_tf, best_alpha, signal_weight}."""
    best_tf, best_alpha = None, None
    for tf in QUALIFY_TFS:
        d = row.get(tf)
        if d and "alpha" in d and d["n"] >= MIN_TRADES and d["alpha"] > 0:
            if best_alpha is None or d["alpha"] > best_alpha:
                best_alpha, best_tf = d["alpha"], tf
    if best_tf is None:
        return {"admitted": False, "best_tf": None, "best_alpha": None, "signal_weight": 0.0}
    weight = round(min(best_alpha / ALPHA_SCALE, WEIGHT_CAP), 2)
    return {"admitted": True, "best_tf": best_tf,
            "best_alpha": best_alpha, "signal_weight": weight}


# regole del segnale politico (decise con l'utente)
QUALIFY_TFS = ["1m", "2m", "3m"]   # finestre BREVI su cui giudicare l'ammissione
MIN_TRADES = 3                     # servono >=3 trade maturi su una finestra per fidarsi
WEIGHT_MIN, WEIGHT_MAX = 1.0, 2.0  # peso base 1 (ammesso), fino a 2


def qualify(row: dict) -> dict:
    """Applica le regole del segnale a un politico (row = stats per timeframe):
      - AMMESSO se ha alpha>0 in almeno una finestra breve (1m/2m/3m) con >=MIN_TRADES trade.
        Non ammesso -> il suo acquisto NON conta come smart money.
      - ORIZZONTE = la finestra (tra le ammissibili) col MIGLIOR alpha -> quanto DURA il segnale.
      - PESO = 1 + best_alpha/10, floor 1, cap 2 (alpha +2% -> 1.2, +3% -> 1.3, >=+10% -> 2).
    Ritorna {admitted, best_tf, best_alpha, signal_weight}."""
    best_tf, best_alpha = None, None
    for tf in QUALIFY_TFS:
        d = row.get(tf)
        if d and "alpha" in d and d["n"] >= MIN_TRADES and d["alpha"] > 0:
            if best_alpha is None or d["alpha"] > best_alpha:
                best_alpha, best_tf = d["alpha"], tf
    if best_tf is None:
        return {"admitted": False, "best_tf": None, "best_alpha": None, "signal_weight": 0.0}
    weight = round(max(WEIGHT_MIN, min(1.0 + best_alpha / 10.0, WEIGHT_MAX)), 2)
    return {"admitted": True, "best_tf": best_tf,
            "best_alpha": best_alpha, "signal_weight": weight}


def filer_weights(cache=None, asof=None) -> dict:
    """{filer -> {weight, best_tf, best_alpha}} SOLO per i politici AMMESSI. Usato dal fattore
    smart money: quando un politico ammesso compra, il suo acquisto pesa 'weight' e il segnale
    dura 'best_tf'. I non ammessi non compaiono (il loro acquisto non e' segnale).
    asof (04/12): pesi COME ERANO quel giorno (vedi compute)."""
    res = compute(cache, asof=asof)
    return {f["filer"]: {"weight": f["signal_weight"], "best_tf": f["best_tf"],
                         "best_alpha": f["best_alpha"]}
            for f in res["per_filer"] if f.get("admitted")}


def compute(cache=None, asof=None) -> dict:
    """Ritorna {'per_trade':[...], 'per_filer':[...], 'timeframes':[...]}.
    Ogni trade ha ret[tf] per ogni finestra matura; per_filer aggrega per timeframe.
    asof (04/12, SENZA SENNO DI POI): solo i depositi fino a quel giorno e i prezzi fino a quel giorno, cosi' le
    finestre non ancora concluse allora non contano. Senza, rifare il ranking di settembre ammetteva i politici in
    base a come sono andati i loro acquisti a ottobre."""
    try:
        df = pd.read_csv(TRADES, dtype=str)
    except FileNotFoundError:
        return {"per_trade": [], "per_filer": [], "timeframes": list(TIMEFRAMES)}
    if cache is None:
        cache = price_cache.load()
    if asof is not None:
        asof = pd.Timestamp(asof).normalize()
        df = df[pd.to_datetime(df["filed_date"], errors="coerce") <= asof]
        cache = cache[cache.index <= asof]
    if not len(df):
        return {"per_trade": [], "per_filer": [], "timeframes": list(TIMEFRAMES)}
    last_day = cache.index.max() if len(cache) else pd.Timestamp.today()
    spy = price_cache.series(cache, "SPY")             # per l'alpha (excess vs mercato)

    def _win_return(s, entry, filed, days):
        """Rendimento % di una serie dalla data di ingresso a filed+days (None se non maturo)."""
        target = filed + pd.Timedelta(days=days)
        if target > last_day:
            return None
        p = _price_on_or_after(s, target)
        return (p / entry - 1) * 100 if p else None

    def _windows(s, start):
        """Ingresso (primo prezzo >= start) + rendimento, SPY e alpha per ogni finestra da start."""
        p_entry = _price_on_or_after(s, start)
        if not p_entry or p_entry <= 0:
            return None
        spy_entry = _price_on_or_after(spy, start) if len(spy) else None
        rets, spy_rets, alpha = {}, {}, {}
        for tf, days in TIMEFRAMES.items():
            rv = _win_return(s, p_entry, start, days)
            sv = _win_return(spy, spy_entry, start, days) if spy_entry else None
            rets[tf] = round(rv, 1) if rv is not None else None
            spy_rets[tf] = round(sv, 1) if sv is not None else None
            alpha[tf] = round(rv - sv, 1) if (rv is not None and sv is not None) else None
        return p_entry, rets, spy_rets, alpha

    per_trade = []
    for _, r in df.iterrows():
        if r["type"] != "P":
            continue
        tk = r["ticker"]
        s = price_cache.series(cache, tk)
        if not len(s):
            continue
        filed = pd.Timestamp(r["filed_date"])
        w = _windows(s, filed)                 # dalla data di DEPOSITO (replicabile)
        if w is None:
            continue
        p_entry, rets, spy_rets, alpha = w
        p_now = float(s.iloc[-1])
        # dalla data dell'OPERAZIONE (non replicabile): solo per vedere la bravura del politico
        txn = pd.to_datetime(r.get("txn_date"), errors="coerce")
        wt = _windows(s, txn) if pd.notna(txn) else None
        per_trade.append({
            "filer": r["filer"], "ticker": tk,
            "filed_date": r["filed_date"], "txn_date": r.get("txn_date", ""),
            "amount_mid": float(r["amount_mid"]) if r.get("amount_mid") else None,
            "entry_price": round(p_entry, 2), "now_price": round(p_now, 2),
            "ret_now": round((p_now / p_entry - 1) * 100, 1),
            "rets": rets, "spy": spy_rets, "alpha": alpha,
            "entry_price_txn": round(wt[0], 2) if wt else None,
            "ret_now_txn": round((p_now / wt[0] - 1) * 100, 1) if wt else None,
            "rets_txn": wt[1] if wt else None, "spy_txn": wt[2] if wt else None, "alpha_txn": wt[3] if wt else None,
        })

    def _stats(rets, alphas):
        """Statistiche di una lista di rendimenti + alpha per un timeframe."""
        if not rets:
            return None
        d = {"n": len(rets),
             "avg": round(sum(rets) / len(rets), 1),
             "hit": round(sum(1 for x in rets if x > 0) / len(rets) * 100, 0)}
        if alphas:
            d["alpha"] = round(sum(alphas) / len(alphas), 1)   # excess medio vs S&P
            d["beat"] = round(sum(1 for x in alphas if x > 0) / len(alphas) * 100, 0)  # % che batte SPY
        return d

    # aggregazione per politico, PER TIMEFRAME (+ statistica COLLETTIVA su tutti i trade)
    agg = {}
    empty = lambda: {tf: {"rets": [], "alphas": []} for tf in TIMEFRAMES}
    collective, collective_txn = empty(), empty()

    def _add(bucket, coll, rets, alphas):
        for tf in TIMEFRAMES:
            if rets and rets[tf] is not None:
                bucket[tf]["rets"].append(rets[tf]); coll[tf]["rets"].append(rets[tf])
                if alphas[tf] is not None:
                    bucket[tf]["alphas"].append(alphas[tf]); coll[tf]["alphas"].append(alphas[tf])

    for t in per_trade:
        f = agg.setdefault(t["filer"], {"filer": t["filer"], "tickers": set(), "n_total": 0,
                                        "tf": empty(), "tf_txn": empty()})
        f["tickers"].add(t["ticker"])
        f["n_total"] += 1
        _add(f["tf"], collective, t["rets"], t["alpha"])
        _add(f["tf_txn"], collective_txn, t["rets_txn"], t["alpha_txn"])

    filers = []
    for f in agg.values():
        row = {"filer": f["filer"], "n_total": f["n_total"], "n_tickers": len(f["tickers"])}
        for tf in TIMEFRAMES:
            row[tf] = _stats(f["tf"][tf]["rets"], f["tf"][tf]["alphas"])
        row.update(qualify(row))     # regole segnale: ammissione, orizzonte, peso (SOLO data di deposito)
        row["by_txn"] = {tf: _stats(f["tf_txn"][tf]["rets"], f["tf_txn"][tf]["alphas"]) for tf in TIMEFRAMES}
        filers.append(row)

    # statistica COLLETTIVA: il "politico medio" per timeframe (tutti i trade insieme)
    overall = {tf: _stats(collective[tf]["rets"], collective[tf]["alphas"]) for tf in TIMEFRAMES}
    overall_txn = {tf: _stats(collective_txn[tf]["rets"], collective_txn[tf]["alphas"]) for tf in TIMEFRAMES}

    per_trade.sort(key=lambda x: x["filed_date"], reverse=True)
    return {"per_trade": per_trade, "per_filer": filers,
            "overall": overall, "overall_txn": overall_txn, "timeframes": list(TIMEFRAMES)}


if __name__ == "__main__":
    res = compute()
    print(f"Trade: {len(res['per_trade'])}, politici: {len(res['per_filer'])}")
    print(f"\n=== STATISTICA COLLETTIVA (tutti i politici) per timeframe ===")
    print(f"  {'tf':4} {'n':>5} {'avg':>8} {'hit':>6} {'alpha vs SPY':>13} {'% beat SPY':>11}")
    for tf in res["timeframes"]:
        d = res["overall"][tf]
        if d:
            print(f"  {tf:4} {d['n']:>5} {d['avg']:>+7.1f}% {d['hit']:>5.0f}% "
                  f"{d.get('alpha',0):>+12.1f}% {d.get('beat',0):>10.0f}%")
        else:
            print(f"  {tf:4}    (nessun trade maturo)")
    print(f"\n=== TOP politici per ALPHA a 3m (excess vs SPY) ===")
    ranked = [f for f in res["per_filer"] if f.get("3m") and "alpha" in f["3m"]]
    ranked.sort(key=lambda x: -x["3m"]["alpha"])
    for f in ranked[:12]:
        d = f["3m"]
        print(f"  {f['filer']:28} n={d['n']:3} ret {d['avg']:+6.1f}% alpha {d['alpha']:+6.1f}% "
              f"(beat SPY {d.get('beat',0):.0f}%)")
