"""
brief_facts.py — le parti del BRIEF formato 3 (07/11) CALCOLATE DAL CODICE, senza LLM.

Il brief formato 3 segue l'ordine: cosa ha mosso il mercato, rischi, opportunita', macro, fase del mercato,
settori, big moves. Qui c'e' tutto quello che si puo' contare invece di farlo leggere al modello:

  market_headlines  i titoli sul MERCATO della seduta (non raggruppati in eventi: il 5/11 il raggruppamento a
                    blocchi aveva spezzato il tema del voto di midterm in eventi da 3-4 titoli e il brief non
                    nominava la causa), con un numero che il modello cita come fonte
  macro_changes     solo le serie FRED cambiate davvero, ognuna con la SUA data: il 7/11 il brief ha preso i
                    payrolls di settembre (29k) come notizia del giorno, quando quel giorno era uscito +165k
  risk_dashboard    livello rispetto alla storia + direzione a 3 mesi (FLAG = alto e in salita)
  analogs           cosa e' successo DOPO situazioni simili (n, mediana, % positivi): storia, non previsione
  phase             fase del mercato con regole fisse (distanza dai massimi, medie 50/200, ampiezza, VIX)
  sectors_line      settori della seduta e del mese: la giornata conferma o rovescia il mese?
  big_moves         i titoli che si sono mossi di piu': per notizie PROPRIE (8-K nella finestra della seduta)
                    o insieme al mercato; tra questi, chi aveva risultati buoni appena prima (candidati)

Tutto solo con dati fino alla chiusura della seduta (market_asof): niente look-ahead.
"""
import re
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from src.paths import data

ET = ZoneInfo("America/New_York")

# ─────────────────────────── finestra della seduta ───────────────────────────
def _etf_prices() -> pd.DataFrame:
    return pd.read_csv(data("etf_prices.csv"), index_col=0, parse_dates=True).sort_index()


def session_window(asof: str, e: pd.DataFrame = None) -> tuple:
    """(inizio, fine) in UTC della seduta `asof`: dalla chiusura della seduta prima (16:00 New York) alla chiusura
    di questa. Un 8-K depositato dopo la chiusura di ieri muove la seduta di oggi; uno dopo la chiusura di oggi no."""
    e = _etf_prices() if e is None else e
    d = pd.Timestamp(asof)
    prev = e.index[e.index < d]
    p = prev[-1] if len(prev) else d - pd.offsets.BDay(1)
    start = pd.Timestamp(f"{p.date()} 16:00", tz=ET).tz_convert("UTC")
    end = pd.Timestamp(f"{d.date()} 16:00", tz=ET).tz_convert("UTC")
    return start, end


# ─────────────────────────── titoli sul mercato ───────────────────────────
MKT = re.compile(r"stock market|wall street|s&p ?500|s&p\b|nasdaq|\bdow\b|sell-?off|\brout\b|rally|rallies|correction|"
                 r"futures|treasur|yields?\b|\bfed\b|fomc|powell|rate (hike|cut)|hikes?\b|inflation|\bcpi\b|payroll|"
                 r"jobs report|jobs data|unemployment|labor market|\bgdp\b|recession|tariff|midterm|election|senate|"
                 r"oil prices|\bcrude\b|\boil\b|opec|\bgold\b|dollar|bitcoin|recession|hedge funds?|chip stocks|"
                 r"tech stocks|ai trade|ai stocks|ai (spending|capex|bubble|slowdown)|data cent|bank of england|"
                 r"\becb\b|\bboj\b|global (stocks|markets)|asian markets|european stocks|volatility|\bvix\b|"
                 r"investors|markets? (wrap|today|close)|stocks (fall|drop|rise|slide|tumble|sink|jump|surge|rebound|plunge)|"
                 r"iran|china|war\b", re.I)
CAUSE = re.compile(r"\b(after|as|amid|on fears?|triggered|because|why|over fears?|on hopes?|weighs?|lifts?|sparks?)\b", re.I)
RISK = re.compile(r"\bfed\b|hike|inflation|\boil\b|crude|iran|\bwar\b|tariff|china|credit|default|data cent|capex|"
                  r"ai (spending|slowdown|bubble)|regulat|\bban\b|election|midterm|senate|recession|layoff|"
                  r"hedge funds?|bank of england|\becb\b|yields?\b|treasur|debt|deficit|shutdown|sanction", re.I)
CAT_W = {"markets": 3, "macro": 3, "geopolitics": 2, "commodities": 2, "sector": 0, "company": 0}


CUTOFF_ET = "06:00"     # i titoli di una seduta arrivano fino a quest'ora (New York) del giorno di borsa successivo


def headline_cutoff(asof: str):
    """Fine (UTC) della finestra dei titoli della seduta `asof`: le 06:00 di New York della seduta SUCCESSIVA.
    Dentro i commenti della sera e della notte (il giro normale e' alle 23:00 ET, il recupero alle 02:00 ET) e il
    weekend (venerdi' -> lunedi'); fuori i dati delle 08:30 ET (CPI, lavoro) e la seduta dopo. None se il
    calendario non risponde: niente limite, come prima."""
    try:
        from src.rank.nyse_calendar import next_session
        nxt = next_session(pd.Timestamp(asof))
        return pd.Timestamp(f"{nxt.date()} {CUTOFF_ET}", tz=ET).tz_convert("UTC")
    except Exception:
        return None


def market_headlines(news: list, asof: str, noise=None, max_n: int = 40, e: pd.DataFrame = None,
                     since: str = None, until=None) -> list:
    """Titoli sul mercato pubblicati nella finestra della seduta (o dopo, fino alla raccolta), i piu' "di mercato"
    per primi. Ritorna [{id, title, publisher, url, category}] con id progressivo da citare.
    since (UTC ISO): solo i titoli pubblicati DOPO (edizione weekend: dopo il brief precedente).
    until (UTC): fine della finestra; di default headline_cutoff(asof). Senza, un giro in ritardo (quello del 10/12
    partito alle 15:49 UTC per la seduta del 9) prendeva le notizie della seduta DOPO (il CPI del 10) e le usava come
    causa della seduta raccontata: titoli di due giornate quasi uguali."""
    start, _ = session_window(asof, e)
    if since:
        start = max(start, pd.Timestamp(since))
    until = headline_cutoff(asof) if until is None else pd.Timestamp(until)
    seen, cand = set(), []
    for n in news:
        t = (n.get("title") or "").strip()
        if not t or n.get("category") == "filing" or (noise is not None and noise.search(t)):
            continue
        pub = pd.Timestamp(n.get("published")) if n.get("published") else None
        if pub is None or pub < start or (until is not None and pub >= until):
            continue
        hits = len(MKT.findall(t))
        cat = n.get("category") or ""
        if cat in ("company", "sector") and hits < 1:
            continue
        if cat == "geopolitics" and hits < 2 and n.get("source") == "gdelt":
            continue                      # gdelt porta molta cronaca locale ("Florida election system")
        key = re.sub(r"[^a-z0-9]+", "", t.lower())[:50]
        if key in seen:
            continue
        seen.add(key)
        score = CAT_W.get(cat, 0) + 2 * min(hits, 3) + (1 if CAUSE.search(t) else 0)
        cand.append((score, pub.value, n))
    cand.sort(key=lambda x: (-x[0], -x[1]))          # i piu' "di mercato", poi i piu' recenti
    out = []
    for i, (_, _, n) in enumerate(cand[:max_n]):
        out.append({"id": i + 1, "title": n["title"].strip()[:140], "publisher": n.get("publisher") or n.get("source"),
                    "url": n.get("url"), "category": n.get("category")})
    return out


RECENT_RESULTS_DAYS = 45                       # risultati gia' depositati da meno di cosi': la data "next" di Yahoo e' vecchia


def _recent_reporters(asof: str, filings: pd.DataFrame = None) -> set:
    """Titoli con un 8-K di risultati (item 2.02) negli ultimi RECENT_RESULTS_DAYS giorni fino ad `asof`."""
    try:
        if filings is None:
            from src.collect import filings as _fl
            filings = _fl.load()
        f = filings[(filings["form"] == "8-K") & filings["items"].fillna("").astype(str).str.contains(r"(?:^|,)2\.02(?:,|$)")]
        d = pd.to_datetime(f["date"])
        d0 = pd.Timestamp(asof)
        return set(f.loc[(d <= d0) & (d > d0 - pd.Timedelta(days=RECENT_RESULTS_DAYS)), "ticker"])
    except Exception:
        return set()


def earnings_ahead(asof: str, days: int = 9, top: int = 15, filings: pd.DataFrame = None) -> list:
    """Risultati trimestrali attesi nei prossimi `days` giorni di calendario (data/earnings_dates.csv, kind 'next'),
    le societa' piu' grandi per capitalizzazione (web/ranking.json): [{ticker, name, date}]. Edizione weekend.
    Senza chi ha GIA' depositato i risultati (8-K 2.02 recente): il 21/12 Yahoo dava ancora Micron il 23/12, uscita il 17."""
    import json as _json
    from src.paths import web as _web
    try:
        ed = pd.read_csv(data("earnings_dates.csv"))
        rk = {x["ticker"]: x for x in _json.load(open(_web("ranking.json"), encoding="utf-8"))["stocks"]}
    except Exception:
        return []
    d0 = pd.Timestamp(asof)
    ed = ed[(ed["kind"] == "next") & (pd.to_datetime(ed["date"]) > d0) & (pd.to_datetime(ed["date"]) <= d0 + pd.Timedelta(days=days))]
    done = _recent_reporters(asof, filings)
    rows = [{"ticker": t, "name": (rk.get(t) or {}).get("name") or t, "date": d, "cap": (rk.get(t) or {}).get("marketCap") or 0}
            for t, d in zip(ed["ticker"], ed["date"]) if t in rk and t not in done]
    return sorted(rows, key=lambda r: -r["cap"])[:top]


def fmt_headlines(h: list) -> str:
    return "\n".join(f"{x['id']} | {x['publisher']} | {x['title']}" for x in h)


# ─────────────────────────── macro: solo cio' che e' cambiato ───────────────────────────
# soglie sul cambio a 1 mese (serie giornaliere) per dire "cambiato davvero"
_CHG = {"DGS10": ("pt", 0.20), "DGS2": ("pt", 0.20), "T10Y2Y": ("pt", 0.20), "BAMLH0A0HYM2": ("pt", 0.25),
        "T10YIE": ("pt", 0.15), "DCOILWTICO": ("%", 10), "DTWEXBGS": ("%", 2), "ICSA": ("%", 10)}


def macro_changes(macro: list) -> dict:
    """{lines: [...], changed: [id]}. Le mensili sono "uscite settimane fa": mai la notizia del giorno."""
    lines, changed, still = [], [], []
    for m in macro:
        sid, v, u = m["id"], m["value"], m.get("unit") or ""
        if sid == "VIXCLS" or v is None:
            continue
        d1, d3 = m.get("chg_1m"), m.get("chg_3m")
        val = f"{'$' if u == '$' else ''}{v:g}{u if u in ('%', 'k') else ''}"
        if m.get("monthly"):
            lines.append(f"- {m['label']} {val}: release for {m['date'][:7]} (an OLD monthly release, not news of the day)")
            continue
        flag = False
        if sid == "DFF":
            flag = d3 is not None and abs(d3) >= 0.1
            txt = f"{d3 * 100:+.0f} bp in 3 months" if d3 is not None else ""
        elif sid in _CHG:
            kind, th = _CHG[sid]
            if kind == "%" and d1 is not None and v - d1:
                p1 = (v / (v - d1) - 1) * 100
                p3 = (v / (v - d3) - 1) * 100 if d3 is not None and v - d3 else None
                flag = abs(p1) >= th or (p3 is not None and abs(p3) >= 2 * th)
                txt = f"{p1:+.1f}% in 1 month" + (f", {p3:+.1f}% in 3 months" if p3 is not None else "")
            else:
                flag = d1 is not None and (abs(d1) >= th or (d3 is not None and abs(d3) >= 1.5 * th))
                txt = (f"{d1:+.2f} pt in 1 month" if d1 is not None else "") + (f", {d3:+.2f} pt in 3 months" if d3 is not None else "")
        else:
            txt = ""
        if flag:
            changed.append(sid)
            lines.append(f"- {m['label']} {val} (as of {m['date']}): {txt} - CHANGED")
        else:
            still.append(f"{m['label']} {val}")
    if still:
        lines.append(f"- little changed over the month: {', '.join(still)}")
    return {"lines": lines, "changed": changed}


# ─────────────────────────── rischi: livello vs storia + direzione ───────────────────────────
def _pct(s: pd.Series, x) -> int | None:
    s = s.dropna()
    return None if not len(s) else int(round((s < x).mean() * 100))


def _breadth(asof: pd.Timestamp) -> dict:
    """% di titoli dell'S&P sopra la media a 50 e 200 sedute, oggi e un mese fa."""
    try:
        p = pd.read_csv(data("prices_daily.csv"), index_col=0, parse_dates=True).sort_index()
    except Exception:
        return {}
    p = p[p.index <= asof]
    if len(p) < 260 or p.index[-1] != asof:
        return {}
    cons = set(pd.read_csv(data("sp500_constituents.csv"))["Symbol"].str.replace(".", "-", regex=False))
    p = p[[c for c in p.columns if c in cons]].iloc[-300:]
    out = {}
    for w in (50, 200):
        ma = p.rolling(w, min_periods=w).mean()
        ab = (p > ma).astype(float).where(ma.notna())
        out[w] = (round(ab.iloc[-1].mean() * 100), round(ab.iloc[-22].mean() * 100))
    return out


def _fred(sid: str, asof) -> pd.Series:
    f = pd.read_csv(data("macro_fred.csv"))
    x = f[f["series"] == sid].assign(date=lambda d: pd.to_datetime(d["date"])).set_index("date")["value"].dropna()
    return x[x.index <= asof]


def risk_dashboard(asof: str, e: pd.DataFrame = None) -> dict:
    """Indicatori di rischio: valore, percentile dalla prima data disponibile, cambio a 3 mesi, FLAG se alto (>=80°
    percentile) E in salita. Ritorna {rows: [...], lines: [...]}."""
    e = _etf_prices() if e is None else e
    d = pd.Timestamp(asof)
    e = e[e.index <= d]
    rows = []

    def add(name, val, unit, pct, since, chg3, rising, flag, tip):
        rows.append({"name": name, "value": None if val is None else float(val), "unit": unit, "pct": pct, "since": since,
                     "chg3m": None if chg3 is None else float(chg3), "rising": None if rising is None else bool(rising),
                     "flag": bool(flag), "tip": tip})
    for sid, name, unit, tip in (("BAMLH0A0HYM2", "High-yield spread", "pt", "extra yield of junk bonds: higher = more credit stress"),
                                 ("DGS10", "10Y Treasury yield", "%", "higher = tighter money for stocks and housing"),
                                 ("DCOILWTICO", "WTI crude", "$", "higher = inflation pressure"),
                                 ("DFF", "Fed funds", "%", "the Fed's policy rate")):
        try:
            x = _fred(sid, d)
        except Exception:
            continue
        if len(x) < 100:
            continue
        old = x[x.index <= x.index[-1] - pd.Timedelta(days=91)]
        c3 = None if not len(old) else round(x.iloc[-1] - old.iloc[-1], 2)
        if sid == "DCOILWTICO" and c3 is not None:
            c3 = round((x.iloc[-1] / old.iloc[-1] - 1) * 100, 1)
        pc = _pct(x, x.iloc[-1])
        add(name + f" (as of {x.index[-1].date()})", round(float(x.iloc[-1]), 2), unit, pc, x.index[0].year, c3,
            c3 is not None and c3 > 0, sid != "DFF" and pc is not None and pc >= 80 and (c3 or 0) > 0
            or (sid == "DFF" and (c3 or 0) >= 0.1), tip)
    if "^VIX" in e:
        v = e["^VIX"]
        c3 = round(v.iloc[-1] - v.iloc[-64], 1) if len(v) > 64 else None
        pc = _pct(v, v.iloc[-1])
        add("VIX", round(float(v.iloc[-1]), 2), "", pc, e.index[0].year, c3, (c3 or 0) > 0, v.iloc[-1] >= 20,
            "expected volatility of the S&P 500: above 20 = stress, above 30 = fear")
    if "SPY" in e:
        s = e["SPY"]
        dd = (s.iloc[-1] / s.iloc[-252:].max() - 1) * 100
        add("SPY from its 12M high", round(dd, 1), "%", None, None, None, None, dd <= -10, "how deep the decline is")
    if {"RSP", "SPY"} <= set(e.columns):
        m1 = e.pct_change(21) * 100
        gap = (m1["RSP"] - m1["SPY"]).dropna()
        pc = _pct(gap.abs(), abs(gap.iloc[-1]))
        add("Equal-weight minus cap-weight S&P, 1M", round(gap.iloc[-1], 1), "pt", pc, e.index[0].year, None, None,
            pc is not None and pc >= 95, "large gap = the biggest companies move apart from the rest (concentration)")
    br = _breadth(d)
    if br:
        now, ago = br[200]
        add("Stocks above their 200-day average", now, "%", None, None, now - ago, now > ago, now < 40,
            f"breadth: below 40% = most stocks in a downtrend (a month ago {ago}%)")
        n50, a50 = br[50]
        add("Stocks above their 50-day average", n50, "%", None, None, n50 - a50, n50 > a50, n50 < 30,
            f"short-term breadth (a month ago {a50}%)")
    lines = []
    for r in rows:
        u = r["unit"]
        val = f"{'$' if u == '$' else ''}{r['value']:g}{'%' if u == '%' else (' pt' if u == 'pt' else '')}"
        bits = [val]
        if r["pct"] is not None:
            bits.append(f"{'wider' if r['name'].startswith('Equal') else 'higher'} than on {r['pct']}% of days since {r['since']}")
        if r["chg3m"] is not None:
            bits.append(f"{r['chg3m']:+g}{'%' if 'crude' in r['name'] else (' pt' if u in ('pt', '%') else '')} in 3 months"
                        if "average" not in r["name"] else f"{r['chg3m']:+g} pt in 1 month")
        lines.append(f"- {r['name']}: " + ", ".join(bits) + (" - FLAG" if r["flag"] else ""))
    return {"rows": rows, "lines": lines}


# ─────────────────────────── cosa e' successo dopo casi simili ───────────────────────────
H = {"1W": 5, "1M": 21, "3M": 63}


def _episodes(mask: pd.Series, gap: int = 15) -> list:
    """Date in cui la condizione SCATTA, a distanza di almeno `gap` sedute (niente doppioni dello stesso episodio)."""
    out, last = [], None
    idx = list(mask.index)
    for i, (d, v) in enumerate(mask.items()):
        if v and (last is None or i - last > gap):
            out.append(d)
        if v:
            last = i
    return out


def _fwd(s: pd.Series, dates: list) -> dict:
    res = {}
    for lbl, k in H.items():
        r = []
        for d in dates:
            i = s.index.get_loc(d)
            if i + k < len(s):
                r.append((s.iloc[i + k] / s.iloc[i] - 1) * 100)
        if r:
            res[lbl] = {"n": len(r), "median": round(float(np.median(r)), 1), "pos": round(float(np.mean(np.array(r) > 0)) * 100)}
    return res


def analogs(asof: str, e: pd.DataFrame = None) -> dict:
    """Situazioni simili a oggi che sono SCATTATE oggi o di recente, e cosa ha fatto il mercato dopo. Ritorna
    {items: [{what, ticker, dates, fwd}], lines: [...]} (lista vuota nei giorni normali)."""
    e = _etf_prices() if e is None else e
    d = pd.Timestamp(asof)
    e = e[e.index <= d]
    if len(e) < 300 or e.index[-1] != d:
        return {"items": [], "lines": []}
    since = e.index[0].year
    items = []
    spy = e["SPY"]
    r1 = spy.pct_change() * 100
    past = lambda m: m & (m.index < d)
    if abs(r1.iloc[-1]) >= 3:
        sg = 1 if r1.iloc[-1] > 0 else -1
        m = (r1 * sg >= 3)
        items.append({"what": f"SPY sessions of {'+' if sg > 0 else '-'}3% or more", "ticker": "SPY",
                      "dates": _episodes(past(m), 3)})
    if "^VIX" in e:
        v = e["^VIX"]
        j = v.pct_change() * 100
        if j.iloc[-1] >= 50:
            items.append({"what": "VIX jumps of +50% or more in one session", "ticker": "SPY", "dates": _episodes(past(j >= 50), 5)})
        elif v.iloc[-1] >= 30 and (v.iloc[-6:-1] < 30).any():
            items.append({"what": "VIX closing above 30", "ticker": "SPY", "dates": _episodes(past(v >= 30), 21)})
    m1 = e.pct_change(21) * 100
    for t in ["SPY", "QQQ", "IWM", "SMH", "XLK", "XLE", "XLV", "XLF", "XLI", "XLY", "XLP", "XLU", "XLB", "XLRE", "XLC"]:
        if t not in m1:
            continue
        x = m1[t].dropna()
        lo = x.quantile(0.03)
        if x.iloc[-1] <= lo:
            items.append({"what": f"{t} down {abs(lo):.0f}% or more in a month (its worst 3% of months)", "ticker": t,
                          "dates": _episodes(past(x <= lo), 21)})
    dd = spy / spy.rolling(252, min_periods=60).max() - 1
    if dd.iloc[-1] <= -0.10:
        items.append({"what": "SPY 10% or more below its 12M high", "ticker": "SPY", "dates": _episodes(past(dd <= -0.10), 21)})
    lines = []
    for it in items:
        it["fwd"] = _fwd(e[it["ticker"]], it["dates"])
        it["dates"] = [str(x.date()) for x in it["dates"]]
        if not it["fwd"]:
            lines.append(f"- {it['what']}: no past case since {since}")
            continue
        n = max(v["n"] for v in it["fwd"].values())
        few = " (VERY FEW CASES)" if n < 5 else ""
        lines.append(f"- After {it['what']} (n={n} since {since}{few}): {it['ticker']} "
                     + ", ".join(f"{h} later median {v['median']:+g}% ({v['pos']}% of cases up)" for h, v in it["fwd"].items()))
    return {"items": items, "lines": lines}


# ─────────────────────────── fase del mercato ───────────────────────────
def phase(asof: str, e: pd.DataFrame = None) -> dict:
    """Fase con regole fisse: distanza di SPY dal massimo a 12 mesi e dalla media a 200 sedute; chi guida (QQQ contro
    l'S&P equal-weight); ampiezza; VIX. {label, lines}."""
    e = _etf_prices() if e is None else e
    d = pd.Timestamp(asof)
    e = e[e.index <= d]
    s = e["SPY"]
    hi = lambda t: (e[t].iloc[-1] / e[t].iloc[-252:].max() - 1) * 100
    dd = hi("SPY")
    m200 = (s.iloc[-1] / s.iloc[-200:].mean() - 1) * 100
    m50 = (s.iloc[-1] / s.iloc[-50:].mean() - 1) * 100
    if dd <= -20:
        label = "Bear market"
    elif dd <= -10:
        label = "Correction"
    elif dd <= -5:
        label = "Pullback" + (" below the 200-day average" if m200 < 0 else " in an uptrend")
    else:
        label = "Uptrend" if m50 > 0 else "Uptrend, short-term dip"
    lines = [f"SPY {dd:.1f}% from its 12M high, {m50:+.1f}% vs its 50-day average, {m200:+.1f}% vs its 200-day"]
    lead = None
    if {"QQQ", "RSP"} <= set(e.columns):
        q, r = hi("QQQ"), hi("RSP")
        lines.append(f"Nasdaq 100 (QQQ) {q:.1f}% from its high, equal-weight S&P (RSP) {r:.1f}%")
        if q - r <= -5:
            lead = "led by tech and the largest companies"
        elif q - r >= 5:
            lead = "broad, the largest companies hold up better"
    if "SMH" in e:
        lines.append(f"Semiconductors (SMH) {hi('SMH'):.1f}% from their high")
    br = _breadth(d)
    if br:
        lines.append(f"{br[50][0]}% of S&P stocks above their 50-day average (a month ago {br[50][1]}%), "
                     f"{br[200][0]}% above their 200-day (a month ago {br[200][1]}%)")
        if lead is None and br[50][0] < 30:
            lead = "broad: most stocks are falling"
    if "^VIX" in e:
        v = e["^VIX"].iloc[-1]
        mood = "calm" if v < 15 else "normal" if v < 20 else "stress" if v < 30 else "fear"
        lines.append(f"VIX {v:.1f}: {mood}")
    return {"label": label + (f", {lead}" if lead else ""), "lines": lines}


# ─────────────────────────── settori ───────────────────────────
def sectors_line(snap: dict) -> dict:
    rows = next((g["rows"] for g in snap.get("etf") or [] if g["group"] == "SECTORS"), [])
    rows = [r for r in rows if None not in (r.get("d1"), r.get("m1"))]
    if len(rows) < 5:
        return {"lines": [], "verdict": None}
    f = lambda r, k: f"{r['ticker']} {r[k]:+g}%"
    d = sorted(rows, key=lambda r: -r["d1"])
    m = sorted(rows, key=lambda r: -r["m1"])
    # Spearman = correlazione sulle posizioni in classifica (rank). Non method="spearman": in pandas vuole scipy,
    # che su GitHub Actions non c'e' (09/11: il brief falliva con ModuleNotFoundError)
    rc = pd.Series([r["d1"] for r in rows]).rank().corr(pd.Series([r["m1"] for r in rows]).rank())
    verdict = ("the session CONFIRMED the month's leaders" if rc >= 0.4 else
               "the session REVERSED the month: last month's laggards led" if rc <= -0.4 else "the session was mixed vs the month")
    lines = [f"Session: best {', '.join(f(r, 'd1') for r in d[:3])}; worst {', '.join(f(r, 'd1') for r in d[-3:][::-1])}",
             f"Month: leaders {', '.join(f(r, 'm1') for r in m[:3])}; laggards {', '.join(f(r, 'm1') for r in m[-3:][::-1])}",
             verdict[0].upper() + verdict[1:]]
    return {"lines": lines, "verdict": verdict, "corr": round(float(rc), 2)}


# ─────────────────────────── big moves ───────────────────────────
ITEMS = {"2.02": "results", "1.01": "agreement", "2.01": "acquisition/sale", "2.05": "restructuring",
         "2.06": "impairment", "1.03": "bankruptcy", "5.02": "management change", "8.01": "company announcement",
         "7.01": "investor update", "3.02": "share issue", "2.03": "new debt"}
# voci che spiegano da sole un movimento forte; le altre (annunci, aggiornamenti, cambi nel consiglio) solo se lo score
# dell'8-K va nella stessa direzione del titolo (5/11: FIX -11.6% con un buyback approvato, HPE -11.8% con un 7.01:
# erano caduti col settore, non per l'8-K)
STRONG = {"2.02", "1.01", "2.01", "2.05", "2.06", "1.03"}
_GENERIC = {"the", "inc", "corp", "co", "company", "group", "holdings", "international", "american", "first", "general",
            "united", "global", "national"}


def _namer(name: str, tk: str):
    """il titolo della notizia parla DI QUESTA societa'? prima parola significativa del nome, oppure "(TK)" o "TK stock /
    shares". Il ticker da solo no: "Jyoti CNC Automation" non e' Centene (CNC), "APP Group" non e' AppLovin."""
    w = [x for x in re.split(r"[^a-z0-9]+", str(name).lower()) if x and x not in _GENERIC and len(x) >= 3]
    k = w[0] if w else None
    pat = re.compile(r"\(" + re.escape(tk) + r"\)|(?<![A-Za-z0-9])" + re.escape(tk) + r" (stock|shares)")
    return lambda t: bool(t) and (bool(k and re.search(rf"(?<![a-z0-9]){re.escape(k)}", t.lower())) or bool(pat.search(t)))


def big_moves(snap: dict, n_side: int = 8, min_move: float = 5.0) -> dict:
    """I titoli dell'S&P che si sono mossi di piu' nella seduta, divisi in:
      own      mossi da una notizia PROPRIA: un 8-K depositato nella finestra della seduta (risultati, accordi...),
               con lo score dell'8-K se c'e'
      market   senza 8-K proprio: si sono mossi col mercato o col settore; tra i ribassi, 'good_results' = l'ultimo
               8-K valutato prima della seduta era promosso (risultati buoni appena prima, caduti senza colpa propria)
    Il 5/11 i 15 caduti col settore con un 8-K promosso hanno fatto +4.9% il giorno dopo contro +1.8% degli altri:
    un solo giorno, e' un candidato da seguire, non una regola."""
    asof = snap.get("market_asof")
    d = pd.Timestamp(asof)
    try:
        p = pd.read_csv(data("prices_daily.csv"), index_col=0, parse_dates=True).sort_index()
    except Exception:
        return {}
    p = p[p.index <= d]
    if len(p) < 2 or p.index[-1] != d:
        return {}
    cons = pd.read_csv(data("sp500_constituents.csv"))
    cons["ticker"] = cons["Symbol"].str.replace(".", "-", regex=False)
    name = dict(zip(cons["ticker"], cons["Security"]))
    sector = dict(zip(cons["ticker"], cons["GICS Sector"]))
    r = ((p.iloc[-1] / p.iloc[-2] - 1) * 100)
    r = r[[t for t in r.index if t in name]].dropna()
    sect_etf = {x.get("name"): x for g in snap.get("etf") or [] if g["group"] == "SECTORS" for x in g["rows"]}
    start, end = session_window(asof)
    # 8-K della finestra
    try:
        fl = pd.read_csv(data("filings_edgar.csv"))
        fl = fl[fl["form"].astype(str).str.startswith("8-K")]
        fl["acc"] = pd.to_datetime(fl["accepted"], utc=True, errors="coerce")
        fl = fl[(fl["acc"] > start) & (fl["acc"] <= end)]
    except Exception:
        fl = pd.DataFrame(columns=["ticker", "items", "accession"])
    try:
        rs = pd.read_csv(data("release_scores.csv"))
    except Exception:
        rs = pd.DataFrame(columns=["day", "ticker", "score", "passes", "key_event", "accessions"])
    acc_score = {}
    for _, x in rs.iterrows():
        for a in str(x.get("accessions") or "").split(","):
            if a:
                acc_score[a.strip()] = x
    news = snap.get("news") or []

    def headline(tk):
        is_it = _namer(name.get(tk), tk)
        for n in sorted(news, key=lambda n: n.get("published") or "", reverse=True):
            if n.get("category") == "filing" or not n.get("published"):
                continue
            if pd.Timestamp(n["published"]) < start:
                continue
            if (n.get("ticker") == tk or tk in str(n.get("extra") or "").split(",")) and is_it(n.get("title")):
                return {"title": n["title"][:140], "url": n.get("url"), "publisher": n.get("publisher")}
        return None

    def own(tk, move):
        x = fl[fl["ticker"] == tk]
        if not len(x):
            return None
        codes = {i.strip() for s in x["items"].astype(str) for i in s.split(",") if i.strip() in ITEMS}
        items = [c for c in ITEMS if c in codes]          # in ordine di importanza: risultati per primi
        if not items:
            return None
        sc = None
        for a in x["accession"]:
            if a in acc_score:
                y = acc_score[a]
                sc = {"score": None if pd.isna(y["score"]) else float(y["score"]), "passes": bool(y["passes"]),
                      "key": None if pd.isna(y.get("key_event")) else str(y["key_event"])[:160]}
                break
        if not codes & STRONG:
            s_ = (sc or {}).get("score")
            if s_ is None or s_ == 0 or (s_ > 0) != (move > 0):
                return None
        return {"items": [ITEMS[i] for i in items], "score": sc}

    def prev_results(tk):
        """ultimo 8-K valutato PRIMA della seduta (nei 35 giorni prima)"""
        x = rs[(rs["ticker"] == tk) & (pd.to_datetime(rs["day"]) < d) & (pd.to_datetime(rs["day"]) >= d - pd.Timedelta(days=35))]
        x = x[x["score"].notna()]
        if not len(x):
            return None
        y = x.sort_values("day").iloc[-1]
        return {"day": y["day"], "score": float(y["score"]), "passes": bool(y["passes"])}

    out = {"own_down": [], "own_up": [], "market_down": [], "market_up": [], "n_down": int((r <= -min_move).sum()),
           "n_up": int((r >= min_move).sum()), "n": int(len(r)), "avg": round(float(r.mean()), 2),
           "n_pos": int((r > 0).sum())}
    seen_names = set()
    for side, sel in (("down", r[r <= -min_move].sort_values()), ("up", r[r >= min_move].sort_values(ascending=False))):
        for tk, v in sel.items():
            nm = re.sub(r"\s*\(class [a-z]\)|\s+class [a-z]$", "", str(name.get(tk)), flags=re.I)
            if nm in seen_names:                   # NWS/NWSA, GOOG/GOOGL, FOX/FOXA: una sola riga
                continue
            seen_names.add(nm)
            se = sect_etf.get(sector.get(tk)) or {}
            row = {"ticker": tk, "name": name.get(tk), "sector": sector.get(tk), "d1": round(float(v), 1),
                   "sector_etf": se.get("ticker"), "sector_d1": se.get("d1")}
            o = own(tk, v)
            if o:
                row["own"] = o
                key = f"own_{side}"
            else:
                key = f"market_{side}"
                if side == "down":
                    pr = prev_results(tk)
                    if pr:
                        row["prev"] = pr
                    sd = se.get("d1")
                    # candidato = caduto INSIEME al settore (settore giu' di almeno 1.5%) con risultati buoni appena prima.
                    # Settore fermo e titolo giu' senza 8-K proprio = causa ignota, non un candidato (6/11: DXCM, CNC)
                    row["with_sector"] = sd is not None and sd <= -1.5
                    row["good_results"] = bool(pr and pr["passes"] and pr["score"] >= 1 and row["with_sector"])
            if len(out[key]) >= n_side:
                continue
            row["headline"] = headline(tk)
            out[key].append(row)
    return out


def fmt_movers(bm: dict) -> str:
    if not bm:
        return "-"
    f = lambda x: f"{x['ticker']} {x['d1']:+g}%"
    out = [f"- S&P 500 stocks: average {bm['avg']:+g}%, {bm['n_pos']} of {bm['n']} up; {bm['n_down']} fell 5% or more, "
           f"{bm['n_up']} rose 5% or more"]
    for k, lbl in (("own_down", "fell on their OWN news (8-K in the session)"), ("own_up", "rose on their OWN news (8-K in the session)"),
                   ("market_down", "fell with NO filing of their own"), ("market_up", "rose with NO filing of their own")):
        if bm.get(k):
            out.append(f"- {lbl}: " + ", ".join(f(x) + (f" [{x['sector']}]" if k.startswith("market") else
                                                        f" [{'/'.join(x['own']['items'])}]") for x in bm[k][:6]))
    return "\n".join(out)
