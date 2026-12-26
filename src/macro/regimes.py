"""
regimes.py — Regime macro USA dal 1966: cosa fa la Fed e cosa fa l'inflazione (pagina MACRO, 09/12/2026).

DATI (pubblici, senza chiave), tabella MENSILE in data/macro/:
  FRED          tassi, inflazione, lavoro, produzione, credito, dollaro, petrolio (storia completa)
  Ken French    rendimenti mensili di mercato, fattori accademici long-short e 12 settori
  Yahoo         oro, rame, argento (futures) e S&P 500 per la coda recente
  static_history.csv  oro/rame/argento della Banca Mondiale (1960-2024) e S&P/CAPE di Shiller (fino al 2023):
                storia che non cambia, convertita una volta (--bootstrap) perche' su GitHub non ci sono lettori Excel

REGIME = Fed x inflazione, 6 stati:
  Fed: alza (Fed funds +0.25 punti o piu' in 6 mesi, strettamente sopra), taglia (sotto -0.25), altrimenti ferma
  inflazione: direzione su 6 mesi della media a 3 mesi del CPI a/a, con isteresi (cambia solo oltre +-0.25)
I rendimenti per stato sono quelli del mese DOPO quello in cui lo stato si conosce (2 mesi di ritardo sul dato);
"robusto" = stesso segno nel 1966-95 e nel 1996-oggi e |t| >= 1.5 sul totale. Test del 09/12: "Fed ferma +
inflazione in calo" e' lo stato migliore per le azioni (+18%/a sopra la liquidita', quasi tutto dal 1996: prima la
Fed si fermava di rado); oro e petrolio rendono di piu' con l'inflazione in salita.
Le 4 fasi crescita x inflazione (colonna phase) restano solo come dato: nei test non servivano a scegliere.

RECESSIONI: la pagina mostra solo quanto spesso c'e' stata una recessione in ogni regime (recession_by_state).
Il modello sulla curva dei tassi (recession_model) resta qui ma non si pubblica piu' (09/12): sopra l'80% l'aveva
imparato dal solo 1980-82 e nel 2023-25 ha detto 90-95% senza che arrivasse nulla.

Uso:  python -m src.macro.regimes                  # scarica e scrive web/macro.json e web/macro_history.json
      python -m src.macro.regimes --no-download    # solo ricalcolo dai CSV di data/macro/
      python -m src.macro.regimes --bootstrap WB.xlsx SHILLER.xls   # una volta: storia statica
"""
import argparse
import io
import json
import os
import re
import time
import urllib.request
import zipfile

import numpy as np
import pandas as pd

from src.paths import data, web

DIR = data("macro")
MONTHLY = os.path.join(DIR, "monthly.csv")
RETURNS = os.path.join(DIR, "returns.csv")
STATIC = os.path.join(DIR, "static_history.csv")
DAILY_FF = os.path.join(DIR, "fed_funds_daily.csv")   # tasso effettivo giornaliero (DFF): il mese in corso
OUT_NOW = web("macro.json")
OUT_HIST = web("macro_history.json")
UA = {"User-Agent": "Mozilla/5.0 (macro research script)"}
START = "1966-01-01"

FRED = ["FEDFUNDS", "TB3MS", "GS2", "GS10", "BAA", "CPIAUCSL", "CPILFESL", "UNRATE", "INDPRO", "PAYEMS", "USREC",
        "WTISPLC", "PPIACO", "TWEXMMTH", "DTWEXAFEGS", "DFII10", "T10YIE", "BAMLH0A0HYM2", "SAHMREALTIME", "ICSA",
        "M2SL"]
FRENCH = {"f3": "F-F_Research_Data_Factors_CSV.zip", "f5": "F-F_Research_Data_5_Factors_2x3_CSV.zip",
          "mom": "F-F_Momentum_Factor_CSV.zip", "ind": "12_Industry_Portfolios_CSV.zip",
          "var": "Portfolios_Formed_on_VAR_CSV.zip"}
FRENCH_URL = "https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/"

PHASES = {1: "Recovery", 2: "Overheating", 3: "Stagflation", 4: "Slowdown"}
G_TH, I_TH = 0.75, 0.25          # soglie dell'isteresi (punti percentuali di variazione su 6 mesi)

# Epoche: periodizzazione storica (fatti del passato, non da aggiornare; l'ultima e' aperta)
ERAS = [   # confini scelti a mano su svolte note; i NUMERI nei testi vengono dai dati ({...}, vedi build)
    {"id": "inflation", "name": "The Great Inflation", "start": "1966-01", "end": "1981-12",
     "story": "Inflation climbs from {infl_first}% to a peak of {infl_max}%, two oil shocks (1973-74, 1979), the dollar "
              "leaves gold and the Fed funds rate peaks at {ff_max}%. Stocks go nowhere in real terms; gold grows {gold_x} times."},
    {"id": "disinflation", "name": "The Great Disinflation", "start": "1982-01", "end": "1999-12",
     "story": "Volcker breaks inflation: the 10-year yield falls from {y10_start}% to {y10_end}% over two decades while "
              "real rates stay high. The longest bull market in bonds and stocks, ending in the dot-com bubble."},
    {"id": "commodities", "name": "Bubble, Bust and Commodities", "start": "2000-01", "end": "2008-12",
     "story": "The tech bubble bursts and the Fed cuts hard, the dollar weakens and China drives a commodity "
              "super-cycle (oil from ${oil_min} to ${oil_max} a barrel). It ends in the 2008 financial crisis with rates at {ff_end}%."},
    {"id": "zirp", "name": "Zero Rates", "start": "2009-01", "end": "2020-12",
     "story": "The Fed funds rate sits near {ff_min}% for years, quantitative easing, inflation averages {infl_avg}%. "
              "Growth stocks lead; the 2020 Covid crash is the shortest bear market on record."},
    {"id": "reinflation", "name": "Inflation Returns", "start": "2021-01", "end": None,
     "story": "Post-Covid inflation peaks at {infl_max}%, driven first by energy and supply costs; the Fed lifts rates "
              "to {ff_max}% and the 10-year yield goes from {y10_start}% to {y10_end}%. Gold grows {gold_x} times; oil "
              "spikes again in 2026."},
]

# righe della mappa di calore: (chiave nei rendimenti, etichetta, gruppo)
ASSETS = [("eq_x", "US stocks (over cash)", "Asset classes"), ("bond_x", "10Y Treasury (over cash)", "Asset classes"),
          ("gold", "Gold (over cash)", "Asset classes"), ("oil", "Oil (over cash)", "Asset classes"), ("usd", "US dollar", "Asset classes"),
          ("value", "Value (cheap minus expensive)", "Factors"), ("quality", "Quality (profitable minus weak)", "Factors"),
          ("mom", "Momentum (winners minus losers)", "Factors"), ("lowvol", "Low volatility (calm minus volatile)", "Factors"),
          ("ind_Enrgy", "Energy", "Sectors vs market"), ("ind_Utils", "Utilities", "Sectors vs market"),
          ("ind_Hlth", "Health care", "Sectors vs market"), ("ind_NoDur", "Consumer staples", "Sectors vs market"),
          ("ind_Durbl", "Consumer durables (autos...)", "Sectors vs market"), ("ind_Shops", "Retail", "Sectors vs market"),
          ("ind_BusEq", "Technology", "Sectors vs market"), ("ind_Money", "Financials", "Sectors vs market"),
          ("ind_Manuf", "Manufacturing", "Sectors vs market"), ("ind_Chems", "Chemicals", "Sectors vs market"),
          ("ind_Telcm", "Telecom", "Sectors vs market")]


# ───────────────────────────── dati ─────────────────────────────

def _get(url: str) -> bytes:
    return urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=90).read()


def _fred(sid: str) -> pd.Series:
    d = pd.read_csv(io.BytesIO(_get(f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={sid}")))
    d.columns = ["date", sid]
    s = pd.to_numeric(d[sid], errors="coerce")
    s.index = pd.to_datetime(d["date"])
    return s.dropna().resample("ME").mean()


def _fred_daily(sid: str, days: int = 400) -> pd.Series:
    """Serie giornaliera FRED cosi' com'e' (senza medie mensili), ultimi `days` giorni."""
    start = (pd.Timestamp.now() - pd.Timedelta(days=days)).strftime("%Y-%m-%d")
    d = pd.read_csv(io.BytesIO(_get(f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={sid}&cosd={start}")))
    d.columns = ["date", sid]
    s = pd.to_numeric(d[sid], errors="coerce")
    s.index = pd.to_datetime(d["date"])
    return s.dropna()


def load_daily_ff() -> pd.Series | None:
    if not os.path.exists(DAILY_FF):
        return None
    d = pd.read_csv(DAILY_FF, index_col=0, parse_dates=True).iloc[:, 0]
    return d.dropna()


def french_table(raw: bytes, table: int = 0) -> pd.DataFrame:
    """Prima tabella mensile di un file CSV (zippato) della Ken French Data Library, in decimali."""
    z = zipfile.ZipFile(io.BytesIO(raw))
    lines = z.read(z.namelist()[0]).decode("latin1").splitlines()
    tabs, cur, hdr = [], [], None
    for ln in lines:
        if re.match(r"^\s*\d{6}\s*,", ln):
            cur.append(ln)
            continue
        if cur:
            tabs.append((hdr, cur))
            cur = []
        if ln.strip().startswith(","):
            hdr = [c.strip() for c in ln.split(",")[1:]]
    if cur:
        tabs.append((hdr, cur))
    hdr, rows = tabs[table]
    df = pd.read_csv(io.StringIO("\n".join(rows)), header=None)
    df.columns = ["ym"] + hdr
    df.index = pd.to_datetime(df["ym"].astype(str), format="%Y%m") + pd.offsets.MonthEnd(0)
    return df.drop(columns="ym").apply(pd.to_numeric, errors="coerce").replace([-99.99, -999], np.nan) / 100


def bootstrap(wb_xlsx: str, shiller_xls: str):
    """Una volta (in locale, servono openpyxl e xlrd): storia statica da Banca Mondiale e Shiller."""
    wb = pd.read_excel(wb_xlsx, sheet_name="Monthly Prices", header=None)
    names = wb.iloc[4].tolist()
    body = wb.iloc[6:]
    idx = pd.to_datetime(body[0].astype(str), format="%YM%m", errors="coerce") + pd.offsets.MonthEnd(0)
    col = lambda pat: next(i for i, n in enumerate(names) if isinstance(n, str) and re.search(pat, n, re.I))
    out = pd.DataFrame({k: pd.to_numeric(body[col(p)], errors="coerce").values
                        for k, p in (("GOLD", r"^Gold"), ("COPPER", r"^Copper"), ("SILVER", r"^Silver"))}, index=idx)
    out = out[out.index.notna()]
    sh = pd.read_excel(shiller_xls, sheet_name="Data", header=None).iloc[8:, [0, 1, 12]]
    sh.columns = ["d", "SP", "CAPE"]
    sh = sh[pd.to_numeric(sh["d"], errors="coerce").notna()]
    sh.index = pd.to_datetime(sh["d"].astype(float).map(lambda x: f"{int(x)}-{int(round((x % 1) * 100)):02d}"),
                              format="%Y-%m") + pd.offsets.MonthEnd(0)
    out = out.join(sh[["SP", "CAPE"]].apply(pd.to_numeric, errors="coerce"), how="outer")
    os.makedirs(DIR, exist_ok=True)
    out.loc["1950":].to_csv(STATIC, index_label="date", float_format="%.6g")
    print(f"static_history.csv: {len(out.loc['1950':])} mesi")


def refresh(verbose: bool = True) -> tuple:
    """Scarica tutto e riscrive data/macro/monthly.csv e returns.csv. Una fonte che non risponde tiene i valori
    del file esistente (niente buchi da un errore di rete)."""
    old_m = pd.read_csv(MONTHLY, index_col=0, parse_dates=True) if os.path.exists(MONTHLY) else pd.DataFrame()
    old_r = pd.read_csv(RETURNS, index_col=0, parse_dates=True) if os.path.exists(RETURNS) else pd.DataFrame()
    M, failed = {}, []
    for s in FRED:
        try:
            M[s] = _fred(s)
            time.sleep(0.3)
        except Exception:
            failed.append(s)
            if s in old_m.columns:
                M[s] = old_m[s].dropna()
    m = pd.DataFrame(M)
    # tasso Fed GIORNALIERO (12/12): la media mensile esce il mese dopo, il giornaliero il giorno dopo; serve a
    # vedere un rialzo/taglio gia' fatto nel mese in corso (fed_nowcast). Se non risponde resta il file salvato.
    try:
        os.makedirs(DIR, exist_ok=True)
        _fred_daily("DFF").to_csv(DAILY_FF, index_label="date", header=["DFF"])
    except Exception:
        failed.append("DFF")
    # dollaro: indice "major currencies" (1973-2019) agganciato al broad AFE (2006-) sul periodo comune
    if {"TWEXMMTH", "DTWEXAFEGS"} <= set(m.columns):
        a, b = m["TWEXMMTH"], m["DTWEXAFEGS"]
        k = (a / b).dropna().loc["2006":"2019"].mean()
        m["USD"] = (b * k).combine_first(a)
    st = pd.read_csv(STATIC, index_col=0, parse_dates=True) if os.path.exists(STATIC) else pd.DataFrame()
    try:
        import yfinance as yf
        for c, t in (("GOLD", "GC=F"), ("COPPER", "HG=F"), ("SILVER", "SI=F"), ("SPX", "^GSPC")):
            y = yf.download(t, start="1990-01-01", progress=False, auto_adjust=False)["Close"].squeeze()
            y = y.resample("ME").mean()
            base = st[c if c != "SPX" else "SP"].dropna() if len(st) else pd.Series(dtype=float)
            kk = (base / y).dropna().loc["2015":].median() if len(base) else 1.0
            kk = 1.0 if pd.isna(kk) else kk
            m[c] = base.combine_first(y * kk) if len(base) else y
    except Exception:
        failed.append("yahoo")
        for c in ("GOLD", "COPPER", "SILVER", "SPX"):
            if c in old_m.columns:
                m[c] = old_m[c]
    if "CAPE" in st.columns:
        m["CAPE"] = st["CAPE"]
    # rendimenti
    F = {}
    for k, f in FRENCH.items():
        try:
            F[k] = french_table(_get(FRENCH_URL + f))
            time.sleep(0.3)
        except Exception:
            failed.append("french:" + k)
    if len(F) == len(FRENCH):
        f3, f5, mom, ind, var = F["f3"], F["f5"], F["mom"], F["ind"], F["var"]
        R = pd.DataFrame(index=f3.index)
        R["rf"] = f3["RF"]
        R["eq"] = f3["Mkt-RF"] + f3["RF"]
        R["value"], R["mom"], R["quality"] = f3["HML"], mom["Mom"], f5["RMW"]
        R["lowvol"] = var["Lo 20"] - var["Hi 20"]
        for c in ind.columns:
            R["ind_" + c] = ind[c] - R["eq"]
    else:
        R = old_r.copy()
    R = R.reindex(R.index.union(m.index[m.index >= R.index.min()]))
    y = m["GS10"] / 100
    D = (1 - (1 + y / 2) ** -20) / y                  # duration modificata di un par bond a 10 anni
    R["bond10"] = (y.shift(1) / 12 - D.shift(1) * y.diff()).reindex(R.index)
    for c, s in (("gold", "GOLD"), ("oil", "WTISPLC"), ("usd", "USD")):
        R[c] = m[s].pct_change(fill_method=None).reindex(R.index)
    R = R[R.index <= m.index.max()]
    os.makedirs(DIR, exist_ok=True)
    m.loc["1950":].to_csv(MONTHLY, index_label="date", float_format="%.6g")
    R.to_csv(RETURNS, index_label="date", float_format="%.6g")
    if verbose:
        print(f"  macro: {m.shape[1]} serie fino al {m.dropna(how='all').index.max():%Y-%m}, rendimenti fino al "
              f"{R['eq'].dropna().index.max():%Y-%m}" + (f" | non scaricate: {failed}" if failed else ""), flush=True)
    return m, R


# ───────────────────────────── modello ─────────────────────────────

def features(m: pd.DataFrame) -> pd.DataFrame:
    m = m.copy()
    # buchi interni (ottobre 2025, chiusura del governo USA: CPI e disoccupazione mai pubblicati): interpolati,
    # mai la coda (un dato non ancora uscito resta vuoto)
    for c in ("CPIAUCSL", "CPILFESL", "UNRATE", "INDPRO", "PAYEMS", "M2SL"):
        if c in m:
            m[c] = m[c].interpolate(limit=2, limit_area="inside")
    yoy = lambda s, n=12: (s / s.shift(n) - 1) * 100
    f = pd.DataFrame(index=m.index)
    f["infl"], f["core"] = yoy(m["CPIAUCSL"]), yoy(m["CPILFESL"])
    f["core3"] = ((m["CPILFESL"] / m["CPILFESL"].shift(3)) ** 4 - 1) * 100
    f["infl3m"] = ((m["CPIAUCSL"] / m["CPIAUCSL"].shift(3)) ** 4 - 1) * 100
    f["infl_s"] = f["infl"].rolling(3).mean()
    f["infl_dir"] = f["infl_s"] - f["infl_s"].shift(6)
    f["ip"] = yoy(m["INDPRO"])
    f["ip_s"] = f["ip"].rolling(3).mean()
    f["ip_dir"] = f["ip_s"] - f["ip_s"].shift(6)
    f["unr"] = m["UNRATE"]
    f["unr_gap"] = m["UNRATE"] - m["UNRATE"].rolling(12).min()
    f["pay3"] = m["PAYEMS"].diff().rolling(3).mean()
    f["ff"] = m["FEDFUNDS"]
    f["ff_chg6"] = m["FEDFUNDS"] - m["FEDFUNDS"].shift(6)
    f["y10"], f["y2"] = m["GS10"], m.get("GS2")
    f["y10_chg12"] = m["GS10"] - m["GS10"].shift(12)
    f["curve"] = m["GS10"] - m["TB3MS"]
    f["curve_min12"] = f["curve"].rolling(12).min()
    f["real_ff"] = m["FEDFUNDS"] - f["infl"]
    f["real10"] = m["GS10"] - f["infl"]
    f["tips10"] = m.get("DFII10")
    f["credit"] = m["BAA"] - m["GS10"]
    f["credit_chg6"] = f["credit"] - f["credit"].shift(6)
    f["hy"] = m.get("BAMLH0A0HYM2")
    f["oil"] = m["WTISPLC"]
    f["oil_yoy"] = yoy(m["WTISPLC"])
    f["usd_yoy"] = yoy(m["USD"])
    f["gold_yoy"] = yoy(m["GOLD"])
    f["spx_yoy"] = yoy(m["SPX"]) if "SPX" in m else np.nan
    f["sahm"] = m.get("SAHMREALTIME")
    f["claims"] = m.get("ICSA")
    f["rec"] = m["USREC"]
    # fase con isteresi
    g = i = 0
    gs, is_ = [], []
    for gd, idr in zip(f["ip_dir"], f["infl_dir"]):
        if pd.notna(gd):
            g = 1 if gd > G_TH else (-1 if gd < -G_TH else g)
        if pd.notna(idr):
            i = 1 if idr > I_TH else (-1 if idr < -I_TH else i)
        gs.append(g)
        is_.append(i)
    f["g_up"], f["i_up"] = gs, is_
    code = {(1, -1): 1, (1, 1): 2, (-1, 1): 3, (-1, -1): 4}
    f["phase"] = [code.get((a, b), np.nan) for a, b in zip(gs, is_)]
    # oltre l'ultimo mese con crescita e inflazione note la fase non si conosce (l'isteresi la trascinerebbe)
    known = f[["infl", "ip"]].dropna()
    if len(known):
        f.loc[f.index > known.index[-1], "phase"] = np.nan
    return f


def _outcome_at(f: pd.DataFrame, eq: pd.Series, i: int) -> tuple:
    """Esito del mese i e le condizioni scattate. B: recessione o disoccupazione +1 punto entro 18 mesi, o Borsa -20%
    entro 12; altrimenti C: core +1 punto o inflazione +2 in 12 mesi; altrimenti A."""
    w = f.iloc[i + 1:i + 19]
    e = eq.iloc[i:i + 13].dropna()
    why = []
    if w["rec"].max() == 1:
        why.append("recession")
    if (w["unr"].max() - f["unr"].iloc[i]) >= 1.0:
        why.append("jobless +1")
    if len(e) > 6 and (e / e.cummax() - 1).min() <= -0.20:
        why.append("stocks -20%")
    if why:
        return "B", why
    c12 = f["core"].iloc[i + 12] - f["core"].iloc[i]
    i12 = f["infl"].iloc[i + 12] - f["infl"].iloc[i]
    if c12 >= 1.0:
        why.append("core +1")
    if i12 >= 2.0:
        why.append("inflation +2")
    return ("C", why) if why else ("A", [])


def outcomes(f: pd.DataFrame, R: pd.DataFrame, reasons: bool = False):
    """Cosa e' successo dopo ogni mese (vedi _outcome_at). Vuoto se i 18 mesi non sono finiti.
    Con reasons=True restituisce anche le condizioni scattate per ogni mese."""
    eq = (1 + R["eq"].fillna(0)).cumprod().reindex(f.index)
    out = pd.Series(np.nan, index=f.index, dtype=object)
    why = {}
    last_rec = f["rec"].last_valid_index()
    for i, d in enumerate(f.index):
        if i + 18 >= len(f) or f.index[i + 18] > last_rec:
            break
        out.iloc[i], why[d] = _outcome_at(f, eq, i)
    return (out, why) if reasons else out


def _logit_fit(x: np.ndarray, y: np.ndarray, iters: int = 50) -> tuple:
    """Regressione logistica a una variabile (Newton), con una piccola penalita' per stabilita'."""
    X = np.column_stack([np.ones(len(x)), x])
    w = np.zeros(2)
    for _ in range(iters):
        p = 1 / (1 + np.exp(-X @ w))
        g = X.T @ (y - p) - 1e-3 * w
        H = -(X.T * (p * (1 - p))) @ X - 1e-3 * np.eye(2)
        step = np.linalg.solve(H, g)
        w = w - step
        if np.abs(step).max() < 1e-8:
            break
    return w[0], w[1]


def _logit(a, b, x):
    return 1 / (1 + np.exp(-(a + b * np.asarray(x, dtype=float))))


def _auc(y, p) -> float:
    y, p = np.asarray(y), np.asarray(p)
    pos, neg = p[y == 1], p[y == 0]
    if not len(pos) or not len(neg):
        return float("nan")
    r = pd.Series(np.concatenate([pos, neg])).rank().values
    return float((r[:len(pos)].sum() - len(pos) * (len(pos) + 1) / 2) / (len(pos) * len(neg)))


def recession_model(f: pd.DataFrame, out: pd.Series) -> dict:
    """P(B) dal minimo a 12 mesi della curva 10A-3M, noto con 2 mesi di ritardo. Storico fuori campione dal 1975:
    a ogni mese stimato coi soli esiti gia' conosciuti allora (18 mesi prima)."""
    x = f["curve_min12"].shift(2)
    D = pd.DataFrame({"x": x, "y": (out == "B").astype(float).where(out.notna())}).dropna()
    D = D.loc[START:]
    track = {}
    for t in x.loc["1975":].dropna().index:
        tr = D.loc[: t - pd.DateOffset(months=19)]
        if len(tr) < 60 or tr["y"].nunique() < 2:
            continue
        a, b = _logit_fit(tr["x"].values, tr["y"].values)
        track[t] = float(_logit(a, b, x.loc[t]))
    track = pd.Series(track)
    ev = pd.DataFrame({"p": track, "y": D["y"]}).dropna()
    a, b = _logit_fit(D["x"].values, D["y"].values)
    base = ev["y"].mean()
    cal = ev.groupby(pd.qcut(ev["p"], 5, duplicates="drop"), observed=True).agg(p=("p", "mean"), hit=("y", "mean"))
    cur_x = f["curve_min12"].dropna()
    return {"a": a, "b": b, "track": track, "auc": _auc(ev["y"], ev["p"]),
            "brier": float(((ev["p"] - ev["y"]) ** 2).mean()), "brier_base": float(((base - ev["y"]) ** 2).mean()),
            "calibration": [{"p": round(float(r.p), 2), "hit": round(float(r.hit), 2)} for r in cal.itertuples()],
            "x_now": float(cur_x.iloc[-1]), "x_date": cur_x.index[-1], "p_now": float(_logit(a, b, cur_x.iloc[-1])),
            "curve": [{"x": v, "p": round(float(_logit(a, b, v)), 3)} for v in np.arange(-2, 3.01, 0.25)]}


QUAD = {(1, -1): 1, (1, 1): 2, (-1, 1): 3, (-1, -1): 4}


def _heading_series(f: pd.DataFrame) -> tuple:
    """Direzione sull'orologio: il punto (crescita, inflazione) proiettato 3 mesi avanti prolungando il movimento
    degli ultimi 3 mesi, e il quadrante in cui cade."""
    g, i = f["ip_dir"], f["infl_dir"]
    gp, ip_ = g + (g - g.shift(3)), i + (i - i.shift(3))
    hd = pd.Series([QUAD[(1 if a >= 0 else -1, 1 if b >= 0 else -1)] if pd.notna(a) and pd.notna(b) else np.nan
                    for a, b in zip(gp, ip_)], index=f.index)
    return gp, ip_, hd

def oil_shocks(f: pd.DataFrame, R: pd.DataFrame) -> list:
    """Episodi di petrolio +40% su un anno (un episodio = almeno 12 mesi dal precedente) e cosa e' successo dopo."""
    idx = f.index[(f["oil_yoy"] > 40) & (f.index >= "1970")]
    last = f["rec"].last_valid_index()
    ep = []
    for d in idx:
        if not ep or (d - ep[-1]).days > 365:
            ep.append(d)
    rows = []
    for d in ep:
        nxt = R["eq"].loc[d + pd.offsets.MonthEnd(1): d + pd.offsets.MonthEnd(12)].dropna()
        done = d + pd.offsets.MonthEnd(18) <= last
        rows.append({"date": d.strftime("%Y-%m"), "oil_yoy": round(float(f.at[d, "oil_yoy"])),
                     "core": round(float(f.at[d, "core"]), 1), "infl": round(float(f.at[d, "infl"]), 1),
                     "stocks_12m": round(float(((1 + nxt).prod() - 1) * 100), 1) if len(nxt) >= 12 else None,
                     "recession_18m": bool(f["rec"].loc[d: d + pd.offsets.MonthEnd(18)].max() == 1) if done else None})
    return rows

OIL_SHOCK = 40       # petrolio +40% su un anno
CORE_HIGH = 4.0      # inflazione core "gia' alta" quando arriva lo shock


def oil_alert(f: pd.DataFrame, st: pd.Series, shocks: list) -> dict:
    """Avviso di shock del petrolio (il prezzo si conosce subito, il regime ~2 mesi dopo). Dallo storico, esclusi gli
    episodi dell'ultimo anno (quello in corso): (1) quando l'inflazione era in calo, quante volte e' passata a in salita
    entro 6 mesi; (2) recessione entro 18 mesi secondo l'inflazione core all'inizio dello shock (sopra/sotto CORE_HIGH)."""
    oy = f["oil_yoy"].dropna()
    d0 = oy.index[-1]
    cut = d0 - pd.DateOffset(months=12)
    past = [e for e in shocks if pd.Timestamp(e["date"]) + pd.offsets.MonthEnd(0) < cut]
    turn = []
    for e in past:
        d = pd.Timestamp(e["date"]) + pd.offsets.MonthEnd(0)
        s0 = st.get(d)
        if isinstance(s0, str) and s0.endswith("_down"):
            nxt = st.loc[d: d + pd.offsets.MonthEnd(6)].dropna()
            ups = nxt[nxt.str.endswith("_up")]
            lead = None if ups.empty else (ups.index[0].year - d.year) * 12 + ups.index[0].month - d.month
            turn.append({"date": e["date"], "lead": lead})
    done = [e for e in past if e["recession_18m"] is not None]
    grp = lambda hi: [e for e in done if (e["core"] > CORE_HIGH) == hi]
    core = f["core"].dropna()
    return {"active": bool(oy.iloc[-1] > OIL_SHOCK), "oil_yoy": round(float(oy.iloc[-1])), "date": d0.strftime("%Y-%m"),
            "threshold": OIL_SHOCK, "core": round(float(core.iloc[-1]), 1), "core_date": core.index[-1].strftime("%Y-%m"),
            "core_high": CORE_HIGH,
            "turn": {"n": len(turn), "turned": sum(t["lead"] is not None for t in turn),
                     "max_lead": max([t["lead"] for t in turn if t["lead"] is not None], default=None), "cases": turn},
            "recession": {g: {"n": len(grp(hi)), "rec": sum(e["recession_18m"] for e in grp(hi)),
                              "cases": [e["date"][:4] for e in grp(hi) if e["recession_18m"]]}
                          for g, hi in (("high", True), ("low", False))}}


def curve_record(f: pd.DataFrame) -> dict:
    """Recessioni precedute da una curva 10A-3M invertita nei 24 mesi prima, e inversioni senza recessione dopo."""
    rec = f["rec"].dropna()
    starts = rec.index[(rec == 1) & (rec.shift(1) == 0) & (rec.index >= "1968")]
    inv = f["curve"] < 0
    pre = [bool(inv.loc[s - pd.DateOffset(months=24): s].any()) for s in starts]
    i_starts = inv.index[inv & ~inv.shift(1, fill_value=False) & (inv.index >= "1966")]
    eps = []
    for d in i_starts:
        if not eps or (d - eps[-1]).days > 365:
            eps.append(d)
    last = rec.index.max()
    fa = [d for d in eps if d + pd.DateOffset(months=24) <= last and rec.loc[d: d + pd.DateOffset(months=24)].max() == 0]
    return {"recessions": len(starts), "preceded": int(sum(pre)), "inversions": len(eps),
            "false_alarms": [d.strftime("%Y-%m") for d in fa]}

def _series(s: pd.Series, n: int = 36, nd: int = 2) -> list:
    s = s.dropna().iloc[-n:]
    return [[d.strftime("%Y-%m"), round(float(v), nd)] for d, v in s.items()]

def _round_series(s: pd.Series, nd: int = 2):
    return [None if pd.isna(v) else round(float(v), nd) for v in s]


# ── regime: Fed x inflazione ──
FED_TH = 0.25
STATES = [("hike_up", "Fed hiking · inflation rising"), ("hike_down", "Fed hiking · inflation cooling"),
          ("hold_up", "Fed on hold · inflation rising"), ("hold_down", "Fed on hold · inflation cooling"),
          ("cut_up", "Fed cutting · inflation rising"), ("cut_down", "Fed cutting · inflation cooling")]
SNAME = dict(STATES)
MAIN = ["eq_x", "bond_x", "gold", "oil"]                 # le 4 attivita' della vista NOW
ETF = {"eq_x": "SPY", "bond_x": "IEF", "gold": "GLD", "oil": "USO"}
SECTOR_ETF = {"ind_Enrgy": "XLE", "ind_Utils": "XLU", "ind_Hlth": "XLV", "ind_NoDur": "XLP", "ind_Durbl": "XLY",
              "ind_Shops": "XLY", "ind_BusEq": "XLK", "ind_Money": "XLF", "ind_Manuf": "XLI", "ind_Chems": "XLB",
              "ind_Telcm": "XLC"}         # durevoli e retail: entrambi nel consumo discrezionale (XLY), approssimazione
FACTOR_ETF = {"value": "VLUE", "quality": "QUAL", "mom": "MTUM", "lowvol": "USMV"}


def fed_state(chg6: pd.Series) -> pd.Series:
    st = pd.Series(np.where(chg6 > FED_TH, "hike", np.where(chg6 < -FED_TH, "cut", "hold")), index=chg6.index, dtype=object)
    st[chg6.isna()] = np.nan
    return st


def state_series(f: pd.DataFrame) -> pd.Series:
    """Stato del regime mese per mese; vuoto dove l'inflazione non e' ancora nota."""
    fed = fed_state(f["ff_chg6"])
    inf = pd.Series(np.where(f["i_up"] == 1, "up", np.where(f["i_up"] == -1, "down", None)), index=f.index, dtype=object)
    st = pd.Series([f"{a}_{b}" if isinstance(a, str) and isinstance(b, str) else np.nan for a, b in zip(fed, inf)],
                   index=f.index, dtype=object)
    known = f[["infl"]].dropna()
    if len(known):
        st[st.index > known.index[-1]] = np.nan
    return st


def fed_nowcast(ff: pd.Series, daily: pd.Series | None, fed_asof) -> dict | None:
    """Il mese DOPO l'ultima media mensile nota, stimato dal tasso giornaliero: giorni gia' noti + l'ultimo tasso
    tenuto fino a fine mese (la Fed cambia il tasso solo alle riunioni). Da qui lo stato della Fed di quel mese
    (stessa regola: contro la media di 6 mesi prima, oltre +-FED_TH) e le mosse viste nel giornaliero."""
    if daily is None or not len(daily):
        return None
    m = fed_asof.to_period("M") + 1
    d = daily[daily.index.to_period("M") == m]
    ref = ff[ff.index.to_period("M") == m - 6].dropna()
    if not len(d) or not len(ref):
        return None
    last = float(d.iloc[-1])
    rem = m.days_in_month - int(d.index.max().day)       # DFF ha un valore per ogni giorno di calendario
    est = (float(d.sum()) + last * rem) / (len(d) + rem)
    # a 2 decimali come la media mensile FEDFUNDS: sul filo dello 0.25 la stima decide come decidera' il dato vero
    chg6 = round(round(est, 2) - float(ref.iloc[0]), 6)
    state = "hike" if chg6 > FED_TH else ("cut" if chg6 < -FED_TH else "hold")
    # mosse: salti di almeno 0.1 punti nel giornaliero dall'inizio del mese stimato
    dd = daily[daily.index >= (m - 1).to_timestamp()]
    jumps = dd.diff()
    moves = [{"date": i.strftime("%Y-%m-%d"), "from": round(float(dd.shift(1).loc[i]), 2), "to": round(float(dd.loc[i]), 2)}
             for i, v in jumps.items() if pd.notna(v) and abs(v) >= 0.1 and i.to_period("M") >= m]
    return {"month": str(m), "est": round(est, 3), "ref": round(float(ref.iloc[0]), 3), "chg6": round(chg6, 3),
            "state": state, "last": round(last, 2), "last_date": d.index.max().strftime("%Y-%m-%d"),
            "days_known": int(len(d)), "days": int(m.days_in_month), "complete": rem == 0, "moves": moves}


HALVES = {"all": (START, None), "a": (START, "1995-12-31"), "b": ("1996-01-01", None)}


def _excess(st: pd.Series, R: pd.DataFrame) -> pd.DataFrame:
    """Rendimenti mensili con lo stato noto (2 mesi di ritardo). Azioni, Treasury, oro e petrolio SOPRA la liquidita'
    (dal 09/12 anche oro e petrolio: un rendimento grezzo premia chi sale nel tempo e non si confronta tra epoche)."""
    X = R.join(st.shift(2).rename("st")).loc[START:]
    X["eq_x"] = X["eq"] - X["rf"]
    X["bond_x"] = X["bond10"] - X["rf"]
    X["gold"] = X["gold"] - X["rf"]
    X["oil"] = X["oil"] - X["rf"]
    return X


def asset_base(st: pd.Series, R: pd.DataFrame) -> dict:
    """Media di ogni attivita' su tutti i mesi con uno stato noto, totale e nelle due meta': il "solito" contro cui
    si misura se un regime fa meglio o peggio."""
    X = _excess(st, R)
    X = X[X["st"].notna()]
    out = {}
    for key, _, _ in ASSETS:
        out[key] = {}
        for h, (a, b) in HALVES.items():
            v = X.loc[a:b, key].dropna()
            out[key][h] = round(float(v.mean() * 1200), 1) if len(v) >= 24 else None
    return out


def state_returns(st: pd.Series, R: pd.DataFrame) -> dict:
    """Rendimento annualizzato per stato (mese dopo quello in cui lo stato e' noto: 2 mesi di ritardo), totale e
    nelle due meta'; t-stat; robusto = stesso segno nelle due meta' e |t| >= 1.5 sul totale; one_half = una sola
    meta' ha abbastanza mesi (24)."""
    X = _excess(st, R)
    res = {}
    for key, _, _ in ASSETS:
        res[key] = {}
        for code, _ in STATES:
            cell = {}
            for h, (s, e) in HALVES.items():
                v = X.loc[s:e]
                v = v.loc[v["st"] == code, key].dropna()
                if len(v) < 24:
                    cell[h] = None
                    continue
                mu, sd = v.mean() * 12 * 100, v.std() * np.sqrt(12) * 100
                cell[h] = {"ann": round(float(mu), 1), "t": round(float(mu / (sd / np.sqrt(len(v) / 12))), 1), "n": len(v)}
            a, b, al = cell.get("a"), cell.get("b"), cell.get("all")
            cell["robust"] = bool(a and b and al and np.sign(a["ann"]) == np.sign(b["ann"]) and abs(al["t"]) >= 1.5)
            cell["one_half"] = bool(al and not (a and b))
            res[key][code] = cell
    return res


def state_stats(st: pd.Series, R: pd.DataFrame | None = None, rec: pd.Series | None = None) -> dict:
    """Quanto spesso c'e' ogni stato e quanto dura; con R e rec anche il rendimento delle azioni sopra la liquidita'
    una volta noto lo stato (mercato USA con dividendi, l'anno) e quante recessioni sono iniziate mentre c'era quello stato."""
    s = st.loc[START:].dropna()
    seg = (s != s.shift()).cumsum()
    runs = pd.DataFrame({"st": s, "seg": seg}).groupby("seg").agg(st=("st", "first"), n=("st", "size"))
    out = {"share": {k: round(float(v), 3) for k, v in s.value_counts(normalize=True).items()},
           "avg_months": {k: round(float(v), 1) for k, v in runs.groupby("st")["n"].mean().items()},
           "segments": int(len(runs))}
    if R is not None:
        # dal 12/12 stessa misura di WHAT HAS WORKED: azioni SOPRA la liquidita' nei mesi DOPO che lo stato si
        # conosce (2 mesi di ritardo del dato). Prima era il totale nei mesi dello stato: +8.4% contro +1.4% per
        # "Fed ferma + inflazione su", perche' gran parte del guadagno arriva prima che i dati mostrino lo stato.
        sl = st.shift(2).loc[START:].dropna()
        x = (R["eq"] - R["rf"]).reindex(sl.index)
        out["stocks"] = {k: round(float(v.mean() * 1200), 1) for k, v in x.groupby(sl) if v.notna().sum() >= 12}
        out["stocks_all"] = round(float(x.mean() * 1200), 1)
    if rec is not None:
        r = rec.loc[START:]
        starts = r.index[(r == 1) & (r.shift() != 1)]
        at = st.reindex(starts).dropna()
        out["recessions"] = {c: int((at == c).sum()) for c, _ in STATES}
        out["recessions_all"] = int(len(at))
    return out


def this_time(since: pd.Timestamp) -> dict | None:
    """Come sono andate le 4 attivita' (ETF del sito) da quando lo stato attuale si conosce (inizio + 2 mesi)."""
    path = data("etf_prices.csv")
    if not os.path.exists(path):
        return None
    px = pd.read_csv(path, index_col=0, parse_dates=True).sort_index().ffill()
    if not set(ETF.values()) | {"SHY"} <= set(px.columns):
        return None
    # stessa regola dello storico (stato del mese t -> rendimenti dal mese t+2): si parte dopo la fine del mese t+1.
    # Fino al 13/12 era MonthEnd(2), cioe' un mese dopo lo storico (regime di maggio contato da agosto invece che da luglio)
    start = (since + pd.offsets.MonthEnd(1))
    if (px.index > start).sum() <= 5:      # regime appena noto: ancora niente da misurare (mai ripiegare su tutto lo storico)
        return None
    px = px.loc[px.index > start]
    a, b = px.iloc[0], px.iloc[-1]
    r = (b / a - 1) * 100
    cash = float(r["SHY"])
    more = {}
    # settori: ETF SPDR del sito, contro SPY (come i settori French, contro il mercato)
    for k, t in SECTOR_ETF.items():
        if t in r and "SPY" in r and pd.notna(r[t]):
            more[k] = {"etf": t, "ret": round(float(r[t] - r["SPY"]), 1)}
    # fattori: ETF iShares MSCI USA (solo comprati), contro SPY: la versione investibile del long-short French
    more.update(_factor_this_time(px.index[0], px.index[-1]))
    return {"start": px.index[0].strftime("%Y-%m-%d"), "end": px.index[-1].strftime("%Y-%m-%d"),
            "months": round((px.index[-1] - px.index[0]).days / 30.44, 1), "cash": round(cash, 1),
            "items": [{"key": k, "etf": t, "ret": round(float(r[t] - cash), 1)}
                      for k, t in ETF.items()], "more": more}


def _factor_this_time(a, b) -> dict:
    """Rendimento degli ETF fattoriali contro SPY tra a e b (Yahoo; se non risponde, niente: la colonna resta vuota)."""
    try:
        import yfinance as yf
        tick = list(FACTOR_ETF.values()) + ["SPY"]
        px = yf.download(tick, start=(a - pd.Timedelta(days=7)).strftime("%Y-%m-%d"),
                         end=(b + pd.Timedelta(days=1)).strftime("%Y-%m-%d"), auto_adjust=True, progress=False)["Close"]
        px = px.loc[(px.index >= a) & (px.index <= b)].ffill()
        if len(px) < 5:
            return {}
        r = (px.iloc[-1] / px.iloc[0] - 1) * 100
        return {k: {"etf": t, "ret": round(float(r[t] - r["SPY"]), 1)} for k, t in FACTOR_ETF.items() if pd.notna(r.get(t))}
    except Exception as e:                      # rete o Yahoo giu': non blocca la pagina
        print(f"  [WARN] ETF fattoriali non scaricati: {e}")
        return {}


def _story(f: pd.DataFrame, asof, fed_asof, code: str) -> list:
    """Il perche' del regime in 3 frasi, solo dai dati (niente LLM per ora)."""
    ff, chg6 = float(f.at[fed_asof, "ff"]), float(f.at[fed_asof, "ff_chg6"])
    fed, inf = code.split("_")
    w = f["ff"].loc[fed_asof - pd.DateOffset(months=24): fed_asof].dropna()
    hi, lo = w.idxmax(), w.idxmin()
    past = ""
    if w[hi] - ff >= 0.5:
        past = f", down from {w[hi]:.2f}% in {hi:%b %Y}"
    elif ff - w[lo] >= 0.5:
        past = f", up from {w[lo]:.2f}% in {lo:%b %Y}"
    if fed == "hold":
        s1 = f"The Fed funds rate is {ff:.2f}%{past}; {chg6:+.2f} points in the last six months: the Fed is on hold."
    elif fed == "hike":
        s1 = f"The Fed is raising rates: {ff:.2f}%, up {chg6:.2f} points in six months."
    else:
        s1 = f"The Fed is cutting: {ff:.2f}%, down {abs(chg6):.2f} points in six months."
    infl, core, core3 = (float(f.at[asof, c]) for c in ("infl", "core", "core3"))
    oil_y = f["oil_yoy"].dropna().iloc[-1]
    s2 = f"Inflation is {'rising' if inf == 'up' else 'cooling'}: {infl:.1f}% on a year, {core:.1f}% without food and energy"
    if infl - core >= 0.5 and oil_y >= 20:
        s2 += f". The gap is energy, with oil up {oil_y:.0f}% on a year: a cost shock more than a broad rise."
    elif core3 >= 3.5:
        s2 += f"; core prices ran at {core3:.1f}% annualized in the last three months, a broad rise."
    else:
        s2 += "."
    g, u = f["gold_yoy"].dropna(), f["usd_yoy"].dropna()
    s3 = (f"Over the last year gold is {g.iloc[-1]:+.0f}% and the dollar {u.iloc[-1]:+.1f}%; the 10-year Treasury yields "
          f"{f['y10'].dropna().iloc[-1]:.2f}%.") if len(g) and len(u) else ""
    return [x for x in (s1, s2, s3) if x]


def _cells(sr: dict, code: str, keys=MAIN) -> list:
    lab = {k: l for k, l, _ in ASSETS}
    return [{"key": k, "label": lab[k], **{h: sr[k][code].get(h) for h in ("all", "a", "b")},
             "robust": sr[k][code]["robust"], "one_half": sr[k][code]["one_half"]} for k in keys]


AHEAD = 6           # mesi futuri per cui la soglia e' gia' nota (dipende dal valore di 6 mesi prima)


def _ym_plus(d, k: int) -> str:
    return (d.to_period("M") + k).strftime("%Y-%m")


def _line_path(s: pd.Series, asof, offset: float, past: int = 24) -> tuple:
    """Soglia in livello mese per mese: valore di 6 mesi prima + offset. Passato (per vedere il percorso) e i
    prossimi AHEAD mesi, gia' noti perche' il riferimento e' nel passato."""
    i = s.index.get_loc(asof)
    hist = [[s.index[j].strftime("%Y-%m"), round(float(s.iloc[j - 6] + offset), 2)]
            for j in range(max(6, i - past + 1), i + 1) if pd.notna(s.iloc[j - 6])]
    fut = [[_ym_plus(asof, k), round(float(s.iloc[i + k - 6] + offset), 2)] for k in range(1, AHEAD + 1)]
    return hist, fut


def exit_stats(st: pd.Series, code: str) -> dict:
    """Come e' finito lo stato `code` dal 1966: verso quale stato (conteggi) e, da un mese qualsiasi in `code`,
    dove si era 3 e 6 mesi dopo."""
    s = st.loc[START:].dropna()
    runs, prev = [], None
    for d, v in s.items():
        if v != prev:
            runs.append(v)
            prev = v
    exits = {}
    for a, b in zip(runs, runs[1:]):
        if a == code:
            exits[b] = exits.get(b, 0) + 1
    vals = s.values
    later = {}
    for k in (3, 6):
        idx = [i for i in range(len(vals) - k) if vals[i] == code]
        cnt = pd.Series([vals[i + k] for i in idx]).value_counts(normalize=True)
        later[k] = {c: round(float(v), 2) for c, v in cnt.items()}
    return {"exits": exits, "total": int(sum(exits.values())), "after3": later[3], "after6": later[6]}


def recession_by_state(f: pd.DataFrame, st: pd.Series) -> dict:
    """Per stato: quota di mesi gia' in recessione e con una recessione entro 12 mesi (solo mesi con 12 mesi noti)."""
    rec = f["rec"].reindex(st.index)
    last = rec.last_valid_index()
    s = st.loc[START: last - pd.DateOffset(months=12)].dropna()
    fwd = pd.Series([rec.loc[d: d + pd.DateOffset(months=12)].max() == 1 for d in s.index], index=s.index)
    out = {}
    for c, _ in STATES:
        k = s == c
        if k.sum():
            out[c] = {"months": int(k.sum()), "in_rec": round(float((rec.reindex(s.index)[k] == 1).mean()), 2),
                      "rec12": round(float(fwd[k].mean()), 2)}
    out["all"] = {"months": int(len(s)), "in_rec": round(float((rec.reindex(s.index) == 1).mean()), 2),
                  "rec12": round(float(fwd.mean()), 2)}
    return out


def triggers(f: pd.DataFrame, asof, fed_asof, code: str, sr: dict, ex: dict, rbs: dict, nc: dict | None = None) -> list:
    """Le strade d'uscita dal regime: cambia l'inflazione oppure cambia la Fed. Ogni soglia e' espressa in livello
    (inflazione media a 3 mesi, tasso Fed) e per i prossimi 6 mesi e' gia' nota."""
    fed, inf = code.split("_")
    out = []
    # inflazione: la media a 3 mesi dell'inflazione annua contro quella di 6 mesi prima, ±I_TH
    s = f["infl_s"]
    i = s.index.get_loc(asof)
    off = -I_TH if inf == "up" else I_TH
    hist, fut = _line_path(s, asof, off)
    now_v = float(s.iloc[i])
    out.append({"id": "infl", "kind": "infl", "label": "Inflation starts cooling" if inf == "up" else "Inflation starts rising",
                "next": f"{fed}_{'down' if inf == 'up' else 'up'}", "date": asof.strftime("%Y-%m"),
                "value": round(now_v, 2), "latest": round(float(f.at[asof, "infl"]), 1), "offset": off,
                "series": _series(s, 30), "line_hist": hist, "line": fut})
    # Fed: tasso contro quello di 6 mesi prima, oltre ±FED_TH (in pratica scatti da 0.25)
    ff = f["ff"]
    j = ff.index.get_loc(fed_asof)
    ffn = float(ff.iloc[j])
    for alt in ("hike", "cut", "hold"):
        if alt == fed or (alt == "hold" and fed == "hold"):
            continue
        if alt == "hold":           # da rialzo/taglio a pausa: la variazione rientra entro ±0.25
            off = FED_TH if fed == "hike" else -FED_TH
        else:
            off = FED_TH if alt == "hike" else -FED_TH
        hist, fut = _line_path(ff, fed_asof, off)
        sched = []
        for ym_, l in fut:
            if alt == "hike":
                n = int(np.floor(round((l - ffn) / 0.25, 6))) + 1 if l >= ffn else 0
            elif alt == "cut":
                n = int(np.floor(round((ffn - l) / 0.25, 6))) + 1 if l <= ffn else 0
            else:                   # pausa: basta che il tasso resti dove e' (0 mosse) se rientra nella banda
                n = 0 if (ffn <= l if fed == "hike" else ffn >= l) else None
            sched.append([ym_, n])
        ok = [x for x in sched if x[1] is not None]
        best = min(ok, key=lambda x: (x[1], x[0])) if ok else None
        lab = {"hike": "Fed starts hiking", "cut": "Fed starts cutting", "hold": "Fed pauses"}[alt]
        t = {"id": alt, "kind": "fed", "label": lab, "next": f"{alt}_{inf}", "date": fed_asof.strftime("%Y-%m"),
             "value": round(ffn, 2), "offset": off, "series": _series(ff, 30), "line_hist": hist, "line": fut,
             "moves": sched, "fewest": best}
        # gia' passata sul giornaliero: la media stimata del mese dopo supera la linea di quel mese
        if nc and nc["state"] == alt and fut and fut[0][0] == nc["month"]:
            t["nowcast"] = {**nc, "line": fut[0][1]}
        out.append(t)
    for t in out:
        t["next_name"] = SNAME[t["next"]]
        t["assets"] = _cells(sr, t["next"])
        grp = {k: g for k, _, g in ASSETS}
        t["detail"] = [{**c, "group": grp[c["key"]]} for c in _cells(sr, t["next"], [k for k, _, _ in ASSETS])]
        t["times"] = ex["exits"].get(t["next"], 0)
        t["of"] = ex["total"]
        t["after3"], t["after6"] = ex["after3"].get(t["next"], 0.0), ex["after6"].get(t["next"], 0.0)
        t["recession"] = rbs.get(t["next"])
    return out


def _era_numbers(sl, mm_s, real_ann):
    oil = mm_s["WTISPLC"].dropna()
    gold = mm_s["GOLD"].dropna()
    return {"infl_first": round(float(sl["infl"].dropna().iloc[0]), 1), "infl_max": round(float(sl["infl"].max()), 1),
            "infl_avg": round(float(sl["infl"].mean()), 1), "ff_max": round(float(sl["ff"].max()), 1),
            "ff_min": round(float(sl["ff"].min()), 2), "ff_end": round(float(sl["ff"].dropna().iloc[-1]), 2), "y10_start": round(float(sl["y10"].dropna().iloc[0]), 1),
            "y10_end": round(float(sl["y10"].dropna().iloc[-1]), 1), "oil_min": int(round(float(oil.min()))) if len(oil) else "",
            "oil_max": int(round(float(oil.max()))) if len(oil) else "",
            "gold_x": round(float(gold.iloc[-1] / gold.iloc[0]), 1) if len(gold) > 1 else ""}


def build(m: pd.DataFrame, R: pd.DataFrame) -> tuple:
    f = features(m)
    st = state_series(f)
    sr = state_returns(st, R)
    sst = state_stats(st, R, f["rec"])
    base = asset_base(st, R)
    shocks = oil_shocks(f, R)
    asof = f[["infl"]].dropna().index[-1]                    # ultimo mese con l'inflazione nota
    fed_asof = f[["ff_chg6"]].dropna().index[-1]             # la Fed si conosce prima
    cur = st.loc[:asof].dropna()
    code = cur.iloc[-1]
    since = cur.index[-1]
    for d, v in cur[::-1].items():
        if v != code:
            break
        since = d
    lastv = lambda c, nd=2: (round(float(f[c].dropna().iloc[-1]), nd), f[c].dropna().index[-1].strftime("%Y-%m")) \
        if f[c].notna().any() else (None, None)
    ctx = []
    for key, label, col, unit, nd in (("ff", "Fed funds", "ff", "%", 2), ("infl", "Inflation, 1 year", "infl", "%", 1),
                                      ("core", "Core inflation", "core", "%", 1), ("y10", "10Y Treasury", "y10", "%", 2),
                                      ("tips10", "Real 10Y (TIPS)", "tips10", "%", 2), ("oil", "Oil (WTI)", "oil", "$", 0),
                                      ("spx_yoy", "S&P 500, 1 year", "spx_yoy", "%", 0), ("oil_yoy", "Oil, 1 year", "oil_yoy", "%", 0), ("gold_yoy", "Gold, 1 year", "gold_yoy", "%", 0),
                                      ("usd_yoy", "Dollar, 1 year", "usd_yoy", "%", 1), ("unr", "Unemployment", "unr", "%", 1)):
        v, d = lastv(col, nd)
        s = f[col].dropna()
        chg = round(float(s.iloc[-1] - s.iloc[-7]), nd) if len(s) > 7 else None
        ctx.append({"key": key, "label": label, "value": v, "date": d, "unit": unit, "chg6": chg})
    fed, inf = code.split("_")
    ex = exit_stats(st.loc[:asof], code)
    rbs = recession_by_state(f, st)
    nc = fed_nowcast(f["ff"], load_daily_ff(), fed_asof)
    now = {
        "generated": pd.Timestamp.now(tz="UTC").strftime("%Y-%m-%dT%H:%M:%SZ"),
        "asof": asof.strftime("%Y-%m"), "fed_asof": fed_asof.strftime("%Y-%m"),
        "regime": {"code": code, "name": SNAME[code], "fed": fed, "infl": inf, "since": since.strftime("%Y-%m"),
                   "months": int(len(cur.loc[since:])), "avg_months": sst["avg_months"].get(code),
                   "story": _story(f, asof, fed_asof, code)},
        "gauges": {"fed": {"ff": round(float(f.at[fed_asof, "ff"]), 2), "chg6": round(float(f.at[fed_asof, "ff_chg6"]), 2),
                           "threshold": FED_TH, "date": fed_asof.strftime("%Y-%m"), "series": _series(f["ff"], 36),
                           "series6": _series(f["ff"].shift(6).loc[:fed_asof], 36)},
                   # stesso arrotondamento del racconto (1 decimale), cosi' pagina e testo dicono lo stesso numero
                   "inflation": {"infl": round(float(f.at[asof, "infl"]), 1), "core": round(float(f.at[asof, "core"]), 1),
                                 "dir": round(float(f.at[asof, "infl_dir"]), 2), "threshold": I_TH, "date": asof.strftime("%Y-%m"),
                                 "series": _series(f["infl"], 36), "core_series": _series(f["core"], 36),
                                 "avg3": _series(f["infl_s"].loc[:asof], 36), "avg3_6": _series(f["infl_s"].shift(6).loc[:asof], 36)}},
        "context": ctx,
        "recent": [[d.strftime("%Y-%m"), v] for d, v in st.loc[:asof].dropna().iloc[-36:].items()],
        "works": _cells(sr, code), "this_time": this_time(since), "base": base,
        # dettaglio dentro le azioni: fattori (long-short) e settori contro il mercato, nello stato attuale
        "works_more": [{"group": g, "items": _cells(sr, code, [k for k, _, gg in ASSETS if gg == g])}
                       for g in ("Factors", "Sectors vs market")],
        "exits": {k: ex[k] for k in ("exits", "total", "after3", "after6")},
        "fed_nowcast": nc,
        "triggers": triggers(f, asof, fed_asof, code, sr, ex, rbs, nc),
        "recession": {"by_state": rbs},
        "oil_alert": oil_alert(f, st, shocks),
        "states": [{"code": c, "name": n} for c, n in STATES],
    }
    # ── storia ──
    H = f.loc[START:]
    mm = m.reindex(H.index)
    cpi = mm["CPIAUCSL"].interpolate(limit_area="inside")
    sp = mm["SPX"] if "SPX" in mm else pd.Series(np.nan, index=H.index)
    real_sp = sp / cpi * cpi.dropna().iloc[-1]
    hist = {
        "generated": now["generated"],
        "months": {"date": [d.strftime("%Y-%m") for d in H.index],
                   "state": [v if isinstance(v, str) else None for v in st.reindex(H.index)],
                   "rec": [None if pd.isna(v) else int(v) for v in H["rec"]],
                   "infl": _round_series(H["infl"], 1), "core": _round_series(H["core"], 1),
                   "ff": _round_series(H["ff"], 2), "y10": _round_series(H["y10"], 2),
                   "oil": _round_series(mm["WTISPLC"], 1), "gold": _round_series(mm["GOLD"], 0),
                   "usd": _round_series(mm["USD"], 1), "spx_real": _round_series(real_sp, 0),
                   "cape": _round_series(mm["CAPE"], 1) if "CAPE" in mm else [], "unr": _round_series(H["unr"], 1),
                   "eq": _round_series(R["eq"].reindex(H.index) * 100, 2)},   # azioni USA nel mese, %
        "states": now["states"], "eras": [],
        "heatmap": {"assets": [{"key": k, "label": l, "group": g} for k, l, g in ASSETS], "cells": sr, "base": base,
                    "split": "1966-1995 / 1996-" + str(R["eq"].dropna().index.max().year)},
        "stats": {**sst, "rec": rbs}, "oil_shocks": shocks,
    }
    def period(s, e):
        """Numeri di un periodo: inflazione, tassi, petrolio, recessioni, rendimenti reali, quote dei regimi."""
        r = R.loc[s:e]
        cpi_s = cpi.loc[s:e].dropna()
        infl_cum = float(cpi_s.iloc[-1] / cpi_s.iloc[0]) if len(cpi_s) > 1 else 1.0

        def real_ann(c):
            v = r[c].dropna()
            if len(v) < 12:
                return None
            return round((((1 + v).prod() / infl_cum) ** (12 / len(v)) - 1) * 100, 1)
        sl = f.loc[s:e]
        nums = _era_numbers(sl, mm.loc[s:e], real_ann)
        oil = mm["WTISPLC"].loc[s:e].dropna()
        return nums, {"end_shown": e, "years": round(len(r["eq"].dropna()) / 12, 1),
                      "infl_avg": nums["infl_avg"], "infl_max": nums["infl_max"],
                      "ff_avg": round(float(sl["ff"].mean()), 1), "y10_start": nums["y10_start"], "y10_end": nums["y10_end"],
                      "oil_x": round(float(oil.iloc[-1] / oil.iloc[0]), 1),
                      "recession_months": int(sl["rec"].sum()),
                      "real": {"Stocks": real_ann("eq"), "Bonds": real_ann("bond10"), "Gold": real_ann("gold"),
                               "Oil": real_ann("oil"), "Cash": real_ann("rf")},
                      "state_share": {k: round(float(v), 2) for k, v in st.loc[s:e].dropna().value_counts(normalize=True).items()}}

    last = m.index.max().strftime("%Y-%m")
    for era in ERAS:
        nums, p = period(era["start"], era["end"] or last)
        hist["eras"].append({**era, "story": era["story"].format(**nums), **p})
    _, p = period(START, last)                                  # tutto il periodo, per la vista ALL
    hist["all_period"] = {"id": None, "name": "All", "start": START, "end": None, **p}
    return now, hist


def export(now: dict, hist: dict):
    for path, obj in ((OUT_NOW, now), (OUT_HIST, hist)):
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(obj, fh, separators=(",", ":"), allow_nan=False, default=str)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-download", action="store_true")
    ap.add_argument("--bootstrap", nargs=2, metavar=("WB_XLSX", "SHILLER_XLS"))
    a = ap.parse_args()
    if a.bootstrap:
        bootstrap(*a.bootstrap)
        return
    if a.no_download:
        m = pd.read_csv(MONTHLY, index_col=0, parse_dates=True)
        R = pd.read_csv(RETURNS, index_col=0, parse_dates=True)
    else:
        m, R = refresh()
    now, hist = build(m, R)
    export(now, hist)
    g = now["regime"]
    print(f"  macro: {g['name']} dal {g['since']} (inflazione al {now['asof']}, Fed al {now['fed_asof']}); "
          f"recessione entro 12 mesi nel {now['recession']['by_state'][g['code']]['rec12']:.0%} dei mesi di questo regime")


if __name__ == "__main__":
    main()
