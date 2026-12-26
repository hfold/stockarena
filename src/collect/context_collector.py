"""
context_collector.py — Raccolta giornaliera del CONTESTO di mercato: notizie, macro, geopolitica, ETF.

Serve ad ACCUMULARE dati che non si possono ricostruire a posteriori (come il ranking_history): in
futuro un LLM li leggera' insieme all'andamento dei portafogli e degli ETF per decidere i pesi entro
regole fisse. Per ora SOLO raccolta e salvataggio, nessuna decisione.

Quattro raccolte INDIPENDENTI (se una fonte fallisce le altre proseguono), tutte senza chiavi API:
  ETF    data/etf_prices.csv       chiusure adjusted di ~30 ETF (11 settori SPDR, indici, bond,
                                   materie prime, dollaro, VIX, esteri). Riscritto a ogni run.
  MACRO  data/macro_fred.csv       16 serie FRED (tassi, curva, inflazione, lavoro, credito, dollaro,
                                   petrolio, fiducia), formato lungo date/series/value. Riscritto a ogni
                                   run: FRED conserva lo storico (NB: valori RIVISTI, non point-in-time).
  NEWS   data/news/news_YYYY-MM.csv  un file per mese di PUBBLICAZIONE, solo in AGGIUNTA, senza doppioni
                                   (chiave `id`). Fonti:
           - Google News RSS: ricerche per macro, mercati, geopolitica, energia e ognuno degli 11 settori,
             solo da fonti affidabili (Reuters, Bloomberg, WSJ, FT, CNBC... + fonti di settore)
           - GDELT: geopolitica (spesso risponde 429 da reti aziendali: saltato senza errore)
           - yfinance Search: notizie dei titoli in portafoglio, dei big movers del giorno e di chi ha
             riportato nell'ultima seduta, + ETF di settore
           - EDGAR: 8-K correnti dei titoli S&P 500 (comunicati ufficiali, con gli item)

Uso:  python -m src.collect.context_collector              # tutto
      python -m src.collect.context_collector --only news  # una sola raccolta (etf|macro|news)
"""
import argparse
import datetime as dt
import glob
import hashlib
import json
import os
import re
import ssl
import time
import urllib.parse
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime

import certifi
import pandas as pd

from src.paths import data, edgar_ua

_SSL = ssl.create_default_context(cafile=certifi.where())
UA_EDGAR = edgar_ua()     # stesso User-Agent degli altri collettori EDGAR
UA_WEB = "Mozilla/5.0 (stock-research)"
NEWS_DIR = data("news")
NEWS_COLS = ["id", "collected_at", "published", "source", "category", "sector", "ticker",
             "title", "publisher", "url", "extra"]

# ── ETF: settore GICS -> SPDR, piu' contesto di mercato ──
SECTOR_ETF = {"Information Technology": "XLK", "Energy": "XLE", "Health Care": "XLV",
              "Financials": "XLF", "Industrials": "XLI", "Consumer Discretionary": "XLY",
              "Consumer Staples": "XLP", "Utilities": "XLU", "Materials": "XLB",
              "Real Estate": "XLRE", "Communication Services": "XLC"}
MARKET_ETF = ["SPY", "QQQ", "IWM", "DIA", "RSP",          # indici (RSP = S&P equal-weight)
              "SMH",                                      # semiconduttori
              "TLT", "IEF", "SHY", "HYG", "LQD",          # bond: lunghi, medi, brevi, high yield, IG
              "GLD", "SLV", "USO", "UUP",                 # oro, argento, petrolio, dollaro
              "EFA", "EEM", "FXI",                        # esteri: sviluppati, emergenti, Cina
              "^VIX"]
ETF_YEARS = 6

# ── MACRO: serie FRED (CSV pubblico, senza chiave) ──
FRED_SERIES = {"DGS10": "Treasury 10Y", "DGS2": "Treasury 2Y", "T10Y2Y": "curva 10Y-2Y",
               "DFF": "Fed funds effettivo", "T10YIE": "inflazione attesa 10Y (breakeven)",
               "CPIAUCSL": "CPI", "CPILFESL": "CPI core", "UNRATE": "disoccupazione",
               "PAYEMS": "occupati non agricoli", "ICSA": "richieste sussidi (settimanale)",
               "BAMLH0A0HYM2": "spread high yield", "VIXCLS": "VIX", "DTWEXBGS": "dollaro (broad)",
               "DCOILWTICO": "petrolio WTI", "UMCSENT": "fiducia consumatori (Michigan)",
               "INDPRO": "produzione industriale"}

MACRO_SINCE = "2000-01-01"    # storia sufficiente come contesto, file contenuto (~0.5 MB invece di 2.5)

# ── NEWS: ricerche Google News (ultime 24 ore) ──
GNEWS_QUERIES = {
    ("macro", None): "Federal Reserve OR inflation OR interest rates OR recession OR jobs report OR GDP",
    ("markets", None): "stock market OR Wall Street OR S&P 500 OR bond yields OR earnings season",
    ("geopolitics", None): "sanctions OR tariffs OR trade war OR war OR military conflict OR election OR Taiwan OR Middle East",
    ("commodities", None): "crude oil OR OPEC OR natural gas OR copper OR gold price",
    ("sector", "Information Technology"): "semiconductor stocks OR software stocks OR artificial intelligence chips",
    ("sector", "Energy"): "oil stocks OR energy sector stocks OR refiners",
    ("sector", "Health Care"): "pharmaceutical stocks OR biotech stocks OR FDA approval OR drug pricing",
    ("sector", "Financials"): "bank stocks OR insurance stocks OR credit markets OR bank earnings",
    ("sector", "Industrials"): "industrial stocks OR aerospace OR defense contractors OR freight",
    ("sector", "Consumer Discretionary"): "retail sales OR consumer spending OR automakers OR retailers",
    ("sector", "Consumer Staples"): "consumer staples stocks OR food prices OR grocery chains",
    ("sector", "Utilities"): "utility stocks OR power grid OR electricity demand data centers",
    ("sector", "Materials"): "mining stocks OR copper prices OR steel OR chemicals industry",
    ("sector", "Real Estate"): "REIT OR commercial real estate OR housing market OR mortgage rates",
    ("sector", "Communication Services"): "media stocks OR telecom OR streaming OR advertising market",
}
GNEWS_MAX = 40                # titoli tenuti per ricerca
# SOLO FONTI AFFIDABILI: senza filtro Google restituisce molte notizie locali poco utili (es. "la benzina
# scende di 3 centesimi in Tennessee"). Le fonti vanno nella ricerca (operatore site:, cosi' i 40 titoli
# sono tutti di qualita') e il dominio restituito viene ricontrollato. Per alcuni settori si aggiungono
# fonti specializzate.
GNEWS_SITES = ["reuters.com", "bloomberg.com", "wsj.com", "ft.com", "cnbc.com", "marketwatch.com",
               "barrons.com", "apnews.com", "axios.com"]
GNEWS_SECTOR_SITES = {"Health Care": ["statnews.com", "fiercepharma.com", "fiercebiotech.com"],
                      "Utilities": ["utilitydive.com"], "Industrials": ["defensenews.com"],
                      "Information Technology": ["techcrunch.com"]}
GDELT_QUERY = "(sanctions OR tariffs OR war OR invasion OR ceasefire OR election) sourcelang:english"
YF_NEWS_PER_TICKER = 8
FRESH_DAYS = 7                # si salvano solo notizie pubblicate negli ultimi 7 giorni
EDGAR_PAGES = 8               # 8-K correnti: fino a 8 pagine da 100 (il flusso ne tiene ~600, 3-4 giorni)


def _get(url: str, ua: str = UA_WEB, timeout: int = 30, tries: int = 3) -> bytes:
    """GET con ritentativi: errori di rete/SSL intermittenti (es. proxy aziendali) non fanno perdere
    la fonte. Un 429 (troppe richieste) non si ritenta: la fonte va saltata."""
    for k in range(tries):
        try:
            return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": ua}),
                                          timeout=timeout, context=_SSL).read()
        except urllib.error.HTTPError as e:
            if e.code == 429 or k == tries - 1:
                raise
        except Exception:
            if k == tries - 1:
                raise
        time.sleep(2 * (k + 1))


def _now() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _hid(*parts) -> str:
    return hashlib.sha1("|".join(str(p) for p in parts).encode("utf-8")).hexdigest()[:16]


def _iso(ts) -> str | None:
    """datetime/epoch/RFC822 -> ISO UTC."""
    try:
        if ts is None or ts == "":
            return None
        if isinstance(ts, (int, float)):
            d = dt.datetime.fromtimestamp(ts, dt.timezone.utc)
        elif isinstance(ts, str) and re.match(r"\d{8}T\d{6}Z", ts):        # GDELT 20261026T101500Z
            d = dt.datetime.strptime(ts, "%Y%m%dT%H%M%SZ").replace(tzinfo=dt.timezone.utc)
        elif isinstance(ts, str) and re.match(r"\d{4}-\d{2}-\d{2}T", ts):    # ISO 2026-10-26T10:22:43Z
            d = dt.datetime.fromisoformat(ts.replace("Z", "+00:00"))
        else:
            d = parsedate_to_datetime(ts)
        return d.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except Exception:
        return None


def _constituents() -> pd.DataFrame:
    df = pd.read_csv(data("sp500_constituents.csv"))
    df["ticker"] = df["Symbol"].str.replace(".", "-", regex=False)
    return df


# ───────────────────────────── ETF ─────────────────────────────
def collect_etfs() -> str:
    import yfinance as yf
    tickers = list(SECTOR_ETF.values()) + MARKET_ETF
    px = yf.download(tickers, period=f"{ETF_YEARS}y", auto_adjust=True, progress=False)["Close"]
    # Yahoo a volte risponde vuoto per qualche titolo del gruppo (17/11: SPY, TLT, LQD, UUP "possibly
    # delisted") e un secondo tentativo singolo li riporta: si riprova un titolo alla volta
    for _ in range(2):
        miss = [t for t in tickers if t not in px.columns or px[t].dropna().empty]
        if not miss:
            break
        time.sleep(3)
        for t in miss:
            try:
                s = yf.download(t, period=f"{ETF_YEARS}y", auto_adjust=True, progress=False)["Close"]
                s = s.iloc[:, 0] if isinstance(s, pd.DataFrame) else s
                if not s.dropna().empty:
                    px[t] = s
            except Exception:
                pass
    # chi manca ancora si prende dal PRICE CACHE (aggiornato a inizio giro con un altro download: il 17/11 aveva
    # la seduta che qui mancava; 28 ETF su 30, stesse chiusure adjusted entro lo 0.25%), altrimenti (SHY, VIX)
    # tiene il proprio storico dal file esistente con l'ultima seduta vuota
    path = data("etf_prices.csv")
    old = pd.read_csv(path, index_col=0, parse_dates=True) if os.path.exists(path) else None
    miss = [t for t in tickers if t not in px.columns or px[t].dropna().empty]
    if miss:
        try:
            from src.rank import price_cache
            pc = price_cache.load()
        except Exception:
            pc = pd.DataFrame()
        if px.dropna(how="all").empty and len(pc):
            px = pd.DataFrame(index=pc.index[pc.index >= pc.index.max() - pd.DateOffset(years=ETF_YEARS)])
        for t in miss:
            if t in pc.columns and not pc[t].dropna().empty:
                px[t] = pc[t].reindex(px.index)
            elif old is not None and t in old.columns and t != "SPY":    # SPY vecchio = seduta vecchia: meglio fallire
                px[t] = old[t].reindex(px.index)
        print(f"  ETF senza risposta da Yahoo: {', '.join(miss)} -> price cache o storico esistente")
    px = px.dropna(how="all").round(4)
    # una SEDUTA vale solo se SPY ha il prezzo: il VIX (un indice, non un ETF) ha un valore anche PRIMA
    # dell'apertura, e il 09/11 alle 6:36 di New York la riga del giorno aveva solo il VIX -> la pagina NEWS
    # prendeva lunedi' come "ultima seduta" con un VIX -7.8% di pre-apertura e il resto di venerdi'
    if "SPY" in px.columns:
        px = px[px.index <= px["SPY"].dropna().index.max()]
    # SEDUTA NON ANCORA CHIUSA (25/11): un giro a mercato aperto (il manuale del 18/11 alle 15:30 UTC) prendeva da
    # Yahoo la barra INTRADAY del giorno e la pagina NEWS la presentava come seduta chiusa. Come il price cache:
    # solo sedute chiuse (calendario NYSE, +30 minuti)
    from src.rank import nyse_calendar as nc
    px = px[px.index <= nc.expected_session()]
    # il 17/11 Yahoo ha risposto con SPY vuoto: il filtro sopra ha tolto tutte le righe e il file e' stato
    # riscritto con la sola intestazione (pagina NEWS e brief del giorno saltati). Un download incompleto
    # non sostituisce mai lo storico: si tiene il file vecchio e lo step fallisce (non bloccante).
    if px.empty or "SPY" not in px.columns or (old is not None and len(px) < 0.9 * len(old)):
        raise RuntimeError(f"download ETF incompleto ({len(px)} sedute"
                           f"{'' if old is None else f' contro {len(old)}'}): tengo il file esistente")
    # MAI ALL'INDIETRO (02/12): alle 01:22 UTC del 2/12 Yahoo ha dato tutte le 30 serie solo fino al 30/11 (alle 22:46
    # UTC del 1/12 arrivavano al 1/12): il file ha perso la seduta del 1/12, gia' presente, e la pagina NEWS ha
    # "aggiornato" quella del 30/11 con tutte le notizie del 1/12. Un download che finisce prima dello storico non lo
    # sostituisce.
    if old is not None and "SPY" in old.columns and not old["SPY"].dropna().empty:
        was, now = old["SPY"].dropna().index.max(), px["SPY"].dropna().index.max()
        if now < was:
            raise RuntimeError(f"download ETF fermo al {now.date()}, lo storico arriva al {was.date()}: "
                               "tengo il file esistente")
    px.index.name = "date"
    # STORICO (04/12): Yahoo riaggiusta i prezzi passati degli ETF per i dividendi (DIA x0.9989 su tutta la storia):
    # ogni riscrittura resta in data/history/price_revisions.csv
    from src import paths
    if path == paths.data("etf_prices.csv"):           # i test con un file finto non toccano il registro
        try:                                           # il registro non deve mai fermare il salvataggio
            from src.collect import input_history
            input_history.log_revisions("etf_prices", old, px)
        except Exception as e:
            print(f"  [WARN] registro prezzi riscritti non aggiornato ({e})")
    px.to_csv(path)
    return f"ETF: {px.shape[1]} serie, {len(px)} sedute fino al {px.index.max().date()}"


# ───────────────────────────── MACRO ─────────────────────────────
def collect_macro() -> str:
    rows, failed = [], []
    for sid in FRED_SERIES:
        try:
            txt = _get(f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={sid}").decode("utf-8")
            lines = txt.strip().splitlines()[1:]
            for ln in lines:
                d, v = ln.split(",")[:2]
                if v not in (".", ""):
                    rows.append((d, sid, float(v)))
            time.sleep(0.5)
        except Exception:
            failed.append(sid)
    if not rows:
        raise RuntimeError("nessuna serie FRED scaricata")
    out = pd.DataFrame(rows, columns=["date", "series", "value"])
    out = out[out["date"] >= MACRO_SINCE].sort_values(["series", "date"])      # alcune serie partono dagli anni '50
    out.to_csv(data("macro_fred.csv"), index=False)
    last = out.groupby("series")["date"].max()
    msg = f"MACRO: {out['series'].nunique()} serie FRED, ultimo dato {last.max()}"
    return msg + (f" | fallite: {failed}" if failed else "")


# ───────────────────────────── NEWS ─────────────────────────────
def _gnews(collected: str) -> list:
    out = []
    for (cat, sector), q in GNEWS_QUERIES.items():
        sites = GNEWS_SITES + GNEWS_SECTOR_SITES.get(sector, [])
        try:
            full = f"{q} (" + " OR ".join("site:" + x for x in sites) + ") when:1d"
            url = ("https://news.google.com/rss/search?q=" + urllib.parse.quote(full)
                   + "&hl=en-US&gl=US&ceid=US:en")
            root = ET.fromstring(_get(url))
            kept = 0
            for it in root.findall(".//item"):
                if kept >= GNEWS_MAX:
                    break
                src = it.find("source")
                dom = urllib.parse.urlparse(src.get("url", "") if src is not None else "").netloc.lower()
                if not any(dom == x or dom.endswith("." + x) for x in sites):
                    continue                                    # fonte fuori elenco: scartata
                kept += 1
                title = (it.findtext("title") or "").strip()
                link = (it.findtext("link") or "").strip()
                pub = it.findtext("source") or ""
                if pub and title.endswith(" - " + pub):          # Google aggiunge " - Editore" al titolo
                    title = title[: -len(pub) - 3]
                out.append({"id": _hid("gnews", link or title), "collected_at": collected,
                            "published": _iso(it.findtext("pubDate")), "source": "gnews",
                            "category": cat, "sector": sector, "ticker": None, "title": title,
                            "publisher": pub, "url": link, "extra": None})
            time.sleep(1.0)
        except Exception as e:
            print(f"  gnews '{cat}/{sector}' saltata: {e}")
    return out


def _gdelt(collected: str) -> list:
    try:
        url = ("https://api.gdeltproject.org/api/v2/doc/doc?query=" + urllib.parse.quote(GDELT_QUERY)
               + "&mode=ArtList&maxrecords=75&timespan=1d&format=json&sort=DateDesc")
        arts = json.loads(_get(url, timeout=40)).get("articles", [])
    except Exception as e:
        print(f"  gdelt saltata: {e}")
        return []
    return [{"id": _hid("gdelt", a.get("url")), "collected_at": collected, "published": _iso(a.get("seendate")),
             "source": "gdelt", "category": "geopolitics", "sector": None, "ticker": None,
             "title": a.get("title"), "publisher": a.get("domain"), "url": a.get("url"),
             "extra": a.get("sourcecountry")} for a in arts]


def _held_tickers() -> list:
    """Titoli detenuti oggi da QUALSIASI portafoglio (le notizie che contano per il book)."""
    tks = set()
    for p in glob.glob(data("portfolio_state_*.json")):
        try:
            tks |= set(json.load(open(p)).get("positions", {}))
        except Exception:
            pass
    return sorted(tks)


def _mover_tickers() -> list:
    """Big movers dell'ultima seduta (1d e 5d): titoli che si sono appena mossi, anche fuori portafoglio."""
    try:
        from src.rank import big_movers
        bm = big_movers.load()
        return sorted(set(bm.loc[bm["date"] == bm["date"].max(), "ticker"])) if len(bm) else []
    except Exception as e:
        print(f"  big movers non letti: {e}")
        return []


def prev_session_start(day: str = None) -> pd.Timestamp:
    """Mezzanotte dell'ULTIMA GIORNATA DI BORSA prima di `day` (default oggi UTC): martedi' -> lunedi',
    lunedi' (e weekend) -> venerdi'. Usata per i report (_reported_tickers) e per le notizie del news
    score: quelle pubblicate PRIMA sono vecchie anche se raccolte oggi per la prima volta."""
    d0 = pd.Timestamp(day) if day else pd.Timestamp(dt.datetime.now(dt.timezone.utc).date())
    ref = d0.normalize() - pd.Timedelta(days=1)
    return ref if ref.dayofweek < 5 else ref - pd.offsets.BDay(1)


def _reported_tickers(day: str = None) -> list:
    """Titoli che hanno riportato nell'ULTIMA GIORNATA DI BORSA PRIMA di `day` (default: oggi UTC):
    la giornata D guarda i report di D-1 (lunedi': quelli di venerdi', piu' il weekend), e le notizie
    si leggono il giorno DOPO il report. Il cron gira all'01:15 UTC di D: i risultati di D-1 (prima
    dell'apertura o dopo la chiusura) sono usciti tutti, quelli di D no. Prima contava anche le
    trimestrali con la data di OGGI, non ancora uscite (42 su 56 il 27/10). Non dipende dal cache
    prezzi (in locale puo' essere indietro).
    Non 'just reported' a 3 sedute ne' 'reporting soon': in stagione sarebbero centinaia."""
    try:
        from src.collect import earnings
        start = prev_session_start(day)
        d0 = pd.Timestamp(day) if day else pd.Timestamp(dt.datetime.now(dt.timezone.utc).date())
        ref = d0.normalize() - pd.Timedelta(days=1)
        e = earnings.load()
        d = pd.to_datetime(e["date"], errors="coerce")
        return sorted(set(e.loc[(d >= start) & (d <= ref), "ticker"]))
    except Exception as e:
        print(f"  trimestrali non lette: {e}")
        return []


def _news_tickers(filings: list = None) -> list:
    """Titoli su cui cercare notizie: in portafoglio + big movers del giorno + chi ha depositato un 8-K
    RILEVANTE nell'ultima giornata di borsa (filings: risultati 2.02, accordi, acquisizioni, cambi al
    vertice...). Gli 8-K coprono anche chi ha appena riportato: il calendario delle trimestrali serve
    solo come RISERVA se gli 8-K non si sono potuti leggere (filings None)."""
    extra = set(filings) if filings is not None else set(_reported_tickers())
    return sorted(set(_held_tickers()) | set(_mover_tickers()) | extra)


def _yahoo(collected: str, filings: list = None) -> list:
    import yfinance as yf
    sector_of = dict(zip(_constituents()["ticker"], _constituents()["GICS Sector"]))
    etf_sector = {v: k for k, v in SECTOR_ETF.items()}
    known = set(sector_of) | set(SECTOR_ETF.values()) | set(MARKET_ETF)   # simboli che seguiamo
    targets = _news_tickers(filings) + list(SECTOR_ETF.values()) + ["SPY"]
    out = []
    for tk in targets:
        try:
            for n in yf.Search(tk, news_count=YF_NEWS_PER_TICKER).news:
                out.append({"id": _hid("yahoo", n.get("uuid") or n.get("link")), "collected_at": collected,
                            "published": _iso(n.get("providerPublishTime")), "source": "yahoo",
                            "category": "company" if tk in sector_of else "sector" if tk in etf_sector else "markets",
                            "sector": sector_of.get(tk) or etf_sector.get(tk), "ticker": tk,
                            "title": n.get("title"), "publisher": n.get("publisher"), "url": n.get("link"),
                            # simboli collegati: solo titoli S&P / ETF seguiti (via futures, titoli esteri...)
                            "extra": ",".join(t for t in (n.get("relatedTickers") or []) if t in known) or None})
            time.sleep(0.3)
        except Exception as e:
            print(f"  yahoo {tk} saltato: {e}")
    return out


# 8-K che rendono un titolo "seguito" quel giorno (ne cerchiamo le notizie e il news score le valuta):
# risultati, accordi e acquisizioni, ristrutturazioni e svalutazioni, cambi al vertice, comunicazioni agli
# investitori, altri eventi. Esclusi i depositi di routine (debito 2.03, statuto 5.03, voto 5.07, allegati).
FILING_ITEMS = {"1.01", "2.01", "2.02", "2.05", "2.06", "5.02", "7.01", "8.01"}
# nomi degli item nell'intestazione SGML (indice giornaliero) -> codice
ITEM_NAMES = {"entry into a material definitive agreement": "1.01", "termination of a material definitive agreement": "1.02",
              "completion of acquisition or disposition of assets": "2.01", "results of operations and financial condition": "2.02",
              "creation of a direct financial obligation": "2.03", "costs associated with exit or disposal activities": "2.05",
              "material impairments": "2.06", "notice of delisting": "3.01",
              "departure of directors or certain officers": "5.02", "amendments to articles of incorporation": "5.03",
              "submission of matters to a vote of security holders": "5.07", "regulation fd disclosure": "7.01",
              "other events": "8.01", "financial statements and exhibits": "9.01"}


def _edgar_row(collected, tk, sec, title, href, published, items):
    return {"id": _hid("edgar", href, tk), "collected_at": collected, "published": published,
            "source": "edgar", "category": "filing", "sector": sec, "ticker": tk, "title": title,
            "publisher": "SEC EDGAR", "url": href, "extra": items}


def _edgar_index_day(collected, d: pd.Timestamp, by_cik: dict, seen: set) -> list:
    """RISERVA: tutti gli 8-K di un giorno dall'INDICE GIORNALIERO di EDGAR (completo, a differenza del
    flusso 'current' che tiene solo gli ultimi ~600 depositi). Gli item si leggono dall'intestazione."""
    from src.collect import edgar_index     # 10/12: riserva sul trimestrale se manca il giornaliero
    idx = edgar_index.day_index(d, lambda u: _get(u, ua=UA_EDGAR))
    if idx is None:
        print(f"  edgar indice {d.date()} non disponibile")
        return []
    out = []
    for line in idx.splitlines():
        m = re.match(r"8-K\s+(.+?)\s+(\d{3,10})\s+(\d{8})\s+(edgar/\S+\.txt)", line)
        if not m or int(m.group(2)) not in by_cik:
            continue
        acc = m.group(4).rsplit("/", 1)[1][:-4]
        if acc in seen:
            continue
        seen.add(acc)
        cik = int(m.group(2))
        base = f"https://www.sec.gov/Archives/edgar/data/{cik}/{acc.replace('-', '')}/{acc}"
        items, published = None, f"{d:%Y-%m-%d}T12:00:00Z"
        try:
            head = _get(base + "-index-headers.html", ua=UA_EDGAR).decode("latin1")
            names = re.findall(r"ITEM INFORMATION:\s*([^\n<]+)", head)
            items = ",".join(sorted({c for n in names for k, c in ITEM_NAMES.items() if n.strip().lower().startswith(k)})) or None
            t = re.search(r"ACCEPTANCE-DATETIME>\s*(\d{14})", head)
            if t:        # ora di accettazione EDGAR (fuso di New York): +4h in ora legale, +5h solare
                published = _iso(pd.Timestamp(t.group(1)).tz_localize("America/New_York").isoformat())
        except Exception:
            pass
        title = f"8-K - {m.group(1).strip()} ({m.group(2).zfill(10)}) (Filer)"
        for tk, sec in by_cik[cik]:
            out.append(_edgar_row(collected, tk, sec, title, base + "-index.htm", published, items))
        time.sleep(0.15)
    return out


def _edgar_8k(collected: str, day: str = None) -> list:
    """8-K di TUTTE le societa' S&P 500 dall'ultima giornata di borsa prima di `day` (prev_session_start)
    a oggi. Fonte: flusso 'current' di EDGAR, letto pagina per pagina finche' non copre l'inizio della
    finestra; se non ci arriva (giornate di punta: il flusso tiene ~600 depositi di tutta EDGAR), i giorni
    mancanti si prendono dall'INDICE GIORNALIERO. Gli 8-K sono la porta d'ingresso delle notizie: un 8-K
    perso e' un titolo non seguito."""
    cons = _constituents()
    by_cik = {}
    for _, r in cons.iterrows():
        by_cik.setdefault(int(r["CIK"]), []).append((r["ticker"], r["GICS Sector"]))
    start = prev_session_start(day)
    ns = {"a": "http://www.w3.org/2005/Atom"}
    out, seen, oldest = [], set(), None
    for page in range(EDGAR_PAGES):
        try:
            url = ("https://www.sec.gov/cgi-bin/browse-edgar?action=getcurrent&type=8-K&company=&dateb="
                   f"&owner=include&start={page * 100}&count=100&output=atom")
            entries = ET.fromstring(_get(url, ua=UA_EDGAR)).findall("a:entry", ns)
        except Exception as e:
            print(f"  edgar pagina {page} saltata: {e}")
            break
        if not entries:
            break
        for en in entries:
            published = _iso(en.findtext("a:updated", default="", namespaces=ns))
            if published:
                oldest = published if oldest is None else min(oldest, published)
            title = en.findtext("a:title", default="", namespaces=ns)
            m = re.search(r"\((\d{6,10})\)", title)
            if not m or int(m.group(1)) not in by_cik:
                continue
            link = en.find("a:link", ns)
            href = link.get("href") if link is not None else None
            acc = re.search(r"(\d{10}-\d{2}-\d{6})", href or "")
            if acc:
                seen.add(acc.group(1))
            summary = en.findtext("a:summary", default="", namespaces=ns)
            items = ",".join(sorted(set(re.findall(r"Item (\d\.\d\d)", summary)))) or None
            for tk, sec in by_cik[int(m.group(1))]:
                out.append(_edgar_row(collected, tk, sec, title, href, published, items))
        time.sleep(0.5)
        if oldest and oldest < start.strftime("%Y-%m-%dT%H:%M:%SZ"):
            break                                   # coperta tutta la finestra
    if not oldest or oldest >= start.strftime("%Y-%m-%dT%H:%M:%SZ"):
        last = pd.Timestamp(oldest[:10]) if oldest else pd.Timestamp(dt.datetime.now(dt.timezone.utc).date())
        missing = pd.bdate_range(start, last)
        print(f"  edgar: il flusso non copre la finestra dal {start.date()}, riserva indice per {len(missing)} giorni")
        for d in missing:
            out += _edgar_index_day(collected, d, by_cik, seen)
    return out


def filing_tickers(rows: list, day: str = None) -> list:
    """Titoli con un 8-K RILEVANTE (FILING_ITEMS) dall'ultima giornata di borsa prima di `day`."""
    since = prev_session_start(day).strftime("%Y-%m-%d")
    return sorted({r["ticker"] for r in rows if r.get("source") == "edgar" and (r.get("published") or "") >= since
                   and set(str(r.get("extra") or "").split(",")) & FILING_ITEMS})


def results_tickers(rows: list, day: str = None) -> list:
    """Titoli che hanno RIPORTATO (8-K item 2.02) dall'ultima giornata di borsa prima di `day`."""
    since = prev_session_start(day).strftime("%Y-%m-%d")
    return sorted({r["ticker"] for r in rows if r.get("source") == "edgar" and (r.get("published") or "") >= since
                   and "2.02" in str(r.get("extra") or "").split(",")})


def _append_monthly(rows: list) -> tuple:
    """Aggiunge le righe nuove ai file mensili (mese di pubblicazione), saltando gli id gia' presenti."""
    if not rows:
        return 0, 0
    os.makedirs(NEWS_DIR, exist_ok=True)
    df = pd.DataFrame(rows, columns=NEWS_COLS).drop_duplicates("id")
    df["month"] = df["published"].fillna(df["collected_at"]).str[:7]
    added = 0
    for month, part in df.groupby("month"):
        path = os.path.join(NEWS_DIR, f"news_{month}.csv")
        old = pd.read_csv(path, dtype=str) if os.path.exists(path) else pd.DataFrame(columns=NEWS_COLS)
        new = part[~part["id"].isin(set(old["id"]))][NEWS_COLS]
        if len(new):
            pd.concat([old, new], ignore_index=True).sort_values("published", na_position="last") \
              .to_csv(path, index=False)
            added += len(new)
    return added, len(df)


def _fresh(rows: list, collected: str) -> list:
    """Solo notizie pubblicate entro FRESH_DAYS dalla raccolta. Le fonti restituiscono anche roba
    vecchia: Google News a volte le home page delle testate ("Home - Financial Times", datate anni fa),
    la ricerca di yfinance articoli di mesi prima. Senza data -> scartata (non collocabile nel tempo)."""
    cut = (dt.datetime.fromisoformat(collected.replace("Z", "+00:00")) - dt.timedelta(days=FRESH_DAYS))         .strftime("%Y-%m-%dT%H:%M:%SZ")
    return [r for r in rows if r.get("published") and r["published"] >= cut]


def collect_news() -> str:
    collected = _now()
    # PRIMA gli 8-K: dicono quali societa' hanno ufficializzato qualcosa e vanno quindi cercate su Yahoo
    edgar = _edgar_8k(collected)
    filings = filing_tickers(edgar) if edgar else None      # None = 8-K non letti -> riserva calendario
    parts = {"gnews": _gnews(collected), "gdelt": _gdelt(collected),
             "yahoo": _yahoo(collected, filings), "edgar": edgar}
    parts = {k: _fresh(v, collected) for k, v in parts.items()}
    added, seen = _append_monthly([r for v in parts.values() for r in v])
    return (f"NEWS: {seen} raccolte ({', '.join(f'{k} {len(v)}' for k, v in parts.items())}), "
            f"{added} nuove salvate in {NEWS_DIR}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", choices=["etf", "macro", "news"])
    a = ap.parse_args()
    jobs = {"etf": collect_etfs, "macro": collect_macro, "news": collect_news}
    failed = []
    for name, fn in jobs.items():
        if a.only and name != a.only:
            continue
        t0 = time.time()
        try:
            print(f"  {fn()}  ({time.time() - t0:.0f}s)")
        except Exception as e:
            failed.append(name)
            print(f"  {name.upper()} FALLITA: {e}")
    if failed and len(failed) == (1 if a.only else len(jobs)):
        raise SystemExit(1)       # fallite TUTTE: segnalo al chiamante (run_daily non si ferma comunque)


if __name__ == "__main__":
    main()
