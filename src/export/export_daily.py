"""
export_daily.py — Fotografia GIORNALIERA del contesto raccolto, per la pagina NEWS (web/news.html).

Stessa struttura del brief futuro: MACRO / ETF / NEWS / PORTFOLIOS (+ uno spazio BRIEF che oggi e'
vuoto e che riempira' l'LLM). Per ora mostra SOLO i dati raccolti, senza interpretazione: serve a
vedere ogni giorno cosa entra nel contesto (e a controllarne la qualita') prima di darlo a un LLM.

  MACRO       le 16 serie FRED: ultimo valore, variazione a 1 mese e 1 anno, mini-serie di 1 anno.
              Le serie-indice (CPI, produzione industriale) sono mostrate come variazione ANNUA (%).
  ETF         rendimenti 1g / 1 settimana / 1 mese / 3 mesi / da inizio anno / 12 mesi, per gruppo.
  NEWS        SOLO le notizie VISTE PER LA PRIMA VOLTA in questo giorno (collected_at): i file news
              sono in aggiunta senza doppioni, quindi ogni notizia compare in un solo giorno.
              Per i titoli: in quali portafogli sono, se sono big mover, se hanno appena riportato.
  PORTFOLIOS  rendimento della seduta e della settimana di ogni portafoglio, vs SPY.

UNA PAGINA PER SEDUTA (25/11/2026, deciso con l'utente): web/daily/YYYY-MM-DD.json con YYYY-MM-DD = il giorno DOPO
la seduta (la seduta di lunedi' -> pagina di martedi', venerdi' -> sabato: e' il giorno del giro delle 01:15 UTC)
+ web/daily/index.json con l'elenco. Il giro del LUNEDI' racconta ancora venerdi': non crea una pagina, AGGIORNA
quella del sabato (notizie del weekend, voti degli 8-K del venerdi' sera), senza un altro brief. Prima ogni giro
faceva la sua pagina e il lunedi' ripeteva il sabato (stessi DAILY RETURNS, ETF, macro).
SEDUTE SALTATE: se dei giri non sono andati in porto (21-24/11), le pagine mancanti si RICOSTRUISCONO alla data
della seduta: ETF e macro tagliati a quel giorno, portafogli dalla loro storia a quella seduta, le notizie non
ancora in nessuna pagina assegnate per data di pubblicazione (la prima pagina rifatta che la copre). Le pagine gia'
pubblicate non si toccano (sono l'archivio). I voti 8-K restano sulla pagina del giro che li ha calcolati.

Uso:  python -m src.export.export_daily
"""
import datetime as dt
import glob
import json
import os

import numpy as np
import pandas as pd

from src.paths import data, ROOT_DIR
from src.export.export_portfolio import HIDDEN      # portafogli calcolati ma non pubblicati (BIG MOVERS)
from src.brief.release_score import filing_items     # tipo di filing (item 8-K) del voto, per la pagina
from src.collect import context_collector as cc

OUT_DIR = os.path.join(ROOT_DIR, "web", "daily")
BRIEF_DIR = data("briefs")             # brief LLM futuri: data/briefs/YYYY-MM-DD.json (se c'e', si mostra)

# serie FRED: gruppo, etichetta, unita', modo (level = valore com'e' | yoy = var. annua dell'indice |
# mom_k = variazione mensile in migliaia, per gli occupati)
MACRO = [
    ("RATES", "DFF", "Fed funds", "%", "level"),
    ("RATES", "DGS2", "Treasury 2Y", "%", "level"),
    ("RATES", "DGS10", "Treasury 10Y", "%", "level"),
    ("RATES", "T10Y2Y", "Curve 10Y-2Y", "pt", "level"),
    ("INFLATION", "CPIAUCSL", "CPI (YoY)", "%", "yoy"),
    ("INFLATION", "CPILFESL", "Core CPI (YoY)", "%", "yoy"),
    ("INFLATION", "T10YIE", "Breakeven 10Y", "%", "level"),
    ("LABOR", "UNRATE", "Unemployment", "%", "level"),
    ("LABOR", "PAYEMS", "Payrolls (monthly chg)", "k", "mom_k"),
    ("LABOR", "ICSA", "Jobless claims", "k", "level_k"),
    ("RISK", "BAMLH0A0HYM2", "High-yield spread", "pt", "level"),
    ("RISK", "VIXCLS", "VIX", "", "level"),
    ("DOLLAR & OIL", "DTWEXBGS", "Dollar (broad)", "", "level"),
    ("DOLLAR & OIL", "DCOILWTICO", "WTI crude", "$", "level"),
    ("ACTIVITY", "INDPRO", "Industrial production (YoY)", "%", "yoy"),
    ("ACTIVITY", "UMCSENT", "Consumer sentiment", "", "level"),
]

ETF_GROUPS = [
    ("INDICES", ["SPY", "QQQ", "IWM", "DIA", "RSP", "SMH"]),
    ("SECTORS", list(cc.SECTOR_ETF.values())),
    ("BONDS", ["SHY", "IEF", "TLT", "LQD", "HYG"]),
    ("COMMODITIES & FX", ["GLD", "SLV", "USO", "UUP"]),
    ("INTERNATIONAL", ["EFA", "EEM", "FXI"]),
    ("VOLATILITY", ["^VIX"]),
]
ETF_WIN = {"d1": 1, "w1": 5, "m1": 21, "m3": 63, "y1": 252}

# categoria di ogni portafoglio: stessa suddivisione dei GROUPS di web/portfolio.html
PF_CAT = {"smartmoney": "SMART MONEY", "smartdip": "SMART MONEY", "smartdef": "SMART MONEY", "smartevent": "SMART MONEY",
          "core": "BALANCED", "balanced_dip": "BALANCED",
          "minvar": "DEFENSIVE", "quality": "DEFENSIVE", "longterm": "LONG TERM", "longterm_all": "LONG TERM", "contrarian": "DEFENSIVE",
          "contrarian_aggr": "MOMENTUM", "momdrop": "MOMENTUM", "aggressive": "MOMENTUM", "regime": "SECTOR", "regime_dip": "SECTOR", "sectoretf": "SECTOR", "etfrebound": "SECTOR", "sectorrebound": "SECTOR", "sectorreboundlr": "SECTOR", "cyberrebound": "THEMATIC", "sectorreboundclaude": "CLAUDE", "momentumpullbackclaude": "CLAUDE", "qualityclaude": "CLAUDE", "postearningclaude": "CLAUDE", "regimeclaude": "CLAUDE", "regimedipclaude": "CLAUDE", "aieventsclaude": "CLAUDE", "aggressiveclaude": "CLAUDE", "contrarianclaude": "CLAUDE", "claudeblend": "BLENDED", "etoroplan": "BLENDED", "best4": "BLENDED", "multimom": "MOMENTUM", "trendfollow": "DEFENSIVE",
          "bigmovers": "LIVE EVENTS AI", "postearning": "LIVE EVENTS AI", "ainews": "LIVE EVENTS AI",
          "aireported": "LIVE EVENTS AI", "aievents": "LIVE EVENTS AI", "aimovers": "LIVE EVENTS AI"}
# DAILY NEWS (25/12, richiesta dell'utente): i singoli portafogli CLAUDE restano fuori dalla pagina (tabella dei portafogli e
# "detenuto da" dei titoli); c'e' solo il loro blend CLAUDE, fra i BLENDED
CLAUDE_ONLY = {pid for pid, cat in PF_CAT.items() if cat == "CLAUDE"}

# item degli 8-K: cosa annuncia il deposito (i piu' frequenti)
ITEM_8K = {"1.01": "material agreement", "1.02": "agreement terminated", "2.01": "acquisition/disposal",
           "2.02": "results", "2.03": "new debt", "2.05": "restructuring", "2.06": "impairment",
           "3.01": "delisting notice", "5.02": "executive change", "5.03": "bylaws change",
           "5.07": "shareholder vote", "7.01": "Reg FD disclosure", "8.01": "other event",
           "9.01": "exhibits"}


def _r(v, n=2):
    return None if v is None or pd.isna(v) else round(float(v), n)


def _macro(asof=None) -> list:
    m = pd.read_csv(data("macro_fred.csv"), parse_dates=["date"])
    if asof is not None:                       # pagina ricostruita: i valori noti a quella seduta
        m = m[m["date"] <= pd.Timestamp(asof)]
    out = []
    for group, sid, label, unit, mode in MACRO:
        s = m[m["series"] == sid].set_index("date")["value"].dropna().sort_index()
        if not len(s):
            continue
        if mode == "yoy":                      # indice mensile -> variazione su 12 mesi
            s = (s / s.shift(12) - 1) * 100
        elif mode == "mom_k":                  # occupati (migliaia) -> nuovi posti nel mese
            s = s.diff()
        elif mode == "level_k":                # richieste di sussidio in migliaia
            s = s / 1000
        s = s.dropna()
        last_d = s.index[-1]

        def ago(days):
            p = s[s.index <= last_d - pd.Timedelta(days=days)]
            return float(s.iloc[-1] - p.iloc[-1]) if len(p) else None
        yr = s[s.index > last_d - pd.Timedelta(days=366)]
        if len(yr) > 60:                       # serie giornaliere: un punto a settimana basta per la sparkline
            yr = yr.resample("W").last().dropna()
        monthly = len(s) > 1 and (s.index[-1] - s.index[-2]).days > 20
        out.append({"group": group, "id": sid, "label": label, "unit": unit,
                    "value": _r(s.iloc[-1]), "date": last_d.strftime("%Y-%m-%d"), "monthly": monthly,
                    "chg_1m": _r(ago(30)), "chg_3m": _r(ago(91)), "chg_1y": _r(ago(365)),
                    "spark": [_r(v) for v in yr.values]})
    return out


def _etf(asof=None) -> tuple:
    px = pd.read_csv(data("etf_prices.csv"), index_col=0, parse_dates=True).sort_index()
    if asof is not None:
        px = px[px.index <= pd.Timestamp(asof)]
    if "SPY" in px.columns:                  # seduta = ultimo giorno con il prezzo di SPY (il VIX c'e' anche pre-apertura)
        px = px[px.index <= px["SPY"].dropna().index.max()]
    asof = px.index[-1]
    ytd0 = px[px.index < pd.Timestamp(asof.year, 1, 1)]
    groups = []
    for g, tks in ETF_GROUPS:
        rows = []
        for tk in tks:
            if tk not in px.columns:
                continue
            s = px[tk].dropna()
            if not len(s):
                continue
            last = float(s.iloc[-1])
            row = {"ticker": tk, "price": _r(last)}
            for k, n in ETF_WIN.items():
                row[k] = _r((last / float(s.iloc[-1 - n]) - 1) * 100, 1) if len(s) > n else None
            b = ytd0[tk].dropna() if tk in ytd0 else pd.Series(dtype=float)
            row["ytd"] = _r((last / float(b.iloc[-1]) - 1) * 100, 1) if len(b) else None
            hi = float(s.iloc[-252:].max())
            row["from_high"] = _r((last / hi - 1) * 100, 1)     # distanza dal massimo a 12 mesi
            if g == "SECTORS":
                row["name"] = {v: k for k, v in cc.SECTOR_ETF.items()}[tk]
            rows.append(row)
        groups.append({"group": g, "rows": rows})
    return asof.strftime("%Y-%m-%d"), groups


def _held_by(asof=None) -> dict:
    """{ticker: [id portafoglio...]} dei titoli detenuti oggi (asof: alla chiusura di quella seduta, dalla storia)."""
    out = {}
    for p in glob.glob(data("portfolio_state_*.json")):
        pid = os.path.basename(p)[len("portfolio_state_"):-5]
        if pid in HIDDEN or pid in CLAUDE_ONLY or pid.startswith("zz_"):    # non pubblicati / prove / singoli CLAUDE
            continue
        try:
            st = json.load(open(p))
            if asof is None:
                tks = list(st.get("positions", {}))
            else:
                h = [x for x in st.get("history", []) if str(x.get("date", ""))[:10] <= asof]
                tks = [x["ticker"] for x in h[-1].get("holdings", [])] if h else []
            for tk in tks:
                out.setdefault(tk, []).append(pid)
        except Exception:
            pass
    return out


def _news_key(n) -> str:
    """Chiave di una notizia: il titolo; per gli 8-K url|ticker (il titolo e' sempre '8-K - SOCIETA'')."""
    if n.get("source") == "edgar":
        return f"{n.get('url')}|{n.get('ticker')}"
    return str(n.get("title")).lower().strip()


def _news_split(pages: list, frozen: list) -> dict:
    """{giorno pagina: DataFrame notizie} per le pagine da (ri)fare. Una notizia va in UNA sola pagina: si
    prendono quelle che non sono in nessuna pagina pubblicata e non da rifare (`frozen`), e ognuna va nella PRIMA
    pagina da fare con il giorno DOPO la sua pubblicazione (pagina = giorno dopo la seduta); le piu' recenti
    finiscono nell'ultima. Giro normale: una sola pagina, tutte le notizie nuove li'."""
    files = sorted(glob.glob(os.path.join(cc.NEWS_DIR, "news_*.csv")))
    if not files or not pages:
        return {p: pd.DataFrame() for p in pages}
    d = pd.concat([pd.read_csv(f) for f in files], ignore_index=True)
    # stessa notizia da due ricerche (stesso titolo): una sola volta. Non gli 8-K: il titolo e' sempre
    # "8-K - SOCIETA'", e due depositi diversi della stessa societa' sono due fatti.
    d["_t"] = d["title"].astype(str).str.lower().str.strip()
    d.loc[d["source"] == "edgar", "_t"] = d["url"].astype(str) + "|" + d["ticker"].astype(str)
    prima = [f for f in frozen if f < min(pages)]
    # le notizie raccolte PRIMA dell'ultima pagina pubblicata stanno gia' li' (o erano doppioni scartati).
    # >= e non > (02/12): un giro la SERA della seduta (cron di GitHub in ritardo, 22:38 UTC del 1/12) fa la pagina del
    # giorno dopo con lo stesso giorno UTC dell'ultima pubblicata: con > le notizie di quel giorno sparivano tutte (pagina
    # del 2/12 con 0 notizie, brief vuoto). Quelle gia' nella pagina pubblicata le toglie comunque `seen` qui sotto.
    if prima:
        d = d[d["collected_at"].astype(str).str[:10] >= max(prima)]
    seen = set()
    for f in frozen:
        try:
            seen |= {_news_key(n) for n in json.load(open(os.path.join(OUT_DIR, f"{f}.json"), encoding="utf-8"))["news"]}
        except Exception:
            pass
    d = d[~d["_t"].isin(seen)].copy()
    d = d.sort_values("published", ascending=False).drop_duplicates("_t")
    pub = pd.to_datetime(d["published"], errors="coerce", utc=True).dt.strftime("%Y-%m-%d")
    key = pub.fillna(d["collected_at"].astype(str).str[:10])
    ps = sorted(pages)
    tutte = sorted(set(ps) | set(frozen))

    # pagina = giorno DOPO la seduta: una notizia del 24 va nella pagina del 25 (seduta del 24), una della
    # domenica in quella del martedi' (seduta di lunedi'). Se quella pagina e' gia' pubblicata (archivio, non si
    # tocca), la notizia resta nella pagina da rifare piu' vicina PRIMA (dove di solito era gia')
    def dove(k):
        ideale = next((p for p in tutte if p > k), None)
        if ideale is None or ideale in ps:
            return ideale or ps[-1]
        prima = [p for p in ps if p < ideale]
        return prima[-1] if prima else next(p for p in ps if p > ideale)
    d["_page"] = [dove(k) for k in key]
    return {p: d[d["_page"] == p].drop(columns=["_page"]) for p in ps}


def _news(d: pd.DataFrame) -> list:
    if d is None or not len(d):
        return []
    out = []
    for r in d.itertuples():
        extra = None if pd.isna(r.extra) else str(r.extra)
        items = extra if r.source == "edgar" else None     # codici originali (2.02...) per i ruoli
        if r.source == "edgar" and extra:      # item 8-K -> descrizione leggibile (gli exhibit 9.01 no)
            extra = ", ".join(ITEM_8K.get(i, i) for i in extra.split(",") if i != "9.01") or None
        out.append({"published": None if pd.isna(r.published) else r.published,
                    "source": r.source, "category": r.category,
                    "sector": None if pd.isna(r.sector) else r.sector,
                    "ticker": None if pd.isna(r.ticker) else r.ticker,
                    "title": r.title, "publisher": None if pd.isna(r.publisher) else r.publisher,
                    "url": None if pd.isna(r.url) else r.url, "extra": extra, "items": items})
    return out


def _portfolios(asof=None) -> list:
    sector_of = dict(zip(cc._constituents()["ticker"], cc._constituents()["GICS Sector"]))
    try:
        pf = json.load(open(os.path.join(ROOT_DIR, "web", "portfolios.json"), encoding="utf-8"))["portfolios"]
    except Exception:
        return []
    out = []
    for p in pf:
        if p["id"] in CLAUDE_ONLY:
            continue
        try:
            h = json.load(open(data(f"portfolio_state_{p['id']}.json")))["history"]
        except Exception:
            continue
        live = p.get("live") or []
        if asof is not None:                   # pagina ricostruita: curve e posizioni a quella seduta
            live = [x for x in live if str(x.get("date", ""))[:10] <= asof]
            h = [x for x in h if str(x.get("date", ""))[:10] <= asof]
        if len(h) < 2 or not live:        # live parte dal giorno di attivazione: basta una seduta
            continue
        # curva del CONTO (il KPI del sito, src.portfolio.account) e SPY dall'attivazione, da portfolios.json
        ix = [x.get("port") for x in live]
        bn = [x.get("bench") for x in live]

        def ret(a, n):
            return _r((a[-1] / a[-1 - n] - 1) * 100, 2) if len(a) > n and a[-1 - n] and a[-1] else None
        # esposizione per SETTORE delle posizioni aperte (peso sul valore investito): serve a spiegare
        # il rendimento con i movimenti dei settori
        hv = [(sector_of.get(x["ticker"], "Other"), x["shares"] * x["price"]) for x in h[-1].get("holdings", [])]
        tot = sum(v for _, v in hv) or 1
        sec = {}
        for k, v in hv:
            sec[k] = sec.get(k, 0) + v / tot * 100
        out.append({"id": p["id"], "name": p["name"], "category": PF_CAT.get(p["id"], "OTHER"),
                    "date": h[-1]["date"], "d1": ret(ix, 1), "w1": ret(ix, 5), "m1": ret(ix, 21),
                    "spy_d1": ret(bn, 1), "spy_w1": ret(bn, 5), "spy_m1": ret(bn, 21),
                    "sectors": [[k, round(v)] for k, v in sorted(sec.items(), key=lambda x: -x[1])],
                    "real": (p.get("perf_live") or {}).get("real") if asof is None else None,
                    "holdings": sorted(x["ticker"] for x in (p.get("holdings", []) if asof is None
                                                             else h[-1].get("holdings", [])))})
    return out


def page_day(session) -> str:
    """Giorno della pagina di una seduta: il giorno dopo (lunedi' -> martedi', venerdi' -> sabato)."""
    return (pd.Timestamp(session) + pd.Timedelta(days=1)).strftime("%Y-%m-%d")


def _existing() -> dict:
    """{giorno pagina: seduta (market_asof)} delle pagine pubblicate."""
    out = {}
    for p in glob.glob(os.path.join(OUT_DIR, "????-??-??.json")):
        try:
            out[os.path.basename(p)[:-5]] = json.load(open(p, encoding="utf-8")).get("market_asof")
        except Exception:
            pass
    return out


def _movers(asof=None) -> list:
    if asof is None:
        return cc._mover_tickers()
    try:
        from src.rank import big_movers
        bm = big_movers.load()
        return sorted(set(bm.loc[bm["date"] == asof, "ticker"])) if len(bm) else []
    except Exception:
        return []


def build(day: str = None, news_df: pd.DataFrame = None, asof: str = None) -> dict:
    """La pagina `day`. asof = seduta di una pagina RICOSTRUITA (None: la seduta corrente, dati di adesso)."""
    market_asof, etf = _etf(asof)
    day = day or page_day(market_asof)
    if news_df is None:
        news_df = _news_split([day], [d for d in _existing() if d != day])[day]
    news = _news(news_df)
    held = _held_by(asof)
    movers = _movers(asof)
    # 8-K della giornata (codici originali): "reported" = ha depositato i RISULTATI (item 2.02), ufficiale;
    # "filing" = un 8-K rilevante (cc.FILING_ITEMS). Senza 8-K letti: riserva sul calendario delle trimestrali.
    rows = [{"source": n["source"], "ticker": n["ticker"], "published": n["published"], "extra": n.get("items")}
            for n in news if n["source"] == "edgar"]
    reported = cc.results_tickers(rows, day) if rows else cc._reported_tickers(day)
    filings = cc.filing_tickers(rows, day)
    # ruolo dei titoli che compaiono nelle notizie (perche' li stiamo seguendo)
    tks = sorted({n["ticker"] for n in news if n["ticker"]})
    roles = {tk: {"held": held.get(tk, []), "mover": tk in movers, "reported": tk in reported,
                  "filing": tk in filings} for tk in tks}
    brief = None
    bp = os.path.join(BRIEF_DIR, f"{day}.json")
    if os.path.exists(bp):
        brief = json.load(open(bp, encoding="utf-8"))
    news_scores = None                         # aspetti del giorno dai comunicati 8-K (src.brief.release_score)
    sp = data("release_scores.csv")
    if os.path.exists(sp):
        s = pd.read_csv(sp)
        s = s[s["day"] == day]
        if len(s):
            news_scores = {r.ticker: {"score": None if pd.isna(r.score) else int(r.score),
                                      "key_event": None if pd.isna(r.key_event) else r.key_event,
                                      "reason": None if pd.isna(r.reason) else r.reason,
                                      "n_headlines": int(r.n_filings),      # qui: numero di 8-K letti
                                      "items": filing_items(getattr(r, "details", None)),   # tipo di filing
                                      # metodo a aspetti (dal 29/10): voti per aspetto e regola di ingresso
                                      "method": getattr(r, "method", None) if isinstance(getattr(r, "method", None), str) else None,
                                      "aspects": json.loads(r.aspects) if isinstance(getattr(r, "aspects", None), str) else None,
                                      "passes": str(getattr(r, "passes", "")).lower() == "true"} for r in s.itertuples()}
    try:                                       # classifica dei settori per momentum 12-1 (pagina REGIME)
        m121 = json.load(open(os.path.join(ROOT_DIR, "web", "recap.json"), encoding="utf-8")).get("sector_mom121") or {}
        sector_mom = [[k, round(v, 1)] for k, v in sorted((m121.get("current") or {}).items(), key=lambda x: -x[1])]
    except Exception:
        sector_mom = []
    out = {"day": day, "generated": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
           "market_asof": market_asof, "brief": brief,
           "macro": _macro(asof), "etf": etf, "news": news, "roles": roles,
           "portfolios": _portfolios(asof), "sector_mom121": sector_mom, "news_scores": news_scores}
    if asof is not None:
        out["rebuilt"] = True                  # ricostruita dopo (giro non andato in porto): la pagina lo dice
    return out


BUILT = data("daily_built.json")               # pagine fatte da questo giro: run_daily ci fa il brief se manca


LOOKBACK = 10                                  # sedute all'indietro in cui si cercano pagine mancanti o sbagliate


def plan(existing: dict = None, sessions: list = None, today: str = None) -> tuple:
    """(pagine da fare [(giorno, seduta, ricostruita?)], pagine pubblicate da non toccare). La seduta corrente
    (ultima con il prezzo di SPY) si fa o si aggiorna (giro di recupero). Nelle ultime LOOKBACK sedute, quelle la
    cui pagina (il giorno dopo) manca o racconta un'altra seduta si ricostruiscono (pagina del 18/11 fatta a
    mercato aperto con la barra intraday: e' la pagina della seduta del 17, rifatta).
    GIRO DEL LUNEDI' (e del giorno dopo una festa), dal 21/12: la pagina della seduta (sabato) e' gia' pubblicata,
    resta com'e' e il giro fa la pagina di OGGI, con gli stessi dati della seduta (rendimenti del venerdi') e un
    brief nuovo sul weekend. Prima aggiornava la pagina del sabato (notizie aggiunte, nessuna traccia visibile)."""
    existing = _existing() if existing is None else existing
    if sessions is None:
        px = pd.read_csv(data("etf_prices.csv"), index_col=0, parse_dates=True).sort_index()
        sessions = [d.strftime("%Y-%m-%d") for d in px["SPY"].dropna().index]
    cur = sessions[-1]
    first = min((v for v in existing.values() if v), default=cur)      # niente pagine prima dell'archivio
    todo = [(page_day(s), s, True) for s in sessions[-LOOKBACK - 1:-1]
            if s >= first and existing.get(page_day(s)) != s]
    today = today or dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")
    cur_page = page_day(cur)
    if today > cur_page and existing.get(cur_page) == cur and pd.Timestamp(today).dayofweek < 5:
        cur_page = today
    todo.append((cur_page, cur, False))
    days = {t[0] for t in todo}
    return todo, sorted(d for d in existing if d not in days)


def _write(snap: dict) -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    out = os.path.join(OUT_DIR, f"{snap['day']}.json")
    # pagina che raccontava un'ALTRA seduta (fatta a mercato aperto): il suo brief non vale piu', si rifa'
    try:
        old = json.load(open(out, encoding="utf-8")).get("market_asof") if os.path.exists(out) else None
    except Exception:
        old = None
    if old and old != snap["market_asof"]:
        bp = os.path.join(BRIEF_DIR, f"{snap['day']}.json")
        if os.path.exists(bp):
            os.remove(bp)
        snap["brief"] = None
        if os.path.exists(out):
            os.remove(out)                     # 'generated' nuovo: e' un'altra pagina
    # 'generated' = quando i dati del giorno sono stati PUBBLICATI la prima volta: un nuovo export dello
    # stesso giorno (a mano, o un run ripetuto) aggiorna il contenuto ma non sposta l'orario
    # (il 28/10 un export alle 22:30 aveva fatto sembrare gli score del mattino arrivati a mercato chiuso)
    if os.path.exists(out):
        try:
            snap["generated"] = json.load(open(out, encoding="utf-8")).get("generated") or snap["generated"]
        except Exception:
            pass
    with open(out, "w", encoding="utf-8") as f:
        json.dump(snap, f, ensure_ascii=False, separators=(",", ":"))


def main():
    todo, frozen = plan()
    split = _news_split([t[0] for t in todo], frozen)
    for day, sess, rebuilt in todo:
        snap = build(day, split[day], asof=sess if rebuilt else None)
        _write(snap)
        if rebuilt:
            print(f"  [RECUPERO] pagina {day} ricostruita (seduta {sess}): {len(snap['news'])} notizie", flush=True)
    with open(BUILT, "w", encoding="utf-8") as f:
        json.dump({"days": [t[0] for t in todo]}, f)
    days = sorted((os.path.basename(p)[:-5] for p in glob.glob(os.path.join(OUT_DIR, "????-??-??.json"))),
                  reverse=True)
    with open(os.path.join(OUT_DIR, "index.json"), "w", encoding="utf-8") as f:
        json.dump({"days": days}, f)
    by = pd.Series([n["category"] for n in snap["news"]]).value_counts().to_dict()
    print(f"  daily {snap['day']}: mercato al {snap['market_asof']}, {len(snap['macro'])} serie macro, "
          f"{sum(len(g['rows']) for g in snap['etf'])} ETF, {len(snap['news'])} notizie nuove {by}, "
          f"{len(snap['portfolios'])} portafogli")


if __name__ == "__main__":
    main()
