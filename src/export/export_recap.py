"""
export_recap.py — web/recap.json: i 7 portafogli come UN meta-portafoglio equipesato.

Tratta i 7 forward test come un unico paniere di strategie 1/N (N=7), ribilanciato ogni
seduta: ogni giorno il rendimento del meta e' la MEDIA dei rendimenti giornalieri dei
portafogli attivi quel giorno. Mostra:
  - la curva LIVE del meta vs SPY (benchmark unico: il meta mescola portafogli con benchmark
    diversi — SPY/SOXX — quindi per un giudizio globale serve un metro solo, e SPY e' il mercato).
  - KPI di performance: rendimento totale, extra vs SPY, beta, volatilita' annualizzata, max
    drawdown (sia del meta che di ogni portafoglio).
  - la matrice di CORRELAZIONE 7x7 dei rendimenti giornalieri (quanto le strategie si muovono
    insieme -> quanto diversificano davvero).

SOLO LIVE: usa la curva del CONTO del forward test reale (portfolios.json, live[].port), niente simulazioni
look-ahead. Il meta parte dalla prima seduta in cui ALMENO un portafoglio e' attivo; i KPI di
le correlazioni usano, coppia per coppia, le sedute in cui entrambi hanno un rendimento.

Uso:  python -m src.export.export_recap
"""
import json
import os

import numpy as np
import pandas as pd

from src.paths import data, web, WEB_DIR
from src.rank import price_cache
from src.export.texts_it import BLEND_IT

OUT = web("recap.json")
PIDS = ["core", "balanced_dip", "aggressive", "smartmoney", "smartdip", "smartdef", "smartevent", "postearning", "regime", "regime_dip", "sectoretf", "etfrebound", "sectorrebound", "sectorreboundlr", "cyberrebound", "multimom", "trendfollow", "quality", "longterm", "longterm_all", "contrarian", "contrarian_aggr", "momdrop", "minvar"]
NAMES = {"core": "BALANCED BEST", "balanced_dip": "BALANCED DIP", "aggressive": "STRONG MOMENTUM", "smartmoney": "SMART VALUE", "smartdip": "SMART DIP", "smartdef": "SMART DEF",
         "bigmovers": "BIG MOVERS", "smartevent": "SMART LIVE", "postearning": "SMART POST EARNING",
         "regime": "SECTOR MOMENTUM VALUE", "regime_dip": "SECTOR MOMENTUM DIP", "sectoretf": "ETF MOMENTUM", "etfrebound": "ETF REBOUND", "sectorrebound": "SECTOR REBOUND UPSIDE", "sectorreboundlr": "SECTOR REBOUND DEF", "cyberrebound": "CYBER REBOUND UPSIDE", "sectorreboundclaude": "SECTOR REBOUND CLAUDE", "momentumpullbackclaude": "MOMENTUM PULLBACK CLAUDE", "qualityclaude": "QUALITY CLAUDE", "postearningclaude": "SMART POST EARNING CLAUDE", "regimeclaude": "SECTOR MOMENTUM VALUE CLAUDE", "aggressiveclaude": "STRONG MOMENTUM CLAUDE", "contrarianclaude": "CONTRARIAN CLAUDE", "regimedipclaude": "SECTOR MOMENTUM DIP CLAUDE", "aieventsclaude": "AI SHAREHOLDER CLAUDE", "claudeblend": "CLAUDE", "best4": "BEST 4", "etoroplan": "ETORO", "multimom": "MULTI-ASSET MOMENTUM", "trendfollow": "TREND FOLLOWING",
         "quality": "QUALITY", "longterm": "SOLID AND FAIR 10", "longterm_all": "SOLID AND FAIR ALL",
         "contrarian": "CONTRARIAN", "contrarian_aggr": "MOMENTUM PULLBACK", "momdrop": "MOMENTUM DROP", "minvar": "MIN VARIANCE",
         "ainews": "AI CONVICTION", "aireported": "AI POST EARNING",
         "aievents": "AI SHAREHOLDER", "aimovers": "AI MOVERS"}
# portafogli partiti DOPO gli altri: entrano nel recap (blend ALL, KPI, correlazioni) solo con abbastanza
# storia: beta, volatilita' e correlazioni su poche sedute non dicono niente.
LATE_START = {"longterm": 20, "longterm_all": 20, "ainews": 20, "aireported": 20, "aievents": 20, "aimovers": 20,
              "sectorreboundclaude": 20, "momentumpullbackclaude": 20, "qualityclaude": 20, "postearningclaude": 20,
              "regimeclaude": 20, "regimedipclaude": 20, "aieventsclaude": 20, "aggressiveclaude": 20, "contrarianclaude": 20}             # pid -> sedute minime


def _n_sessions(pid: str) -> int:
    try:
        return len(json.load(open(data(f"portfolio_state_{pid}.json"))).get("history", []))
    except Exception:
        return 0


PIDS = PIDS + [p for p, n in LATE_START.items() if p not in PIDS and _n_sessions(p) >= n]   # mai due volte (SOLID AND FAIR sono in entrambi)
from src.export.export_portfolio import HIDDEN   # calcolati ma non pubblicati: fuori da recap, categorie e blend
PIDS = [p for p in PIDS if p not in HIDDEN]
BENCH = "SPY"
TRADING_DAYS = 252        # per l'annualizzazione di vol/rendimento
# INDICATORE SPY campionato SETTIMANALMENTE (non mensile): fasce ~4x piu' strette sul grafico e
# transizioni fluide, senza il rumore del giornaliero. Half-life ~8.6 settimane = ~2 mesi (stessa
# reattivita' della versione mensile precedente): HL2-mesi reagiva subito ai cambi bruschi senza
# flickering. Finestra percentile = 156 settimane (~36 mesi). NB: il momentum_p dei titoli nel
# factor system resta su base mensile HL5 (ranking strutturale, altra cosa).
MOM_HL_WK = 8.6           # half-life in SETTIMANE (~2 mesi)
MOM_WINDOW_WK = 156       # finestra mobile in SETTIMANE (~36 mesi) per il percentile 0-100
MOM_LOOKBACK_WK = 78      # settimane di rendimenti usate per l'EWMA (~18 mesi)

# ordine FISSO dei settori GICS nei gauge di regime (dal piu' grande al piu' piccolo per n titoli)
SECTORS_ORDER = ["Information Technology", "Financials", "Health Care", "Industrials",
                 "Consumer Discretionary", "Communication Services", "Consumer Staples",
                 "Energy", "Utilities", "Real Estate", "Materials"]


def _momentum_regime(price: pd.Series, with_series: bool = True) -> dict | None:
    """MOMENTUM 0-100 (indicatore di REGIME) di una serie di prezzo, campionato SETTIMANALMENTE.
    Per ogni settimana calcola il momentum EWMA (somma dei rendimenti settimanali log-additivi
    pesati con half-life MOM_HL_WK ~2 mesi), poi lo percentila sulla FINESTRA MOBILE delle ultime
    MOM_WINDOW_WK settimane (~36 mesi): 0 = momentum ai minimi (debole/bear), 100 = ai massimi
    (bull forte), 50 = nella norma recente. Settimanale -> fasce strette, transizioni fluide.
    `with_series=False` salta la serie storica (per i gauge di settore, che vogliono solo il valore)."""
    if price is None or not len(price):
        return None
    s = price.copy()
    s.index = pd.to_datetime([d.strftime("%Y-%m-%d") for d in s.index])
    s = s.sort_index()
    wk = s.resample("W").last().dropna()
    wret = wk.pct_change().dropna()
    mom = {}
    for i in range(len(wk)):
        window = wret.iloc[max(0, i - MOM_LOOKBACK_WK): i]
        if len(window) < 8:
            continue
        lr = np.log1p(window.values[::-1])
        w = 0.5 ** (np.arange(len(lr)) / MOM_HL_WK)
        mom[wk.index[i]] = float(np.sum(w * lr))
    mom = pd.Series(mom)
    if len(mom) < 10:
        return None

    def _label(p):
        return "BULLISH" if p >= 67 else ("BEARISH" if p <= 33 else "NEUTRAL")

    def _pct(i, v):
        w = mom.iloc[max(0, i - MOM_WINDOW_WK + 1): i + 1]
        return round(float((w < v).mean() * 100)) if len(w) >= 12 else None

    cur = float(mom.iloc[-1])
    pct = _pct(len(mom) - 1, cur)
    out = {"value": pct, "raw": round(cur, 4), "label": _label(pct),
           "window_months": round(MOM_WINDOW_WK / 4.33), "asof": mom.index[-1].strftime("%Y-%m-%d")}
    if with_series:
        series = []
        for i, (d, v) in enumerate(mom.items()):
            p = _pct(i, v)
            px_w = float(wk.loc[d]) if d in wk.index else None
            series.append({"date": d.strftime("%Y-%m-%d"), "price": round(px_w, 2) if px_w else None,
                           "mom": p, "regime": _label(p) if p is not None else None})
        out["series"] = series[-MOM_WINDOW_WK:]
    return out


def spy_momentum(cache) -> dict | None:
    """Regime di momentum 0-100 di SPY (il mercato), con serie storica per il grafico. NON
    confrontabile coi momentum_p dei titoli (cross-sezionali): qui il riferimento e' la storia di SPY.
    Allega anche le metriche di rischio (ret 3/6/12m, vol, maxDD, beta=1) per la barra della pagina."""
    spy = price_cache.series(cache, BENCH)
    out = _momentum_regime(spy, with_series=True)
    if out is not None and spy is not None and len(spy):
        spy_ret = spy.tail(252).pct_change().dropna()
        out["risk"] = _risk(spy, spy_ret)   # beta vs se stesso = 1.0
    return out


def _risk(series: pd.Series, spy_ret: pd.Series, days: int = 252) -> dict:
    """Metriche di rischio su una serie di prezzo, finestra ULTIMI `days` (~12 mesi):
    ret 1 seduta / 1 settimana (5 sedute) / 3m/6m/12m, vol annualizzata, max drawdown, beta vs SPY.
    None dove i dati non bastano."""
    s = series.dropna()
    if len(s) < 20:
        return {}
    def _ret(n):
        w = s.tail(n)
        return round((w.iloc[-1] / w.iloc[0] - 1) * 100, 1) if len(w) >= 2 else None
    win = s.tail(days)
    r = win.pct_change().dropna()
    vol = round(float(r.std() * np.sqrt(252) * 100), 1) if len(r) > 5 else None
    dd = round(float(((win / win.cummax()) - 1).min() * 100), 1) if len(win) else None
    beta = None
    if spy_ret is not None and len(r) > 5:
        j = r.index.intersection(spy_ret.index)
        if len(j) > 5 and np.var(spy_ret.loc[j]) > 0:
            beta = round(float(np.cov(r.loc[j], spy_ret.loc[j])[0, 1] / np.var(spy_ret.loc[j])), 2)
    return {"ret_1d": _ret(2), "ret_1w": _ret(6), "ret_3m": _ret(63), "ret_6m": _ret(126), "ret_12m": _ret(252),
            "vol": vol, "max_dd": dd, "beta": beta}


def sector_momentum(cache) -> list:
    """Regime di momentum 0-100 per OGNI settore GICS, CON serie storica (grafico cliccabile),
    metriche di rischio del settore (vol/DD/beta/ret 3-6-12m, finestra 12 mesi) e la LISTA dei suoi
    titoli con le stesse metriche. L'indice di settore e' la curva EQUAL-WEIGHT dei titoli nel cache."""
    cons = data("sp500_constituents.csv")
    if not os.path.exists(cons):
        return []
    df = pd.read_csv(cons)
    df["tk"] = df["Symbol"].str.replace(".", "-", regex=False)
    # nome + se il titolo e' nel RANKING (pagina STOCKS). Chi non c'e' e' una classe doppia (GOOGL: si tiene
    # GOOG, stesso CIK) o una quotazione recente senza dati per lo score: la pagina REGIME manda al gemello o
    # non apre una pagina vuota.
    try:
        ranked = {x["ticker"] for x in json.load(open(web("ranking.json"), encoding="utf-8"))["stocks"]}
    except Exception:
        ranked = None
    name = dict(zip(df["tk"], df["Security"]))
    cik = dict(zip(df["tk"], df["CIK"]))
    twin = {}
    if ranked is not None:
        for tk in df["tk"]:
            if tk not in ranked:
                tw = sorted(t for t in df["tk"] if t != tk and cik.get(t) == cik.get(tk) and t in ranked)
                if tw:
                    twin[tk] = tw[0]
    spy = price_cache.series(cache, BENCH)
    spy_ret = spy.tail(252).pct_change().dropna() if spy is not None and len(spy) else None
    out = []
    for sec in SECTORS_ORDER:
        tickers = [t for t in df[df["GICS Sector"] == sec]["tk"] if t in cache.columns]
        if len(tickers) < 3:
            continue
        rets = cache[tickers].pct_change()               # rendimenti giornalieri
        idx = (1 + rets.mean(axis=1)).cumprod() * 100     # curva equal-weight (base 100)
        idx = idx.dropna()
        reg = _momentum_regime(idx, with_series=True)
        if not reg:
            continue
        # REBASE a 100 della serie MOSTRATA: l'indice di settore e' base-100 sull'INTERA storia
        # prezzi, ma il grafico mostra solo le ultime ~36 mesi (finestra momentum), che partono da
        # un valore gia' cresciuto (es. 161). Per SPY il 'price' e' un prezzo reale in $ e va lasciato
        # com'e'; per un settore e' un indice -> lo riporto a 100 sul primo punto visibile, cosi' il
        # grafico parte da 100 e si legge come variazione % dall'inizio della finestra.
        ser = reg.get("series", [])
        base = next((p["price"] for p in ser if p.get("price")), None)
        if base:
            for p in ser:
                if p.get("price") is not None:
                    p["price"] = round(p["price"] / base * 100, 2)
        # metriche per-titolo (finestra 12m), ordinate per ret 12m decrescente
        stocks = []
        for tk in tickers:
            m = _risk(cache[tk], spy_ret)
            if m:
                st = {"ticker": tk, "name": name.get(tk), **m}
                if ranked is not None and tk not in ranked:
                    st["ranked"] = False
                    if tk in twin:
                        st["twin"] = twin[tk]
                stocks.append(st)
        stocks.sort(key=lambda x: (x.get("ret_12m") is None, -(x.get("ret_12m") or 0)))
        out.append({"sector": sec, "n": len(tickers), **reg,
                    "risk": _risk(idx, spy_ret), "stocks": stocks})
    return out


def sector_mom121(cache, months: int = 12) -> dict | None:
    """MOMENTUM 12-1 dei settori: rendimento dell'indice equal-weight da 252 a 21 sedute fa (12 mesi
    escluso l'ultimo, che tende a invertire). Sul backtest 2022-2026 i top-3 settori battono la media di
    ~+1.9% nei 3 mesi successivi (il regime 0-100 no). Ritorna il valore ATTUALE (ultima seduta) e quello
    a ogni FINE MESE degli ultimi `months` mesi, per il pannello classifica + storico dei top-3."""
    cons = data("sp500_constituents.csv")
    if not os.path.exists(cons):
        return None
    df = pd.read_csv(cons)
    df["tk"] = df["Symbol"].str.replace(".", "-", regex=False)
    idx = {}
    for sec in SECTORS_ORDER:
        tickers = [t for t in df[df["GICS Sector"] == sec]["tk"] if t in cache.columns]
        if len(tickers) >= 3:
            idx[sec] = (1 + cache[tickers].pct_change().mean(axis=1).fillna(0)).cumprod()
    idx = pd.DataFrame(idx)
    if len(idx) < 253:
        return None
    days = list(idx.index)

    def mom_at(i):
        return {s: round(float((idx[s].iat[i - 21] / idx[s].iat[i - 252] - 1) * 100), 2) for s in idx.columns}

    month_end = [i for i in range(252, len(days) - 1) if days[i + 1].month != days[i].month]
    hist = [{"date": days[i].strftime("%Y-%m-%d"), "mom": mom_at(i)} for i in month_end[-months:]]
    last = len(days) - 1
    return {"asof": days[last].strftime("%Y-%m-%d"), "current": mom_at(last), "history": hist}


def etf_mom121(cache, months: int = 12) -> dict | None:
    """ETF (13/11, pagina REGIME vista ETF): per i due universi dei portafogli ETF (11 settori di ETF MOMENTUM, 17
    multi-asset di MULTI-ASSET MOMENTUM) momentum 12-1, RSI14, rendimento a 1 mese e i segnali dei portafogli:
    leader = primi 3 per 12-1; pullback = leader con RSI14 < 45 (ingresso di ETF MOMENTUM / MULTI-ASSET);
    oversold = RSI14 < 30 o prezzo < media 20 - 2.5 dev.st. (ingresso di ETF REBOUND, solo sul suo universo).
    Storico: posizione in classifica a ogni fine mese degli ultimi `months` mesi."""
    from src.portfolio.sector_etf_portfolio import ETF_SECTOR, OTHER_ETF_LABEL, _rsi, PULLBACK_RSI
    from src.portfolio.multi_asset_portfolio import UNIVERSE as MULTI
    from src.portfolio.etf_rebound_portfolio import UNIVERSE as REB, RSI_IN, Z_IN
    fams = {"sector": sorted(ETF_SECTOR), "multi": list(MULTI)}
    tks = sorted(set(fams["sector"]) | set(MULTI))
    if any(t not in cache.columns for t in tks) or len(cache) < 253:
        return None
    px = cache[tks].astype(float)
    rsi = px.apply(_rsi)
    z = (px - px.rolling(20).mean()) / px.rolling(20).std()
    days = list(px.index)
    last = len(days) - 1

    def mom_at(i, t):
        a, b = px[t].iat[i - 252], px[t].iat[i - 21]
        return float((b / a - 1) * 100) if pd.notna(a) and pd.notna(b) and a > 0 else None

    month_end = [i for i in range(252, len(days) - 1) if days[i + 1].month != days[i].month][-months:]
    out = {"asof": days[last].strftime("%Y-%m-%d"), "pullback_rsi": PULLBACK_RSI, "oversold_rsi": RSI_IN,
           "oversold_z": Z_IN, "families": {}}
    for fam, univ in fams.items():
        cur = {t: mom_at(last, t) for t in univ}
        order = sorted([t for t in univ if cur[t] is not None], key=lambda t: -cur[t])
        lead = set(order[:3])
        rows = []
        for k, t in enumerate(order):
            r, zz = float(rsi[t].iat[last]), float(z[t].iat[last])
            rows.append({"t": t, "label": ETF_SECTOR.get(t) or OTHER_ETF_LABEL.get(t, t), "mom": round(cur[t], 2),
                         "rank": k + 1, "rsi": round(r, 1), "r1m": round(float((px[t].iat[last] / px[t].iat[last - 21] - 1) * 100), 2),
                         "leader": t in lead, "pullback": t in lead and r < PULLBACK_RSI,
                         "oversold": t in REB and (r < RSI_IN or zz < Z_IN)})
        hist = []
        for i in month_end:
            m = {t: mom_at(i, t) for t in univ}
            o = sorted([t for t in univ if m[t] is not None], key=lambda t: -m[t])
            hist.append({"date": days[i].strftime("%Y-%m-%d"), "rank": {t: k + 1 for k, t in enumerate(o)}})
        out["families"][fam] = {"rows": rows, "history": hist}
    # grafico di ogni ETF (prezzo settimanale ombreggiato dal regime + rischio a 12 mesi), come SPY. Serve alla pagina
    # REGIME (?etf=TICKER): ogni link a un ETF nel sito arriva qui (stock.html reindirizza gli ETF)
    spy_ret = price_cache.series(cache, BENCH).tail(252).pct_change().dropna()
    charts = {}
    for t in tks:
        ser = price_cache.series(cache, t)
        c = _momentum_regime(ser, with_series=True)
        if c is not None:
            c["risk"] = _risk(ser, spy_ret)
            charts[t] = c
    out["charts"] = charts
    return out


def breadth_data(cache, weeks: int = 156) -> dict | None:
    """AMPIEZZA E CONCENTRAZIONE (13/11, pagina REGIME vista BREADTH). Concentrazione = SPY (pesi per capitalizzazione)
    contro RSP (S&P 500 a pesi uguali): se SPY batte RSP il mercato e' trainato da poche grandi societa'. Ampiezza = quota
    dei titoli dell'S&P (membri attuali) sopra la propria media a 50 e a 200 sedute. MERCATO STRETTO = SPY a meno del 3%
    dal massimo a 52 settimane con meno del 50% dei titoli sopra la media a 50 (rialzo sostenuto da pochi): sul backtest
    2021-2026 nei 3 mesi dopo SPY +1.7% contro +3.2% con mercato largo, cali piu' profondi, RSP +2 punti su SPY; la
    concentrazione alta da sola NON e' un segnale di rischio (SPY dopo ha reso di piu'). Serie settimanale per i grafici."""
    if "RSP" not in cache.columns or "SPY" not in cache.columns:
        return None
    cons = data("sp500_constituents.csv")
    if not os.path.exists(cons):
        return None
    df = pd.read_csv(cons)
    univ = [t for t in df["Symbol"].str.replace(".", "-", regex=False) if t in cache.columns]
    st = cache[univ].astype(float)
    ma50, ma200 = st.rolling(50).mean(), st.rolling(200).mean()
    a50 = (st > ma50).where(ma50.notna()).mean(axis=1) * 100
    a200 = (st > ma200).where(ma200.notna()).mean(axis=1) * 100
    spy, rsp = cache["SPY"].astype(float), cache["RSP"].astype(float)
    ratio = spy / rsp
    ratio_ma = ratio.rolling(252).mean()
    near_hi = spy / spy.rolling(252).max() > 0.97
    narrow = near_hi & (a50 < 50)
    d = pd.DataFrame({"spy": spy, "ratio": ratio, "ratio_ma": ratio_ma, "a50": a50, "a200": a200, "narrow": narrow}).dropna()
    if len(d) < 300:
        return None
    wk = d.resample("W").last().dropna().tail(weeks)
    wk["narrow"] = d["narrow"].resample("W").max().reindex(wk.index).fillna(False)   # settimana stretta se lo e' almeno un giorno
    base = float(wk["ratio"].iloc[0])
    series = [{"date": i.strftime("%Y-%m-%d"), "spy": round(float(r.spy), 2), "ratio": round(float(r.ratio / base * 100), 2),
               "ratio_ma": round(float(r.ratio_ma / base * 100), 2), "a50": round(float(r.a50), 1), "a200": round(float(r.a200), 1),
               "narrow": bool(r.narrow)} for i, r in wk.iterrows()]
    last = d.index[-1]
    return {"asof": last.strftime("%Y-%m-%d"),
            "conc_3m": round(float((ratio.iloc[-1] / ratio.iloc[-64] - 1) * 100), 2),
            "conc_vs_ma": round(float((ratio.iloc[-1] / ratio_ma.iloc[-1] - 1) * 100), 2),
            "a50": round(float(a50.iloc[-1]), 1), "a200": round(float(a200.iloc[-1]), 1),
            "spy_from_high": round(float((spy.iloc[-1] / spy.rolling(252).max().iloc[-1] - 1) * 100), 2),
            "narrow": bool(narrow.iloc[-1]), "series": series,
            # rapporto SPY/RSP GIORNALIERO (ultimi 3 anni) per il grafico della concentrazione con scelta del periodo
            "ratio_daily": [[i.strftime("%Y-%m-%d"), round(float(v), 5)] for i, v in ratio.dropna().tail(756).items()]}


def _conc_signal(cache) -> dict | None:
    """Segnali sul rapporto SPY/RSP (RSI del rapporto + curva 10-2, storia dal 2003): src/macro/concentration.py.
    Un errore (download, dati) non deve fermare il recap: la sezione resta senza riquadro."""
    try:
        from src.macro import concentration
        concentration.update()
        return concentration.signal(cache)
    except Exception as e:
        print(f"  [WARN] segnale di concentrazione non calcolato ({e})")
        return None


def _index_series() -> pd.DataFrame:
    """DataFrame {pid: curva del CONTO (base 100) per data} dai forward test reali: la serie live di
    web/portfolios.json (campo 'port': conto da $100.000 con meta' del capitale divisa fra le posizioni aperte,
    src.portfolio.account), cosi' blend e KPI sono coerenti con la pagina. NaN prima dell'attivazione."""
    pj = web("portfolios.json")
    if not os.path.exists(pj):
        return pd.DataFrame()
    cols = {p["id"]: _from_activation(p.get("live", []), "port")
            for p in json.load(open(pj)).get("portfolios", []) if p["id"] in PIDS}
    return pd.DataFrame(cols).sort_index()


def _from_activation(rows: list, key: str) -> pd.Series:
    """Curva di un portafoglio DAL GIORNO IN CUI SI ATTIVA (primo capitale investito), con base 100 alla
    seduta prima: si compra all'open, quindi il primo giorno rende gia' e il suo rendimento va contato.
    Le sedute da vuoto (event-driven in attesa del primo segnale: AI avvio 26/10, primo acquisto 27/10)
    restano NaN: piatte a 0% pesavano contro SPY nell'extra, nella beta e nelle correlazioni."""
    rows = [r for r in rows if r.get(key) is not None]
    k = next((i for i, r in enumerate(rows) if (r.get("value") or 0) > 0 or (r.get("invested") or 0) > 0), None)
    if k is None:
        return pd.Series(dtype=float)
    out = {r["date"]: r[key] for r in rows[k:]}
    if k > 0:
        base = rows[k - 1]["date"]                       # ultima seduta da vuoto: e' a 100
    else:
        cache = price_cache.load()
        prev = cache.index[cache.index < pd.Timestamp(rows[0]["date"])]
        base = prev[-1].strftime("%Y-%m-%d") if len(prev) else None
    if base:
        out[base] = 100.0
    return pd.Series(out).sort_index()


def _max_drawdown(curve: pd.Series) -> float:
    """Max drawdown % di una curva (indice/valore): minimo di (valore/picco_corrente - 1)."""
    peak = curve.cummax()
    return float((curve / peak - 1).min() * 100)


def _kpi(ret: pd.Series, bench_ret: pd.Series, curve: pd.Series,
         bench_curve: pd.Series | None = None) -> dict:
    """KPI da una serie di rendimenti giornalieri + benchmark allineato + curva cumulata.
    Se passi bench_curve (curva cumulata del benchmark), calcola anche max_rel_dd: il massimo
    drawdown della curva del RAPPORTO portafoglio/benchmark, cioe' la peggior fase di
    sottoperformance relativa (quanto terreno ha ceduto vs SPY dal suo massimo vantaggio)."""
    d = pd.concat([ret, bench_ret], axis=1, keys=["p", "b"]).dropna()
    beta = None
    if len(d) >= 2 and d["b"].var() > 0:
        beta = float(np.cov(d["p"], d["b"])[0, 1] / d["b"].var())
    vol_ann = float(ret.std() * np.sqrt(TRADING_DAYS) * 100) if len(ret) > 1 else None
    tot = float((curve.iloc[-1] / curve.iloc[0] - 1) * 100) if len(curve) else None
    out = {"ret_tot": round(tot, 2) if tot is not None else None,
           "beta": round(beta, 2) if beta is not None else None,
           "vol_ann": round(vol_ann, 1) if vol_ann is not None else None,
           "max_dd": round(_max_drawdown(curve), 2) if len(curve) else None}
    # max relative drawdown: drawdown della curva del rapporto port/bench (allineato per data).
    if bench_curve is not None and len(curve):
        rel = (curve / bench_curve).dropna()
        out["max_rel_dd"] = round(_max_drawdown(rel), 2) if len(rel) >= 2 else None
        # ALFA (11/11, pagina COMPARE): Jensen sul periodo del test, senza tasso privo di rischio:
        # rendimento - beta x rendimento del benchmark NELLE STESSE SEDUTE = quanto resta tolta l'esposizione al mercato
        bc = bench_curve.reindex(curve.index).dropna()
        if beta is not None and tot is not None and len(bc) >= 2:
            out["alpha"] = round(tot - beta * float((bc.iloc[-1] / bc.iloc[0] - 1) * 100), 2)
    return out


# BLEND predefiniti: sottoinsiemi di portafogli combinati equal-weight. Il primo (ALL) e' il
# meta completo. Gli altri sono "ricette" tematiche. id, nome, elenco di pid, descrizione.
# `short` = etichetta breve per il TAB (iniziali dei componenti); `name` = titolo completo nella vista.
# 18/12: ALL piu' tre blend: SECTOR REBOUND, DEFENSIVE e BEST (i migliori di adesso); tolti 'cs' (Contrarian + Smart
# Value) e 'mbms' (Strong Momentum + Smart Value + Smart Def).
# CATEGORIE della pagina PORTFOLIOS (unica fonte: la pagina legge gli id da recap.json "categories"; titoli e
# spiegazioni restano nella pagina). Servono al blend BEST = il migliore di ogni categoria adesso.
CATEGORIES = {
    "smart":    ["smartmoney", "smartdip", "smartdef", "smartevent"],
    "balanced": ["core", "balanced_dip"],
    "defense":  ["minvar", "quality", "contrarian"],
    "monthly":  ["contrarian_aggr", "aggressive", "momdrop"],
    "etf":      ["regime", "regime_dip", "sectoretf", "etfrebound", "sectorrebound", "sectorreboundlr"],
    "claude":   ["sectorreboundclaude", "momentumpullbackclaude", "qualityclaude", "postearningclaude",
                 "regimeclaude", "regimedipclaude", "aieventsclaude", "aggressiveclaude", "contrarianclaude"],   # 24/12: i portafogli controllati da Claude (fuori dai blend: ALL e BEST)
    "long":     ["longterm", "longterm_all"],
    "theme":    ["cyberrebound"],   # 02/01/2027 THEMATIC: portafogli su un tema (fuori dal blend BEST, resta in ALL)
    "event":    ["postearning", "ainews", "aireported", "aievents", "aimovers"],
}
# 25/12 (deciso con l'utente): i portafogli CLAUDE restano fuori dai blend (ALL e BEST); hanno il loro blend CLAUDE, un conto
# vero (claude_blend_portfolio) mostrato fra i BLENDED della pagina. Restano nei KPI per portafoglio e nelle correlazioni.
BLEND_PIDS = [p for p in PIDS if p not in CATEGORIES["claude"]]
BLENDS = [
    {"id": "all", "name": "ALL", "short": "ALL", "pids": BLEND_PIDS,
     "desc": "All forward tests equally weighted, except the CLAUDE ones (they have their own blend, CLAUDE): the full diversified basket."},
    # 14/11: i due SECTOR REBOUND insieme. Stesso segnale (ETF di settore in ipervenduto), titoli diversi: upside piu'
    # alto (i piu' scesi) e LOW-RISK piu' alto (i piu' calmi), correlazione 0.37. Forward test 1/9-12/11: 50/50 +12.3%,
    # vol 15.2%, DD -1.3%, rendimento/vol 0.81 contro 0.63-0.65 dei due da soli; mescolare i fattori in un solo
    # portafoglio (upside + lowrisk, minimo dei due...) rendeva meno (0.48-0.68).
    {"id": "srb", "name": "SECTOR REBOUND", "short": "SECTOR REBOUND",
     "pids": ["sectorrebound", "sectorreboundlr"],
     "desc": "The two SECTOR REBOUND sleeves together: same timing (a sector ETF sold too hard), different stocks "
             "&mdash; the highest-upside names, which fell the most and bounce the most, and the calmest ones, which "
             "fall less. They move differently (correlation ~0.4), so together they kept most of the return with "
             "a much smaller drawdown than either alone. CAVEAT: few signals so far."},
    {"id": "def", "name": "DEFENSIVE", "short": "DEFENSIVE",
     "pids": ["contrarian", "minvar", "smartdef", "quality"],
     "desc": "The most defensive mix: value CONTRARIAN + MINIMUM VARIANCE (the most stable names) + SMART "
             "DEFENSIVE (smart money on calm stocks) + QUALITY (high-quality businesses). Four different "
             "low-beta angles &mdash; value, pure low-volatility, informed buying on steady names, quality "
             "&mdash; so the blend's beta and drawdown are among the lowest: a capital-preservation basket "
             "that barely rides with the market, not a return engine."},
    {"id": "best", "name": "BEST", "short": "BEST", "pids": "best",
     "desc": "The best portfolio of each category except CLAUDE (highest account return so far), picked again at every update. "
             "CAVEAT: picked with hindsight &mdash; the curve shows how today's winners did, not what you would have "
             "earned holding this blend from the start."},
]


def _blend_stock_corr(pids: list, cache) -> dict | None:
    """Correlazione INTERNA del blend sui TITOLI: unisce i titoli ATTIVI di tutti i portafogli del
    blend (unione dei book correnti) e calcola la matrice di correlazione sui rendimenti giornalieri,
    su TUTTA la storia prezzi. Analogo diretto di internal_corr delle schede, ma sul paniere unito.
    Risponde a 'il paniere finale di azioni e' diversificato?' (diverso dalla corr TRA i portafogli,
    che misura la diversificazione strategica delle curve)."""
    tickers = set()
    for pid in pids:
        p = data(f"portfolio_state_{pid}.json")
        if os.path.exists(p):
            tickers.update(json.load(open(p)).get("positions", {}).keys())
    tickers = sorted(tickers)
    if len(tickers) < 2:
        return None
    cols = {}
    for tk in tickers:
        s = price_cache.series(cache, tk)
        if s is None or len(s) < 3:
            continue
        cols[tk] = s.pct_change()
    if len(cols) < 2:
        return None
    cc = pd.DataFrame(cols).dropna(how="all").corr().round(2)
    labels = list(cc.columns)
    rows = [[None if pd.isna(v) else float(v) for v in cc.loc[r]] for r in labels]
    off = [cc.iat[i, j] for i in range(len(labels)) for j in range(len(labels))
           if i < j and not pd.isna(cc.iat[i, j])]
    avg = round(float(np.mean(off)), 2) if off else None
    return {"labels": labels, "rows": rows, "avg": avg}


def _blend_curve(I: pd.DataFrame, pids: list, dates: list):
    """Curva (base 100) e rendimenti giornalieri di un blend equal-weight dei `pids`, ribilanciato
    MENSILMENTE: i pesi si rimettono a 1/n_attivi a inizio mese e poi DRIFTANO col rendimento dei
    singoli fino al mese dopo (piu' realistico del giornaliero, allineato ai portafogli sotto)."""
    sub = I[[p for p in pids if p in I.columns]]
    rets = sub.pct_change()

    def ew(day):
        attivi = [c for c in sub.columns if not pd.isna(sub.loc[day, c])]
        return {c: 1.0 / len(attivi) for c in attivi} if attivi else {}

    curve = pd.Series(index=dates, dtype=float)
    curve.iloc[0] = 100.0
    bret = pd.Series(index=dates, dtype=float)
    w, cur_month, idx = ew(dates[0]), dates[0][:7], 100.0
    for i in range(1, len(dates)):
        d = dates[i]
        if d[:7] != cur_month:
            cur_month = d[:7]
            w = ew(d)
        elif any(c not in w for c in sub.columns if not pd.isna(sub.loc[d, c])):
            # 14/11: un componente che si ATTIVA a meta' mese (event-driven al primo segnale) entra SUBITO, pesi a
            # 1/n_attivi quel giorno; prima aspettava il mese dopo (SECTOR REBOUND, attivo dal 23/9, entrava a ottobre)
            w = ew(d)
        day_r, wsum, new_w = 0.0, 0.0, {}
        for c, wc in w.items():
            rc = rets.loc[d, c]
            if pd.isna(rc):
                new_w[c] = wc; wsum += wc; continue
            day_r += wc * rc
            new_w[c] = wc * (1 + rc); wsum += wc * (1 + rc)
        w = {c: v / wsum for c, v in new_w.items()} if wsum > 0 else w
        bret.iloc[i] = day_r
        idx *= (1 + day_r)
        curve.iloc[i] = idx
    return curve, bret


def main():
    cache = price_cache.load()
    I = _index_series()
    if I.empty:
        raise RuntimeError("nessuno stato portafoglio: genera i forward test prima del recap")
    dates = list(I.index)
    start = dates[0]

    # ── benchmark SPY allineato alle stesse date (base 100 sulla prima) ──
    bser = price_cache.series(cache, BENCH)
    b = pd.Series({d: float(bser[bser.index <= pd.Timestamp(d)].iloc[-1])
                   for d in dates if len(bser[bser.index <= pd.Timestamp(d)])})
    b_curve = b / b.iloc[0] * 100
    b_ret = b.pct_change()

    # ── ogni BLEND: curva, KPI, serie vs SPY (curve dei CONTI dei portafogli) ──
    blends = []
    def _ret(pid):
        sr = I[pid].dropna()
        return float(sr.iloc[-1] / sr.iloc[0] - 1) if len(sr) >= 2 else None
    for cfg in BLENDS:
        cand = cfg["pids"]
        if cand == "best":     # il migliore di ogni categoria adesso: rendimento del conto dall'inizio, all'ultima seduta
            cand = []
            for cat, ids in CATEGORIES.items():
                if cat in ("claude", "theme"):
                    continue
                rk = sorted(((r, p) for p in ids if p in I.columns and (r := _ret(p)) is not None), reverse=True)
                if rk:
                    cand.append(rk[0][1])
        pids = [p for p in cand if p in I.columns]
        if len(pids) < 1:
            continue

        def _view(mat):
            # 14/11: il blend PARTE dal giorno in cui si attiva il primo componente (la seduta base a 100), non dalla
            # data piu' vecchia di tutti i portafogli: prima restava piatto e l'extra/alfa contro SPY contava sedute
            # in cui non era investito. SPY e' ribasato sullo stesso giorno.
            act = I[[p for p in pids if p in I.columns]].notna().any(axis=1)
            bd = [d for d in dates if bool(act.get(d, False))]
            if len(bd) < 2:
                bd = dates
            bc = b.reindex(bd).ffill()
            bc = bc / bc.iloc[0] * 100
            cv, br = _blend_curve(mat, pids, bd)
            kp = _kpi(br, bc.pct_change(), cv, bc)
            kp["extra"] = round(kp["ret_tot"] - (bc.iloc[-1] - 100), 2) \
                if kp["ret_tot"] is not None else None
            sr = [{"date": d, "meta": round(float(cv[d]), 2),
                   "bench": round(float(bc[d]), 2) if d in bc.index and pd.notna(bc[d]) else None}
                  for d in bd]
            return kp, sr
        kpi, series = _view(I)
        blends.append({"id": cfg["id"], "name": cfg["name"], "short": cfg.get("short"),
                       "desc": cfg["desc"],
                       # testi italiani (texts_it.py): se mancano la pagina usa l'inglese
                       "desc_it": BLEND_IT.get(cfg["id"], {}).get("desc", ""),
                       "tagline_it": BLEND_IT.get(cfg["id"], {}).get("tagline", ""),
                       "pids": pids, "components": [NAMES[p] for p in pids],
                       "kpi": kpi, "series": series,
                       "stock_corr": _blend_stock_corr(pids, cache)})

    # ── KPI per singolo portafoglio (stesso benchmark SPY, per confronto omogeneo) ──
    per_pf = []
    for pid in PIDS:
        if pid not in I.columns:
            continue
        s = I[pid].dropna()
        if len(s) < 2:
            continue
        k = _kpi(s.pct_change(), b_ret, s, b_curve)
        k.update({"id": pid, "name": NAMES[pid]})
        per_pf.append(k)

    # ── matrici di correlazione (rendimenti giornalieri, A COPPIE) ──
    # Ogni coppia usa le sedute in cui sono attivi ENTRAMBI: un portafoglio partito tardi (SMART POST
    # EARNING, attivo dal 22/09) accorcia solo le sue coppie, non il campione di tutti (prima: sedute
    # in cui TUTTI hanno un dato -> 26 invece di 39). Sotto CORR_MIN_N sedute comuni la cella resta vuota.
    # Sulle curve dei CONTI (21/12: la vista a pesi uguali dei soli titoli e' stata tolta).
    CORR_MIN_N = 10

    def _corr_matrix(df):
        r = df.pct_change(fill_method=None).dropna(how="all")
        if len(r) < 2:
            return None, 0
        cc = r.corr(min_periods=CORR_MIN_N).round(2)
        ok = r.notna().astype(int)
        nn = ok.T @ ok                                    # sedute comuni per coppia
        return {"labels": [NAMES[c] for c in cc.columns], "ids": list(cc.columns),
                "rows": [[None if pd.isna(v) else float(v) for v in cc.loc[row]] for row in cc.index],
                "n": [[int(nn.loc[row, c]) for c in cc.columns] for row in cc.index]}, int(nn.values.max())
    corr_matrix, corr_n = _corr_matrix(I)

    # retrocompat: `meta` resta il blend ALL (prima chiave del frontend esistente)
    meta_kpi = next((bl["kpi"] for bl in blends if bl["id"] == "all"), None)
    meta_series = next((bl["series"] for bl in blends if bl["id"] == "all"), [])

    out = {"updated": pd.Timestamp.today().strftime("%Y-%m-%d"),
           "start": start, "benchmark": BENCH,
           "n_portfolios": len([p for p in BLEND_PIDS if p in I.columns]),   # quelli del blend ALL
           "corr_sessions": corr_n,              # sedute della coppia piu' lunga (ogni cella ha le sue: "n")
           "meta": meta_kpi, "series": meta_series,
           "blends": blends, "per_portfolio": per_pf, "categories": CATEGORIES,
           "correlation": corr_matrix,
           # matrice di correlazione di TUTTI i titoli attivi (unione dei book di ogni portafoglio),
           # su tutta la storia prezzi. Il frontend ne estrae la sottomatrice dei titoli selezionati
           # in COMPARE (correlazione tra le singole azioni del paniere combinato).
           "stock_corr_all": _blend_stock_corr(PIDS, cache),
           "spy_momentum": spy_momentum(cache),
           "sector_momentum": sector_momentum(cache),
           "sector_mom121": sector_mom121(cache),
           "etf_mom121": etf_mom121(cache),
           "breadth": breadth_data(cache),
           "conc_signal": _conc_signal(cache)}

    os.makedirs(WEB_DIR, exist_ok=True)
    with open(OUT, "w") as f:
        json.dump(out, f, separators=(",", ":"))
    msg = ", ".join(f"{bl['name'].split('—')[-1].strip()} {bl['kpi']['ret_tot']:+.1f}%"
                    for bl in blends)
    print(f"Salvato {OUT}: {len(blends)} blend ({msg}), correlazioni a coppie fino a {corr_n} sedute.")


if __name__ == "__main__":
    main()
