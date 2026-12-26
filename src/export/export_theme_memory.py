"""
export_theme_memory.py — Dati del tema CICLO DELLA MEMORIA della pagina MACRO THEMES (web/theme_memory.html, 24/12/2026, prova in locale).

Per memorie, storage, chip per l'AI, analogici, macchinari e processori: ricavi, margine lordo e operativo, giorni di
scorte, investimenti sui ricavi e prezzo, trimestre per trimestre dal 2009, per titolo e per gruppo.

FONTE: archivio dei bilanci EDGAR (data/fundamentals_pit, ultima versione depositata di ogni periodo) e prezzi di fine
mese (data/history/prices_monthly.csv.gz, aggiustati per split e dividendi).

TRIMESTRI: valori di 3 mesi diretti; quelli mancanti (il 4o trimestre nei 10-K, i flussi di cassa cumulati da inizio
esercizio) per differenza fra due periodi con lo stesso inizio distanti un trimestre (12 mesi - 9 mesi, 6 - 3...).
Esercizi diversi (NVDA chiude a gennaio, MU a fine agosto) messi sul trimestre di CALENDARIO che contiene la meta' del
periodo (fine - 45 giorni).

GRUPPI: somma dei ricavi dei membri presenti (crescita sullo stesso trimestre dell'anno prima solo coi membri presenti
in entrambi), margini = somma dei profitti / somma dei ricavi, prezzo = media dei rendimenti mensili a pesi uguali.

Uso:  python -m src.export.export_theme_memory      -> web/theme_memory.json
"""
import json
import os

import numpy as np
import pandas as pd

from src.collect import fundamentals_pit as FP
from src.paths import data, ROOT_DIR

GROUPS = [
    ("mem", "Memory", "Memorie", ["MU"]),
    ("sto", "Storage (flash and disks)", "Storage (flash e dischi)", ["WDC", "STX", "SNDK"]),
    ("ai", "AI and compute chips", "Chip per AI e calcolo", ["NVDA", "AMD", "AVGO", "MRVL"]),
    ("cpu", "CPUs and phones", "Processori e telefoni", ["INTC", "QCOM"]),
    ("ana", "Analog and microcontrollers", "Analogici e microcontrollori", ["TXN", "ADI", "MCHP", "NXPI", "ON", "SWKS", "MPWR"]),
    ("eq", "Chipmaking equipment", "Macchinari per chip", ["AMAT", "LRCX", "KLAC", "TER"]),
]
REV = ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "SalesRevenueNet",
       "RevenueFromContractWithCustomerIncludingAssessedTax", "SalesRevenueGoodsNet"]
# DOMANDA (24/12): investimenti (cassa per fabbricati, data center e macchine) dei grandi clienti dei chip per l'AI
HYPER = [("MSFT", "Microsoft"), ("GOOGL", "Alphabet"), ("AMZN", "Amazon"), ("META", "Meta"), ("ORCL", "Oracle")]
COGS = ["CostOfGoodsAndServicesSold", "CostOfRevenue", "CostOfGoodsSold", "CostOfGoodsAndServiceExcludingDepreciationDepletionAndAmortization"]
START = "2009Q1"


def _quarters(rows: pd.DataFrame) -> pd.Series:
    """{fine periodo: valore di 3 mesi} da righe di flusso (start, end, val) di una voce."""
    r = rows.dropna(subset=["start"]).copy()
    r["s"], r["e"] = pd.to_datetime(r["start"]), pd.to_datetime(r["end"])
    r["dur"] = (r["e"] - r["s"]).dt.days
    out = {}
    for _, x in r[(r["dur"] >= 80) & (r["dur"] <= 100)].iterrows():
        out[x["e"]] = x["val"]
    for _, g in r.groupby("s"):                       # cumulati con lo stesso inizio: differenze di un trimestre
        g = g.sort_values("e")
        es, vs = list(g["e"]), list(g["val"])
        for i in range(1, len(es)):
            if 80 <= (es[i] - es[i - 1]).days <= 100 and es[i] not in out:
                out[es[i]] = vs[i] - vs[i - 1]
    return pd.Series(out, dtype=float).sort_index()


def _cal_q(e: pd.Timestamp) -> str:
    return str((e - pd.Timedelta(days=45)).to_period("Q"))


def _flow(d: pd.DataFrame, tags: list, how: str = "first") -> pd.Series:
    """Serie trimestrale (trimestre di calendario) di una voce; piu' tag: il primo disponibile (ricavi: il piu' grande)."""
    parts = [_quarters(d[d["tag"] == t]) for t in tags]
    parts = [p for p in parts if len(p)]
    if not parts:
        return pd.Series(dtype=float)
    if how == "max":
        s = pd.concat(parts, axis=1).max(axis=1)
    else:
        s = parts[0]
        for p in parts[1:]:
            s = s.combine_first(p)
    s.index = [_cal_q(e) for e in s.index]
    return s[~s.index.duplicated(keep="last")].sort_index()


def _instant(d: pd.DataFrame, tag: str) -> pd.Series:
    r = d[(d["tag"] == tag) & d["start"].isna()]
    s = pd.Series(r["val"].values, index=pd.to_datetime(r["end"]))
    s = s[~s.index.duplicated(keep="last")].sort_index()
    s.index = [_cal_q(e + pd.Timedelta(days=1)) for e in s.index]   # saldo a fine periodo -> trimestre che si chiude
    return s[~s.index.duplicated(keep="last")]


def company(tk: str, d: pd.DataFrame) -> pd.DataFrame:
    d = d.sort_values("filed").drop_duplicates(["tag", "unit", "start", "end"], keep="last")
    d = d[d["unit"] == "USD"] if "unit" in d.columns else d
    rev = _flow(d, REV, "max")
    gp = _flow(d, ["GrossProfit"])
    cogs = _flow(d, COGS)
    gp = gp.combine_first(rev - cogs) if len(cogs) else gp
    cogs = cogs.combine_first(rev - gp) if len(gp) else cogs
    q = pd.DataFrame({"rev": rev, "gp": gp, "cogs": cogs, "op": _flow(d, ["OperatingIncomeLoss"]),
                      "ni": _flow(d, ["NetIncomeLoss", "ProfitLoss"]),
                      "capex": _flow(d, ["PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets"]),
                      "inv": _instant(d, "InventoryNet")})
    q = q[(q.index >= START) & q["rev"].notna() & (q["rev"] > 0)]
    return q


def prices_quarterly() -> pd.DataFrame:
    p = pd.read_csv(data(os.path.join("history", "prices_monthly.csv.gz")), index_col=0, parse_dates=True)
    return p


def _r(v, n=1):
    return None if v is None or not np.isfinite(v) else round(float(v), n)


def metrics(q: pd.DataFrame) -> dict:
    """Serie per trimestre: ricavi (mld), crescita a/a, margini, giorni di scorte, investimenti/ricavi (12 mesi)."""
    idx = list(q.index)
    out = {k: [] for k in ["rev", "yoy", "gm", "om", "inv_days", "capex_rev"]}
    for i, k in enumerate(idx):
        r = q.loc[k]
        prev = str(pd.Period(k) - 4)
        yo = (r["rev"] / q.loc[prev, "rev"] - 1) * 100 if prev in q.index and q.loc[prev, "rev"] > 0 else None
        last4 = [str(pd.Period(k) - j) for j in range(4)]
        ttm_ok = all(x in q.index for x in last4)
        cx = q.loc[last4, "capex"].sum() / q.loc[last4, "rev"].sum() * 100 if ttm_ok and q.loc[last4, "capex"].notna().all() else None
        out["rev"].append(_r(r["rev"] / 1e9, 3))
        out["yoy"].append(_r(yo))
        out["gm"].append(_r(r["gp"] / r["rev"] * 100) if pd.notna(r["gp"]) else None)
        out["om"].append(_r(r["op"] / r["rev"] * 100) if pd.notna(r["op"]) else None)
        out["inv_days"].append(_r(r["inv"] / r["cogs"] * 91, 0) if pd.notna(r["inv"]) and pd.notna(r["cogs"]) and r["cogs"] > 0 else None)
        out["capex_rev"].append(_r(cx))
    return {"q": idx, **out}


def group_metrics(comp: dict, members: list) -> dict:
    qs = sorted({k for t in members if t in comp for k in comp[t].index})
    out = {k: [] for k in ["rev", "yoy", "gm", "om", "inv_days", "capex_rev", "n"]}
    for k in qs:
        have = [t for t in members if t in comp and k in comp[t].index]
        rows = pd.DataFrame([comp[t].loc[k] for t in have], index=have)
        prev = str(pd.Period(k) - 4)
        both = [t for t in have if prev in comp[t].index]
        yo = (rows.loc[both, "rev"].sum() / sum(comp[t].loc[prev, "rev"] for t in both) - 1) * 100 if both else None

        def ratio(num, den, sub=None):
            s = rows.dropna(subset=[num, den])
            return s[num].sum() / s[den].sum() if len(s) and s[den].sum() > 0 else None
        gm, om = ratio("gp", "rev"), ratio("op", "rev")
        inv = ratio("inv", "cogs")
        last4 = [str(pd.Period(k) - j) for j in range(4)]
        full = [t for t in have if all(x in comp[t].index for x in last4) and comp[t].loc[last4, "capex"].notna().all()]
        cx = (sum(comp[t].loc[last4, "capex"].sum() for t in full) / sum(comp[t].loc[last4, "rev"].sum() for t in full) * 100) if full else None
        out["rev"].append(_r(rows["rev"].sum() / 1e9, 3)); out["yoy"].append(_r(yo))
        out["gm"].append(_r(gm * 100) if gm is not None else None); out["om"].append(_r(om * 100) if om is not None else None)
        out["inv_days"].append(_r(inv * 91, 0) if inv is not None else None); out["capex_rev"].append(_r(cx))
        out["n"].append(len(have))
    return {"q": qs, **out}


def price_index(px: pd.DataFrame, members: list) -> dict:
    """Indice di prezzo a fine trimestre (base 100 al primo trimestre), rendimenti mensili a pesi uguali."""
    cols = [t for t in members if t in px.columns]
    if not cols:
        return {"q": [], "v": []}
    r = px[cols].pct_change(fill_method=None)
    r = r[r.index >= pd.Timestamp("2009-01-01")]
    idx = (1 + r.mean(axis=1).fillna(0)).cumprod() * 100
    qe = idx.groupby(idx.index.to_period("Q")).last()
    return {"q": [str(p) for p in qe.index], "v": [round(float(v), 2) for v in qe.values]}


def lead_lag(price: dict, m: dict, max_lag: int = 6) -> dict:
    """Correlazione fra il rendimento del prezzo sui 12 mesi a fine trimestre t e la crescita dei ricavi a/a al
    trimestre t+k (k = 0..max_lag): il k migliore dice di quanti trimestri il prezzo anticipa i ricavi."""
    p = pd.Series(price["v"], index=price["q"])
    p12 = (p / p.shift(4) - 1) * 100
    y = pd.Series(m["yoy"], index=m["q"], dtype=float)
    res = []
    for k in range(0, max_lag + 1):
        yk = y.copy(); yk.index = [str(pd.Period(q) - k) for q in yk.index]
        j = pd.concat([p12, yk], axis=1, keys=["p", "y"]).dropna()
        res.append(round(float(j["p"].corr(j["y"])), 2) if len(j) > 12 else None)
    ok = [(c, k) for k, c in enumerate(res) if c is not None]
    best = max(ok)[1] if ok else None
    return {"corr": res, "best": best}


def turns(m: dict, price: dict, key: str = "gm", w: int = 4) -> list:
    """Massimi e minimi del margine lordo (estremo su +-w trimestri, quindi confermati solo w trimestri dopo) e massimo/minimo del prezzo nei 4 trimestri prima e
    dopo: quanti trimestri il prezzo ha anticipato la svolta del margine (positivo = prima)."""
    s = pd.Series(m[key], index=m["q"], dtype=float).dropna()
    p = pd.Series(price["v"], index=price["q"])
    out = []
    for i in range(w, len(s) - w):                   # solo svolte confermate: w trimestri dopo gia' depositati
        win = s.iloc[max(0, i - w): i + w + 1]
        v = s.iloc[i]
        kind = "peak" if v == win.max() else ("trough" if v == win.min() else None)
        if not kind or (out and out[-1]["kind"] == kind):
            continue
        if len(win) < w + 2:
            continue
        q0 = pd.Period(s.index[i])
        rng = [str(q0 + j) for j in range(-4, 5) if str(q0 + j) in p.index]
        if not rng:
            continue
        pw = p.loc[rng]
        pq = pw.idxmax() if kind == "peak" else pw.idxmin()
        out.append({"kind": kind, "q": s.index[i], "v": round(float(v), 1), "price_q": pq,
                    "lead": (q0 - pd.Period(pq)).n})
    return out


def hyperscalers(groups: list, pit_h: pd.DataFrame) -> dict:
    """Investimenti trimestrali degli hyperscaler (mld $), totale su 12 mesi e sua crescita a/a (solo chi ha 8 trimestri),
    investimenti sui ricavi; poi di quanto la crescita degli investimenti anticipa i ricavi e il prezzo dei gruppi di chip."""
    comp = {}
    for tk, _ in HYPER:
        d = pit_h[pit_h["ticker"] == tk]
        if len(d):
            q = company(tk, d)
            if len(q):
                comp[tk] = q[["rev", "capex"]]
    qs = sorted({k for q in comp.values() for k in q.index if q.loc[k, "capex"] == q.loc[k, "capex"]})
    cnt = {k: sum(1 for q in comp.values() if k in q.index and pd.notna(q.loc[k, "capex"])) for k in qs}
    qs = [k for k in qs if cnt[k] >= 3]                       # almeno 3 dei 5 (Alphabet c'e' dal 2015)
    while len(qs) > 1 and cnt[qs[-1]] < cnt[qs[-2]]:          # ultimo trimestre depositato solo da alcuni (Oracle chiude a maggio)
        qs.pop()
    per = {tk: [_r(comp[tk]["capex"].get(k, np.nan) / 1e9, 2) if k in comp[tk].index else None for k in qs] for tk in comp}
    ttm, yoy, cxr = [], [], []
    for k in qs:
        l4 = [str(pd.Period(k) - j) for j in range(4)]
        p4 = [str(pd.Period(k) - j) for j in range(4, 8)]
        full = [tk for tk in comp if all(x in comp[tk].index and pd.notna(comp[tk].loc[x, "capex"]) for x in l4)]
        both = [tk for tk in full if all(x in comp[tk].index and pd.notna(comp[tk].loc[x, "capex"]) for x in p4)]
        ttm.append(_r(sum(comp[tk].loc[l4, "capex"].sum() for tk in full) / 1e9, 1) if full else None)
        yoy.append(_r((sum(comp[tk].loc[l4, "capex"].sum() for tk in both) / sum(comp[tk].loc[p4, "capex"].sum() for tk in both) - 1) * 100)
                   if both else None)
        cxr.append(_r(sum(comp[tk].loc[l4, "capex"].sum() for tk in full) / sum(comp[tk].loc[l4, "rev"].sum() for tk in full) * 100)
                   if full else None)
    cy = pd.Series(yoy, index=qs, dtype=float)
    lead = []
    for g in groups:
        if g["id"] not in ("mem", "sto", "ai", "eq"):
            continue
        ry = pd.Series(g["yoy"], index=g["q"], dtype=float)
        p = pd.Series(g["price"]["v"], index=g["price"]["q"])
        p12 = (p / p.shift(4) - 1) * 100
        cr, cp, pre = [], [], {}
        for k in range(0, 7):
            a = ry.copy(); a.index = [str(pd.Period(q) - k) for q in a.index]
            j = pd.concat([cy, a], axis=1, keys=["c", "r"]).dropna()
            cr.append(round(float(j["c"].corr(j["r"])), 2) if len(j) > 12 else None)
            # prezzo: variazione sui 12 mesi che finisce k+1 trimestri dopo (il bilancio esce nel trimestre dopo)
            b = p12.copy(); b.index = [str(pd.Period(q) - k - 1) for q in b.index]
            j = pd.concat([cy, b], axis=1, keys=["c", "p"]).dropna()
            cp.append(round(float(j["c"].corr(j["p"])), 2) if len(j) > 12 else None)
            if k == 3:                    # prima del boom AI: stessa misura sui trimestri fino al 2023
                j2 = j[j.index < "2024Q1"]
                pre["price3"] = round(float(j2["c"].corr(j2["p"])), 2) if len(j2) > 12 else None
                pre["price3_n"] = len(j2)
        lead.append({"id": g["id"], "rev": cr, "price": cp, "pre2024": pre})
    return {"q": qs, "names": dict(HYPER), "per": per, "ttm": ttm, "yoy": yoy, "capex_rev": cxr, "lead": lead}


# ───────────── MONITOR DEL CICLO DELLE MEMORIE (24/12) ─────────────
# Sei segnali (stato ok / warn / alarm) e la FASE del ciclo per Micron. Stessa regola su ogni trimestre dal 2011
# (prezzo di fine trimestre) e oggi (prezzo giornaliero): la storia dice cosa e' successo dopo ogni fase.
def _pctile(hist: list, v: float):
    h = [x for x in hist if x is not None and x == x]
    return sum(1 for x in h if x < v) / len(h) if len(h) >= 8 and v is not None else None


def signals(i: int, mu: dict, hy: dict, pe_hist: list, pe_now, px_dd, px_ma) -> dict:
    """Segnali al trimestre i di MU. pe_now = P/E attuale (None = in perdita); px_dd = distanza % dal massimo a 12 mesi;
    px_ma = distanza % dalla media a 200 sedute (10 mesi nello storico)."""
    q = mu["q"]; gm = mu["gm"]; inv = mu["inv_days"]; yoy = mu["yoy"]; cx = mu["capex_rev"]
    k = q[i]
    out = {}
    # 1. investimenti degli hyperscaler: accelerazione della crescita sui 12 mesi
    hq = {qq: v for qq, v in zip(hy["q"], hy["yoy"]) if v is not None}
    k0 = max([qq for qq in hq if qq <= k], default=None)          # ultimo trimestre degli hyperscaler gia' noto
    ser = [hq.get(str(pd.Period(k0) - j)) if k0 else None for j in range(0, 9)]
    if all(v is not None for v in ser[:3]):
        top = max(v for v in ser if v is not None)
        d1, d2 = ser[0] - ser[1], ser[1] - ser[2]
        st = "alarm" if (d1 < 0 and d2 < 0) or ser[0] <= top - 15 else ("warn" if d1 < 0 else "ok")
        out["capex"] = {"state": st, "v": ser[0], "d1": round(d1, 1), "d2": round(d2, 1), "top": top, "q": k0}
    # 2. margine lordo dal picco degli ultimi 4 trimestri
    g = [gm[j] for j in range(max(0, i - 3), i + 1) if gm[j] is not None]
    if gm[i] is not None and i >= 2 and gm[i - 1] is not None and gm[i - 2] is not None:
        off = gm[i] - max(g)
        conf = gm[i] < gm[i - 1] < gm[i - 2]
        st = "alarm" if off <= -3 or conf else ("warn" if gm[i] < gm[i - 1] else "ok")
        hist = [x for x in gm[max(0, i - 40): i + 1] if x is not None]
        pos = (gm[i] - min(hist)) / (max(hist) - min(hist)) if max(hist) > min(hist) else None
        out["margin"] = {"state": st, "v": gm[i], "off_peak": round(off, 1), "d1": round(gm[i] - gm[i - 1], 1), "pos": pos}
    # 3. scorte: variazione in un anno (giorni) con i ricavi che rallentano
    if i >= 4 and inv[i] is not None and inv[i - 4] is not None:
        dv = inv[i] - inv[i - 4]
        slow = yoy[i] is not None and yoy[i - 1] is not None and yoy[i] < yoy[i - 1]
        st = "alarm" if dv > 15 and slow else ("warn" if dv > 15 or (dv > 0 and slow) else "ok")
        out["inventory"] = {"state": st, "v": inv[i], "d4": dv, "slowing": slow}
    # 4. capacita' futura: investimenti sui ricavi di MU contro la sua storia
    if cx[i] is not None:
        pc = _pctile(cx[:i], cx[i])
        if pc is not None:
            out["capacity"] = {"state": "alarm" if pc >= 0.8 else ("warn" if pc >= 0.6 else "ok"), "v": cx[i], "pct": round(pc, 2)}
    # 5. P/E nel ciclo: basso con margine record = fine ciclo; altissimo o in perdita con margine basso = inizio
    pos = out.get("margin", {}).get("pos")
    pc = _pctile(pe_hist, pe_now) if pe_now is not None else None
    if pos is not None:
        late = pc is not None and pc <= 0.2 and pos >= 0.8
        early = (pe_now is None or (pc is not None and pc >= 0.8)) and pos <= 0.3
        out["pe"] = {"state": "alarm" if late else ("ok" if early else "neutral"), "v": pe_now, "pct": None if pc is None else round(pc, 2),
                     "read": "late" if late else ("early" if early else "mid")}
    # 6. trend del prezzo: SOLO INFORMATIVO (24/12, test dell'utente). Un calo del 20% dal massimo sotto la media e' stato
    #    seguito da anni MIGLIORI, non peggiori (MU mediana +39% a 12 mesi, 86% positivi, contro +34%/69% di tutti i mesi;
    #    21 chip +43%/84% contro +25%/76%): per i chip uno storno e' un'occasione. Non conta fra gli allarmi di fine ciclo.
    if px_dd is not None and px_ma is not None:
        out["price"] = {"state": "neutral", "dd": round(px_dd, 1), "ma": round(px_ma, 1),
                        "read": "pullback" if px_dd <= -20 and px_ma < 0 else ("dip" if px_dd <= -20 or px_ma < 0 else "trend")}
    return out


def phase(pos, past12) -> str:
    """Fase del ciclo delle memorie (24/12, dopo il test dell'utente: la vecchia regola dava anni positivi in ogni fase).
    pos = margine lordo di Micron nel suo intervallo dei 10 anni (0 = minimo, 1 = massimo); past12 = prezzo negli ultimi
    12 mesi (%). Il livello del margine e' il dato che separa di piu' i rendimenti dell'anno dopo, il rialzo gia' fatto
    distingue i margini alti ancora da tenere da quelli gia' prezzati. Mesi 2012-2025: fondo mediana +109% (97% positivi,
    sopra i chip 94%), meta' +43%, margini al top +18%, euforia -14% (35% positivi). Stesso ordine con soglie
    0.2-0.35 / 0.6-0.8 / 0-50% e sui soli anni fino al 2023."""
    if pos is None or not np.isfinite(pos):
        return None
    if pos <= 0.3:
        return "bottom"
    if pos < 0.7:
        return "mid"
    if past12 is None or not np.isfinite(past12):
        return None
    return "euphoria" if past12 > 30 else "mature"


def monitor(D: dict, px_m: pd.DataFrame, cache: pd.DataFrame) -> dict:
    mu = next(c for c in D["companies"] if c["tk"] == "MU")
    hy = D["hyper"]
    pe_q = {r["q"]: r["pe"] for r in D["mu_pe"]}
    eps_q = {r["q"]: r["eps"] for r in D["mu_pe"]}
    m = px_m["MU"].dropna()
    chips = sorted({t for g in D["groups"] for t in g["members"] if t in px_m.columns})
    bench = (1 + px_m[chips].pct_change(fill_method=None).mean(axis=1)).cumprod()      # chip a pesi uguali, per togliere la deriva
    gm = pd.Series(mu["gm"], index=mu["q"], dtype=float)
    hist = []
    for n, d in enumerate(m.index):
        if d < pd.Timestamp("2011-01-01") or n < 12:
            continue
        ks = [k for k in mu["q"] if pd.Period(k).end_time + pd.Timedelta(days=60) <= d]   # bilanci gia' usciti
        if len(ks) < 9:
            continue
        j = mu["q"].index(ks[-1])
        h = gm.iloc[max(0, j - 40): j + 1].dropna()
        pos = (gm.iloc[j] - h.min()) / (h.max() - h.min()) if h.max() > h.min() else None
        past = (m.iloc[n] / m.iloc[n - 12] - 1) * 100
        fwd = xs = None
        if n + 12 < len(m):
            fwd = (m.iloc[n + 12] / m.iloc[n] - 1) * 100
            xs = fwd - (bench.loc[m.index[n + 12]] / bench.loc[d] - 1) * 100
        hist.append({"m": d.strftime("%Y-%m"), "q": ks[-1], "phase": phase(pos, past), "pos": _r(pos, 2), "past12": _r(past, 0),
                     "fwd": _r(fwd, 0), "xs": _r(xs, 0)})
    # oggi: ultimo trimestre di bilancio + prezzo giornaliero
    i = len(mu["q"]) - 1
    p = cache["MU"].dropna()
    dd = (p.iloc[-1] / p.iloc[-252:].max() - 1) * 100
    ma = (p.iloc[-1] / p.iloc[-200:].mean() - 1) * 100
    eps = eps_q.get(mu["q"][i])
    pe_now = round(float(p.iloc[-1] / eps), 1) if eps and eps > 0 else None
    pe_hist = [pe_q[x] for x in mu["q"][:i] if pe_q.get(x) is not None]
    sig = signals(i, mu, hy, pe_hist, pe_now, dd, ma)
    past_now = (p.iloc[-1] / p.iloc[-253] - 1) * 100 if len(p) > 252 else None
    pos_now = sig.get("margin", {}).get("pos")
    rel = None
    if "SMH" in cache.columns:
        s = cache["SMH"].dropna()
        rel = round(float(((p.iloc[-1] / p.iloc[-63]) / (s.iloc[-1] / s.iloc[-63]) - 1) * 100), 1)
    if "price" in sig:
        sig["price"]["rel3m_smh"] = rel
    def stats(xs):
        f = [h["fwd"] for h in xs]; x = [h["xs"] for h in xs]
        return {"n": len(f), "med": _r(float(np.median(f)), 0), "avg": _r(float(np.mean(f)), 0), "pos": _r(100 * float(np.mean([v > 0 for v in f])), 0),
                "xs_med": _r(float(np.median(x)), 0), "xs_pos": _r(100 * float(np.mean([v > 0 for v in x])), 0)}
    done = [h for h in hist if h["fwd"] is not None and h["xs"] is not None]
    st = {k: stats([h for h in done if h["phase"] == k]) for k in ("bottom", "mid", "mature", "euphoria") if any(h["phase"] == k for h in done)}
    for k in st:          # episodi = periodi consecutivi nella stessa fase
        st[k]["episodes"] = sum(1 for a, b in zip([None] + done[:-1], done) if b["phase"] == k and (a is None or a["phase"] != k))
    st["all"] = stats(done)
    ph = phase(pos_now, past_now)
    return {"asof_price": p.index[-1].strftime("%Y-%m-%d"), "asof_q": mu["q"][i], "hyper_q": hy["q"][-1], "signals": sig,
            "phase": ph, "pos": _r(pos_now, 2), "past12": _r(past_now, 0), "history": hist, "phase_stats": st}


def price_turns(D: dict, px_m: pd.DataFrame, tk: str = "MU", th: float = 0.35) -> dict:
    """Svolte del PREZZO (massimi e minimi con movimenti di almeno th fra l'uno e l'altro, prezzi di fine mese) e cosa
    dicevano i bilanci GIA' USCITI in quel momento (trimestre chiuso almeno 2 mesi prima): margine, ricavi, scorte,
    investimenti degli hyperscaler, P/E. Serve a vedere cosa ha accompagnato le svolte del prezzo, non il contrario."""
    px = px_m[tk].dropna()
    px = px[px.index >= "2009-01-01"]
    turns, ext, mode = [], 0, None
    for i in range(1, len(px)):
        v, e = px.iloc[i], px.iloc[ext]
        if mode in (None, "up"):
            if v > e:
                ext = i
            elif v <= e * (1 - th):
                turns.append(("peak", ext)); mode, ext = "down", i
                continue
        if mode == "down":
            if v < e:
                ext = i
            elif v >= e * (1 + th):
                turns.append(("trough", ext)); mode, ext = "up", i
    c = next(x for x in D["companies"] if x["tk"] == tk)
    Q = pd.DataFrame({"gm": c["gm"], "inv": c["inv_days"], "yoy": c["yoy"], "cx": c["capex_rev"]}, index=c["q"])
    HY = pd.Series(D["hyper"]["yoy"], index=D["hyper"]["q"], dtype=float).dropna()
    eps = {r["q"]: r["eps"] for r in D["mu_pe"]} if tk == "MU" else {}
    out = []
    for n, (kind, i) in enumerate(turns):
        d = px.index[i]
        known = str((d - pd.DateOffset(months=2)).to_period("Q"))
        ks = [k for k in Q.index if k <= known]
        if len(ks) < 5:
            continue
        k = ks[-1]; j = Q.index.get_loc(k)
        f = lambda col, a: (Q[col].iloc[j] - Q[col].iloc[a]) if pd.notna(Q[col].iloc[j]) and pd.notna(Q[col].iloc[a]) else None
        hk = [x for x in HY.index if x <= known]
        e = eps.get(k)
        nxt = turns[n + 1][1] if n + 1 < len(turns) else len(px) - 1
        out.append({"kind": kind, "month": d.strftime("%Y-%m"), "price": _r(px.iloc[i], 2),
                    "move": _r((px.iloc[nxt] / px.iloc[i] - 1) * 100, 0), "move_to": px.index[nxt].strftime("%Y-%m"),
                    "open": n + 1 >= len(turns), "q": k, "gm": _r(Q["gm"].iloc[j]), "gm_d1": _r(f("gm", j - 1)),
                    "yoy": _r(Q["yoy"].iloc[j], 0), "yoy_d1": _r(f("yoy", j - 1), 0), "inv_d4": _r(f("inv", j - 4), 0),
                    "hyper": _r(HY[hk[-1]], 0) if hk else None, "hyper_acc": _r(HY[hk[-1]] - HY[hk[-3]], 0) if len(hk) >= 3 else None,
                    "pe": _r(px.iloc[i] / e, 1) if e and e > 0 else None})
    def frac(kind, test):
        xs = [t for t in out if t["kind"] == kind]
        ok = [t for t in xs if test(t) is not None]
        return {"yes": sum(1 for t in ok if test(t)), "n": len(ok)}
    summ = {}
    for kind in ("peak", "trough"):
        summ[kind] = {"gm_up": frac(kind, lambda t: None if t["gm_d1"] is None else t["gm_d1"] > 0),
                      "rev_slow": frac(kind, lambda t: None if t["yoy_d1"] is None else t["yoy_d1"] < 0),
                      "inv_up": frac(kind, lambda t: None if t["inv_d4"] is None else t["inv_d4"] > 0),
                      "hyper_slow": frac(kind, lambda t: None if t["hyper_acc"] is None else t["hyper_acc"] < 0)}
    return {"tk": tk, "threshold": th, "turns": out, "summary": summ}


DRIVERS = ["rev_yoy", "rev_acc", "gm_d", "gm_lvl", "inv_d4", "cx_d4", "hy_acc", "past"]


def drivers(D: dict) -> dict:
    """Cosa dice qualcosa sul PREZZO: correlazione fra i dati noti al trimestre t (bilancio di t, uscito nel trimestre
    dopo) e la variazione del prezzo del gruppo dalla fine di t+1 alla fine di t+5 (12 mesi, niente look-ahead).
    Dati: crescita ricavi a/a, sua accelerazione (vs trimestre prima), variazione del margine lordo sul trimestre,
    margine contro la media dei 5 anni, variazione dei giorni di scorte in un anno, variazione di investimenti/ricavi in
    un anno, accelerazione degli investimenti degli hyperscaler (crescita a/a meno quella di 2 trimestri prima), prezzo
    degli ultimi 12 mesi. Anche sui soli trimestri fino al 2023 (prima del boom AI)."""
    HY = pd.Series(D["hyper"]["yoy"], index=D["hyper"]["q"], dtype=float)
    hacc = HY - HY.shift(2)
    out = []
    for g in D["groups"]:
        q = pd.DataFrame({k: g[k] for k in ["yoy", "gm", "inv_days", "capex_rev"]}, index=g["q"], dtype=float)
        f = pd.DataFrame(index=q.index)
        f["rev_yoy"] = q["yoy"]; f["rev_acc"] = q["yoy"] - q["yoy"].shift(1)
        f["gm_d"] = q["gm"] - q["gm"].shift(1); f["gm_lvl"] = q["gm"] - q["gm"].rolling(20, min_periods=8).mean()
        f["inv_d4"] = q["inv_days"] - q["inv_days"].shift(4); f["cx_d4"] = q["capex_rev"] - q["capex_rev"].shift(4)
        f["hy_acc"] = hacc.reindex(f.index)
        p = pd.Series(g["price"]["v"], index=g["price"]["q"])
        f["past"] = ((p / p.shift(4) - 1) * 100).reindex(f.index)
        f["fwd"] = ((p.shift(-5) / p.shift(-1) - 1) * 100).reindex(f.index)
        f = f.dropna(subset=["fwd"])
        pre = f[f.index < "2024Q1"]
        corr = lambda x, c: _r(float(x[c].corr(x["fwd"])), 2) if x[c].notna().sum() > 12 else None
        out.append({"id": g["id"], "n": len(f), "corr": {c: corr(f, c) for c in DRIVERS},
                    "pre2024": {c: corr(pre, c) for c in DRIVERS}, "n_pre": len(pre)})
    return {"cols": DRIVERS, "groups": out}


def build() -> dict:
    tks = sorted({t for g in GROUPS for t in g[3]})
    pit = FP.load(tks)
    comp = {}
    for tk in tks:
        d = pit[pit["ticker"] == tk]
        if len(d):
            q = company(tk, d)
            if len(q):
                comp[tk] = q
    px = prices_quarterly()
    con = pd.read_csv(data("sp500_constituents.csv"))
    names = {str(s).replace(".", "-"): n for s, n in zip(con["Symbol"], con["Security"])}
    groups = []
    for gid, en, it, members in GROUPS:
        m = group_metrics(comp, members)
        pr = price_index(px, members)
        groups.append({"id": gid, "en": en, "it": it, "members": [t for t in members if t in comp], **m,
                       "price": pr, "lead_lag": lead_lag(pr, m), "turns": turns(m, pr)})
    cos = []
    for gid, en, it, members in GROUPS:
        for tk in members:
            if tk in comp:
                m = metrics(comp[tk])
                pr = price_index(px, [tk])
                cos.append({"tk": tk, "name": names.get(tk, tk), "group": gid, **m, "price": pr,
                            "lead_lag": lead_lag(pr, m)})
    # P/E di MU (nessuno split dal 2000: prezzo aggiustato e utile per azione confrontabili)
    pe = []
    if "MU" in comp:
        d = pit[pit["ticker"] == "MU"].sort_values("filed").drop_duplicates(["tag", "unit", "start", "end"], keep="last")
        eps = _flow(d[d["tag"] == "EarningsPerShareDiluted"], ["EarningsPerShareDiluted"])
        p = px["MU"].dropna(); pq = p.groupby(p.index.to_period("Q")).last()
        for k in eps.index:
            last4 = [str(pd.Period(k) - j) for j in range(4)]
            if k >= START and all(x in eps.index for x in last4) and pd.Period(k) in pq.index:
                e4 = eps.loc[last4].sum()
                pe.append({"q": k, "eps": round(float(e4), 2), "pe": round(float(pq[pd.Period(k)] / e4), 1) if e4 > 0 else None})
    last = max(q for c in cos for q in c["q"])
    hyper = hyperscalers(groups, FP.load([t for t, _ in HYPER]))
    out = {"asof": last, "groups": groups, "companies": cos, "mu_pe": pe, "hyper": hyper}
    from src.rank import price_cache
    out["monitor"] = monitor(out, px, price_cache.load())
    out["mu_turns"] = price_turns(out, px)
    out["drivers"] = drivers(out)
    return out


def main():
    out = build()
    path = os.path.join(ROOT_DIR, "web", "theme_memory.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(out, f, separators=(",", ":"))
    print(f"theme_memory.json: {len(out['groups'])} gruppi, {len(out['companies'])} titoli, ultimo trimestre {out['asof']}")
    for g in out["groups"]:
        ll = g["lead_lag"]
        print(f"  {g['it']:32s} {g['q'][0]}..{g['q'][-1]} membri {g['members']}  prezzo anticipa i ricavi di {ll['best']} trim. "
              f"(corr {ll['corr']})  ultimo: yoy {g['yoy'][-1]} gm {g['gm'][-1]} inv {g['inv_days'][-1]}")
    mo = out["monitor"]
    print(f"  MONITOR fase oggi: {mo['phase']}  segnali: " + ", ".join(f"{k}={v['state']}" for k, v in mo["signals"].items()))
    print(f"    dopo ogni fase (prezzo MU 4 trimestri dopo): {mo['phase_stats']}")
    print("    storia: " + " ".join(f"{h['q']}:{(h['phase'] or '-')[:4]}" for h in mo["history"]))
    h = out["hyper"]
    print(f"  hyperscaler {h['q'][0]}..{h['q'][-1]}: 12 mesi {h['ttm'][-1]} mld, crescita {h['yoy'][-1]}%, su ricavi {h['capex_rev'][-1]}%")
    for l in h["lead"]:
        print(f"    {l['id']}: ricavi {l['rev']}  prezzo {l['price']}")


if __name__ == "__main__":
    main()
