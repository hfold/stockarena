"""
refresh_fundamentals.py — Fondamentali da EDGAR XBRL (NON yfinance).

Perche' EDGAR e non yfinance:
  yfinance espone i bilanci con RITARDO VARIABILE: alcune aziende sono aggiornate, altre
  restano un intero trimestre indietro (NVDA/WMT ad aprile mentre EDGAR ha gia' luglio).
  Per un ribilanciamento di portafoglio su fondamentali vecchi -> pesi sballati. EDGAR ha il
  dato il giorno del deposito del 10-Q/10-K (companyfacts API, XBRL strutturato).

Da yfinance resta SOLO il prezzo di mercato (marketCap, currentPrice, targetMeanPrice) che
EDGAR non ha. I RAPPORTI di valutazione (P/E, P/B, P/S) li calcola factor_ranking combinando
prezzo (yfinance) + fondamentale (qui).

Cosa estrae (con fallback sui tag XBRL, che variano tra aziende):
  - revenue_ttm, netincome_ttm  (somma ultimi 4 trimestri = trailing twelve months)
  - equity, assets, liabilities (ultimo istante; liabilities = assets-equity se non taggato)
  - eps_diluted_ttm             (somma 4 trimestri, per il P/E)
  - + serie storiche annuali di revenue e net income (per il growth CAGR)
Da questi factor_ranking ricava: ROE, ROA, profit margin, debt/equity, P/E, P/B, P/S, growth.

Output: fundamentals_edgar.csv. Event-driven: aggiornato dall'orchestratore solo per i
ticker con un 10-Q/10-K nuovo (i fondamentali cambiano solo a ogni trimestrale).
"""
import argparse
import datetime
import json
import ssl
import time
import urllib.request

import certifi
import pandas as pd

from src.paths import data, edgar_ua
CONSTITUENTS = data("sp500_constituents.csv")
CACHE = data("fundamentals_edgar.csv")
UA = edgar_ua()
_SSL = ssl.create_default_context(cafile=certifi.where())

# Fallback yfinance AD HOC: solo per ticker specifici dove EDGAR NON espone un dato in
# forma standard (APA/Apache: revenue non in tag us-gaap). Volutamente NON generico: un
# fallback automatico "se EDGAR manca usa yfinance" dilagherebbe silenziosamente su decine
# di titoli (con dati yfinance ritardati), vanificando il lavoro EDGAR. Qui e' esplicito e
# circoscritto: se domani altri ticker hanno buchi, li vediamo e decidiamo caso per caso.
YF_REVENUE_FALLBACK = {"APA"}   # ticker per cui prendere revenue_ttm da yfinance
# Ticker AD HOC la cui STORIA utili/ricavi su EDGAR e' frammentaria (<4 anni) pur essendo
# aziende vecchie: prendo la serie storica da yfinance (income_stmt, ~4 anni, immutabile).
# Solo aziende VECCHIE con reporting XBRL rotto (XOM oil). NON gli spin-off recenti veri
# (HONA/FDXF/Q, nati nel 2026): quelli non hanno storia nemmeno su yfinance, giusto che
# la compression manchi. Esplicito e circoscritto, come YF_REVENUE_FALLBACK.
YF_HISTORY_FALLBACK = {"XOM", "APA"}

# Tag XBRL per ogni concetto, in ordine di preferenza (fallback).
TAGS = {
    "revenue": ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax",
                "SalesRevenueNet", "RevenuesNetOfInterestExpense",   # banche investment (GS, MS)
                "RevenueFromContractWithCustomerIncludingAssessedTax",
                "OperatingLeaseLeaseIncome",                          # REIT (CPT, affitti)
                "RegulatedAndUnregulatedOperatingRevenue",            # utility
                "InterestAndDividendIncomeOperating",                 # banche commerciali (FITB,TFC,RF)
                "InterestIncomeExpenseNet"],                          # banche (net interest income)
    # utile ATTRIBUIBILE agli azionisti; ProfitLoss (comprese le minoranze) solo come ultimo ripiego. FCX nel 10-K
    # non usa NetIncomeLoss: senza la voce di mezzo prendeva ProfitLoss (3,75 mld nel 2023 invece di 1,85, perche'
    # meta' della miniera indonesiana e' di minoranze). Prima del 04/12 l'attribuibile arrivava dal DEF 14A.
    "netincome": ["NetIncomeLoss", "NetIncomeLossAvailableToCommonStockholdersBasic", "ProfitLoss"],
    "equity": ["StockholdersEquity",
               "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"],
    "assets": ["Assets"],
    "liabilities": ["Liabilities"],   # se manca -> assets - equity
    "eps": ["EarningsPerShareDiluted", "EarningsPerShareBasicAndDiluted"],
}


# Solo i MODULI DI BILANCIO (04/12/2026). Dal 2026 il DEF 14A (convocazione dell'assemblea) porta la tabella
# "pay versus performance" con l'utile netto, spesso in migliaia o milioni dichiarati come dollari (ED: 2.023 $
# invece di 2,023 miliardi). Entrava nello stesso periodo dell'annuale del 10-K e lo sovrascriveva: utile TTM
# crollato e P/E assurdi (MDT 24 milioni, ED 160, SCHW 90, PCG 69) -> value sbagliato.
FORMS = {"10-Q", "10-K", "10-Q/A", "10-K/A", "10-KT", "10-QT"}
# Una voce di ricavo il cui ultimo periodo e' piu' vecchio di cosi' rispetto alla voce piu' fresca e' MORTA
# (la societa' ha cambiato voce o struttura): DD restava sul fatturato DowDuPont 2018 (81 mld invece di 13) e
# 23 titoli avevano la crescita calcolata sui ricavi 2014-2018 (GE, HON, INTC, MMM, T, PM...). Piu' di un anno:
# una voce dichiarata SOLO nel 10-K annuale e' viva anche se e' ferma a dicembre (FISV: i ricavi totali sono solo
# annuali, a 200 giorni passava alla voce parziale da 15,8 mld invece di 21,2). Le voci morte sono ferme da anni.
STALE_TAG_DAYS = 400


def _get(url: str) -> bytes:
    return urllib.request.urlopen(
        urllib.request.Request(url, headers={"User-Agent": UA}), timeout=30, context=_SSL).read()


def _facts(gaap: dict, concept: str):
    """Unisce i data-point di TUTTI i tag del concetto (le aziende cambiano tag nel tempo:
    AAPL usa 'Revenues' fino al 2018 poi 'RevenueFromContract...'). Prendendo un solo tag si
    perdono anni. Unisco per (start,end), preferendo il tag prima in lista se c'e' conflitto."""
    merged = {}
    for tag in reversed(TAGS[concept]):   # reversed: i tag preferiti (in testa) sovrascrivono
        if tag not in gaap:
            continue
        units = gaap[tag].get("units", {})
        for unit_key in ("USD", "USD/shares"):
            if unit_key in units:
                for p in units[unit_key]:
                    if p.get("form") not in FORMS:
                        continue
                    key = (p.get("start"), p.get("end"))
                    merged[key] = p
                break
    return list(merged.values()) if merged else None


def _latest_instant(points):
    """Valore all'ultimo istante (per equity/assets: sono valori 'point-in-time')."""
    if not points:
        return None
    valid = [p for p in points if p.get("end") and p.get("val") is not None]
    if not valid:
        return None
    valid.sort(key=lambda p: p["end"])
    return valid[-1]["val"]


def _ttm(points):
    """Trailing-twelve-months per valori di PERIODO (revenue/netincome/eps).

    Logica universale (dedotta dai pattern XBRL reali NVDA/XOM/AAPL):
      TTM = ultimo_anno_fiscale_completo + YTD_corrente - YTD_stesso_periodo_anno_prima
    dove YTD = cumulato year-to-date piu' recente DOPO la fine dell'ultimo FY.
    Es. NVDA a lug'26: FY(fino gen'26 215.9) + H1'26(177.8) - H1'25(90.8) = 302.9B.
    Se non c'e' un YTD dopo l'ultimo FY -> TTM = ultimo FY. Fallback finali sotto."""
    if not points:
        return None

    periods = {}   # (start, end) -> (val, durata, da 10-K) ; dedup per periodo
    for p in points:
        if not (p.get("start") and p.get("end") and p.get("val") is not None):
            continue
        s = datetime.date.fromisoformat(p["start"]); e = datetime.date.fromisoformat(p["end"])
        periods[(s, e)] = (p["val"], (e - s).days, str(p.get("form", "10-K")).startswith("10-K"))

    # anno fiscale = periodo di ~12 mesi di un 10-K (non i "12 mesi al 30/9" che alcune utility mettono nel 10-Q)
    annuals = sorted([(e, v) for (s, e), (v, dur, k) in periods.items() if 350 <= dur <= 380 and k])
    cumulatives = [(s, e, v, dur) for (s, e), (v, dur, k) in periods.items() if dur > 100]

    if annuals:
        fy_end, fy_val = annuals[-1]
        # ultimo YTD (cumulato) che inizia dopo la fine dell'ultimo FY
        after = sorted([(s, e, v, dur) for s, e, v, dur in cumulatives if s > fy_end and dur < 350],
                       key=lambda x: x[1])
        if not after:
            return fy_val   # nessun trimestre nuovo dopo l'ultimo FY -> TTM = FY
        cur_s, cur_e, cur_v, cur_dur = after[-1]
        # YTD comparativo: stesso mese di fine un anno prima E stessa durata (non un altro periodo che
        # finisce nello stesso mese)
        prev = [v for s, e, v, dur in cumulatives
                if abs(dur - cur_dur) <= 15 and e.year == cur_e.year - 1 and e.month == cur_e.month]
        if prev:
            return fy_val + cur_v - prev[0]
        return fy_val   # senza comparativo, meglio l'ultimo FY che una somma sbagliata

    # Nessun annuale nel tag (es. XOM): uso l'ultimo YTD annualizzato come stima.
    if cumulatives:
        cumulatives.sort(key=lambda x: x[1])
        cur_s, cur_e, cur_v, cur_dur = cumulatives[-1]
        # stesso periodo anno prima, per annualizzare via crescita
        prev = [(v, dur) for s, e, v, dur in cumulatives
                if e.year == cur_e.year - 1 and e.month == cur_e.month]
        if prev and cur_dur > 0:
            # TTM ~ ytd_corrente + (anno_prec_annualizzato - ytd_prec) ~ semplice: annualizzo
            return cur_v * (365.0 / cur_dur)
        return cur_v * (365.0 / cur_dur) if cur_dur else None

    # solo trimestri isolati contigui
    quarters = {e: v for (s, e), (v, dur, k) in periods.items() if 80 <= dur <= 100}
    if len(quarters) >= 4:
        last4 = sorted(quarters)[-4:]
        if 330 <= (last4[-1] - last4[0]).days <= 400:
            return sum(quarters[e] for e in last4)
    return None


def _alive(points, last_period) -> bool:
    """Il tag arriva fino all'ultimo bilancio? (finisce al massimo STALE_TAG_DAYS prima). Senza ultimo bilancio
    noto non si giudica."""
    if not points:
        return False
    if not last_period:
        return True
    ends = [p["end"] for p in points if p.get("end")]
    return bool(ends) and (datetime.date.fromisoformat(last_period)
                           - datetime.date.fromisoformat(max(ends))).days <= STALE_TAG_DAYS


def _fresh_ttm(points, last_period):
    """TTM di un tag solo se e' VIVO: EPS MORTO (04/12) -> HSY e MNST hanno EarningsPerShareDiluted fermo al
    2010-11 (poi l'EPS e' per classe di azioni), KIM al 2020, REG al 2018: il P/E veniva da un utile per azione
    di anni prima. Come per i ricavi, un tag che finisce piu' di STALE_TAG_DAYS prima dell'ultimo bilancio non
    vale (meglio senza P/E che con uno sbagliato; il value usa gli altri rapporti)."""
    return _ttm(points) if _alive(points, last_period) else None


def _annual_series(points):
    """Serie annuale (anno -> valore) per CAGR di crescita e compression.
    Usa i periodi ~annuali (10-K). Se un'azienda NON deposita annuali puliti (es. XOM, solo
    semestri/cumulati), ricostruisce l'anno dai cumulati year-to-date piu' lunghi disponibili
    per quell'anno, annualizzato (val * 365/durata) -> serie non piu' vuota."""
    out = {}
    cumul_by_year = {}   # anno -> (val, durata) del cumulato piu' lungo
    for p in points or []:
        if not (p.get("start") and p.get("end") and p.get("val") is not None):
            continue
        s = datetime.date.fromisoformat(p["start"]); e = datetime.date.fromisoformat(p["end"])
        dur = (e - s).days
        if 350 <= dur <= 380 and str(p.get("form", "10-K")).startswith("10-K"):
            out[e.year] = p["val"]                       # annuale pulito (10-K): preferito
        elif dur > 100 and s.year == e.year:             # cumulato ytd dentro un anno
            prev = cumul_by_year.get(e.year)
            if prev is None or dur > prev[1]:
                cumul_by_year[e.year] = (p["val"], dur)
    # per gli anni senza annuale pulito, annualizzo il cumulato piu' lungo
    for yr, (v, dur) in cumul_by_year.items():
        if yr not in out and dur:
            out[yr] = v * (365.0 / dur)
    return out


def _best_revenue(gaap: dict):
    """Prova tutti i tag revenue e ritorna (ttm, hist) del tag col TTM valido PIU' GRANDE.
    Serve perche' un tag puo' esistere ma valere ~0 (REIT: RevenueFromContract... a 0, il
    vero fatturato e' in OperatingLeaseLeaseIncome)."""
    cand = {}
    for tag in TAGS["revenue"]:
        if tag not in gaap:
            continue
        pts = [p for p in gaap[tag].get("units", {}).get("USD") or []
               if p.get("form") in FORMS and p.get("start") and p.get("end") and p.get("val") is not None]
        if pts:
            cand[tag] = pts
    if not cand:
        return None, {}
    last = {t: max(datetime.date.fromisoformat(p["end"]) for p in pts) for t, pts in cand.items()}
    fresh = max(last.values())
    best_ttm, best_hist = None, {}
    for tag, pts in cand.items():
        if (fresh - last[tag]).days > STALE_TAG_DAYS:      # voce morta: non la uso
            continue
        t = _ttm(pts)
        if t is not None and t > (best_ttm or 0):
            best_ttm = t
            best_hist = _annual_series(pts)
    return best_ttm, best_hist


def _instance_points(cik: int, accession: str, form: str, filed: str) -> dict:
    """Numeri di un deposito letti dal suo XBRL (il file _htm.xml che EDGAR estrae dall'inline XBRL), nello stesso
    formato del companyfacts: {(namespace, voce): {unita': [punti]}}. Solo i valori CONSOLIDATI della societa':
    contesto senza dimensioni e col CIK della capogruppo (nei bilanci congiunti anche le controllate hanno valori
    senza dimensioni, distinti solo dal loro CIK)."""
    import xml.etree.ElementTree as ET
    base = f"https://www.sec.gov/Archives/edgar/data/{cik}/{accession.replace('-', '')}"
    names = [x["name"] for x in json.loads(_get(f"{base}/index.json"))["directory"]["item"]]
    inst = [n for n in names if n.endswith("_htm.xml")] or \
           [n for n in names if n.endswith(".xml") and not n.endswith(("_cal.xml", "_def.xml", "_lab.xml", "_pre.xml"))
            and n != "FilingSummary.xml"]
    if not inst:
        return {}
    root = ET.fromstring(_get(f"{base}/{inst[0]}"))
    X = "{http://www.xbrl.org/2003/instance}"
    ctx = {}
    for c in root.iter(X + "context"):
        ent = c.find(X + "entity")
        if ent is None or ent.find(X + "segment") is not None:
            continue
        try:
            if int(ent.find(X + "identifier").text.strip()) != int(cik):
                continue
        except Exception:
            continue
        per = c.find(X + "period")
        i = per.find(X + "instant")
        ctx[c.get("id")] = (None, i.text.strip()) if i is not None else \
            (per.find(X + "startDate").text.strip(), per.find(X + "endDate").text.strip())
    unit = {}
    for u in root.iter(X + "unit"):
        m = [x.text.split(":")[-1] for x in u.iter(X + "measure")]
        unit[u.get("id")] = "/".join(m) if len(m) == 2 else (m[0] if m else None)
    unit = {k: {"usd": "USD", "shares": "shares", "usd/shares": "USD/shares"}.get((v or "").lower(), v)
            for k, v in unit.items()}
    out = {}
    for el in root:
        if el.get("contextRef") not in ctx or not el.text or "}" not in el.tag:
            continue
        ns_uri, tag = el.tag[1:].split("}")
        ns = "us-gaap" if "us-gaap" in ns_uri else ("dei" if "/dei/" in ns_uri else None)
        u = unit.get(el.get("unitRef"))
        if ns is None or u is None:
            continue
        try:
            val = float(el.text.strip())
        except ValueError:
            continue
        s, e = ctx[el.get("contextRef")]
        pt = {"end": e, "val": val, "form": form, "filed": filed, "accn": accession, "fy": None, "fp": None}
        if s:
            pt["start"] = s
        out.setdefault((ns, tag), {}).setdefault(u, []).append(pt)
    return out


def _add_missing_filings(ticker: str, cik: int, d: dict) -> list:
    """Il companyfacts di alcune societa' (bilanci congiunti: utility, REIT, C) non carica le trimestrali dal 2026:
    i 10-Q/10-K in data/filings_edgar.csv che li' non ci sono si leggono dal deposito e si aggiungono a `d`.
    Ritorna i depositi aggiunti."""
    try:
        fl = pd.read_csv(data("filings_edgar.csv"), usecols=["ticker", "form", "date", "accession"])
    except Exception:
        return []
    fl = fl[(fl["ticker"] == ticker) & fl["form"].isin(["10-Q", "10-K"])].sort_values("date")
    if not len(fl):
        return []
    have = {p.get("accn") for node in d.get("facts", {}).get("us-gaap", {}).values()
            for pts in node.get("units", {}).values() for p in pts}
    added = []
    for _, r in fl.iterrows():
        if r["accession"] in have:
            continue
        try:
            pts = _instance_points(cik, r["accession"], r["form"], str(r["date"]))
        except Exception as e:
            print(f"  {ticker}: {r['form']} del {r['date']} non letto dal deposito ({e})")
            continue
        for (ns, tag), units in pts.items():
            node = d.setdefault("facts", {}).setdefault(ns, {}).setdefault(tag, {"units": {}})
            for u, lst in units.items():
                node.setdefault("units", {}).setdefault(u, []).extend(lst)
        if pts:
            added.append(f"{r['form']} {r['date']}")
        time.sleep(0.1)
    return added


_PIT = {}   # estratti per l'archivio datato (fundamentals_pit), salvati a fine update()


def fundamentals(cik: int, ticker: str = None) -> dict:
    """Estrae i fondamentali da companyfacts XBRL. -> dict di metriche (None se non estraibili).
    Con `ticker`, dallo stesso file si tiene anche l'estratto per l'archivio dei bilanci datati (04/12)."""
    d = json.loads(_get(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json"))
    if ticker:
        try:
            added = _add_missing_filings(ticker, cik, d)
            if added:
                print(f"  {ticker}: letti dal deposito (mancano nei dati strutturati EDGAR): {', '.join(added)}")
        except Exception as e:
            print(f"  {ticker}: depositi mancanti non letti ({e})")
        try:
            from src.collect import fundamentals_pit
            _PIT[ticker] = fundamentals_pit.extract(ticker, d)
        except Exception as e:                       # l'archivio non deve mai fermare i fondamentali
            print(f"  archivio bilanci {ticker}: saltato ({e})")
    gaap = d.get("facts", {}).get("us-gaap", {})

    ni = _facts(gaap, "netincome")
    eq = _facts(gaap, "equity")
    ast = _facts(gaap, "assets")
    lia = _facts(gaap, "liabilities")
    eps = _facts(gaap, "eps")

    # ultimo bilancio LETTO (deposito e fine periodo): se EDGAR ha una trimestrale piu' nuova che qui non c'e',
    # i dati strutturati sono in ritardo (data_status lo segnala)
    pts = [p for p in (ni or []) + (ast or []) if p.get("filed") and p.get("end")]
    last_filed = max(p["filed"] for p in pts) if pts else None
    last_period = max(p["end"] for p in pts) if pts else None

    # PASSIVO MORTO (04/12): la voce Liabilities di JCI e' ferma al 2016, di TMUS al 2013 (DHR, DOV, T idem): il
    # debt/equity usava il passivo di anni prima. Voce ferma -> attivo - patrimonio, come quando manca.
    equity = _latest_instant(eq) if _alive(eq, last_period) else None
    assets = _latest_instant(ast)
    liabilities = _latest_instant(lia) if _alive(lia, last_period) else None
    if liabilities is None and assets is not None and equity is not None:
        liabilities = assets - equity   # fallback

    # Revenue: un tag puo' ESISTERE ma valere ~0 (es. i REIT hanno RevenueFromContract... a 0
    # perche' gli affitti stanno in OperatingLeaseLeaseIncome). Quindi provo TUTTI i tag
    # revenue e prendo il TTM valido PIU' GRANDE, non il primo tag disponibile.
    rev_ttm, rev_hist = _best_revenue(gaap)

    ni_ttm = _ttm(ni)
    ni_hist = _annual_series(ni)
    eps_ttm = _fresh_ttm(eps, last_period)
    eps_ends = [p["end"] for p in (eps or []) if p.get("end")]

    return {
        "last_filed": last_filed,
        "last_period": last_period,
        "eps_last_end": max(eps_ends) if eps_ends else None,   # per diagnose(): voce EPS assente o ferma
        "revenue_ttm": rev_ttm,
        "netincome_ttm": ni_ttm,
        "eps_ttm": eps_ttm,
        "equity": equity,
        "assets": assets,
        "liabilities": liabilities,
        # derivati (indipendenti dal prezzo): quality.
        # ROE e debt/equity con EQUITY <= 0 sono insensati (MCD/MA/CLX ricomprano piu' del
        # capitale -> equity negativa -> ROE tipo -800%). Con equity<=0 -> None (non un
        # segnale, va gestito come dato mancante, non come qualita' pessima o eccellente).
        "roe": (ni_ttm / equity) if (ni_ttm is not None and equity and equity > 0) else None,
        "roa": (ni_ttm / assets) if (ni_ttm is not None and assets) else None,
        "profit_margin": (ni_ttm / rev_ttm) if (ni_ttm is not None and rev_ttm) else None,
        "debt_to_equity": (liabilities / equity) if (liabilities is not None and equity and equity > 0) else None,
        # serie storiche per growth (JSON-encoded per stare in una cella CSV)
        "rev_hist": json.dumps(rev_hist),
        "ni_hist": json.dumps(ni_hist),
    }


HIST_MIN_YEARS = 3   # anni di storia annuale sotto cui il growth e' fragile (2 tassi YoY) o assente


def _num(v):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return None if v != v else v


def _years(s) -> int:
    try:
        return len(json.loads(s)) if isinstance(s, str) and s else 0
    except ValueError:
        return 0


def diagnose(row: dict) -> list:
    """INDICATORI NON CALCOLATI (04/12): HSY/MNST/KIM avevano un EPS di anni prima e KEYS nessun ricavo annuale, e
    nessuno lo diceva. Per una riga di fundamentals_edgar.csv -> [{metric, reason, ok}] delle voci mancanti.
    ok=True = buco LEGITTIMO riconosciuto dai dati (niente elenchi a mano): ROE e debt/equity con patrimonio <= 0,
    storia corta di ricavi E utili (societa' nuova, spin-off). ok=False = da guardare: serve un altro modo per
    calcolarlo (altra voce XBRL, EPS per classe di azioni, utile / azioni diluite, lettura dal deposito)."""
    out = []

    def add(m, reason, en, ok=False):            # reason per il log, en per il sito e il bot Telegram (/gaps)
        out.append({"metric": m, "reason": reason, "en": en, "ok": ok})

    for m in ("revenue_ttm", "netincome_ttm", "equity", "assets", "liabilities"):
        if _num(row.get(m)) is None:
            add(m, "nessun dato nei 10-K/10-Q", "no data in the 10-K/10-Q filings")
    if _num(row.get("eps_ttm")) is None:
        last, per = row.get("eps_last_end"), row.get("last_period")
        last = last if isinstance(last, str) and last else None
        per = per if isinstance(per, str) and per else None
        if last is None:
            add("eps_ttm", "nessuna voce EPS (EarningsPerShareDiluted/BasicAndDiluted): P/E da capitalizzazione/utile",
                "no EPS tag in the filings: P/E from market cap / earnings")
        elif per and (datetime.date.fromisoformat(per[:10]) - datetime.date.fromisoformat(last[:10])).days > STALE_TAG_DAYS:
            add("eps_ttm", f"voce EPS ferma al {last[:10]} (ultimo bilancio {per[:10]}): P/E da capitalizzazione/utile",
                f"EPS tag stops at {last[:10]} (last report {per[:10]}): P/E from market cap / earnings")
        else:
            add("eps_ttm", "EPS TTM non calcolabile dai periodi depositati",
                "trailing EPS not computable from the filed periods")
    eq = _num(row.get("equity"))
    for m in ("roe", "debt_to_equity"):
        if _num(row.get(m)) is None and eq is not None:
            if eq <= 0:
                add(m, "patrimonio netto negativo: non significativo", "negative equity: not meaningful", ok=True)
            else:
                add(m, "non calcolato con patrimonio positivo", "not computed with positive equity")
    ry, ny = _years(row.get("rev_hist")), _years(row.get("ni_hist"))
    if ry < HIST_MIN_YEARS and ny < HIST_MIN_YEARS:
        add("rev_hist", f"{ry} anni di ricavi e {ny} di utili: societa' con meno di {HIST_MIN_YEARS} anni di bilanci",
            f"{ry} years of revenue and {ny} of earnings: company with less than {HIST_MIN_YEARS} years of reports",
            ok=True)
    else:
        if ry < HIST_MIN_YEARS:
            add("rev_hist", f"ricavi annuali: {ry} anni contro {ny} di utili (growth senza ricavi o con storia corta)",
                f"annual revenue: {ry} years against {ny} of earnings (growth without revenue or on a short history)")
        if ny < HIST_MIN_YEARS:
            add("ni_hist", f"utili annuali: {ny} anni contro {ry} di ricavi",
                f"annual earnings: {ny} years against {ry} of revenue")
    return out


def gaps(df: pd.DataFrame = None, tickers=None) -> list:
    """Le voci da guardare (ok=False) di tutto il cache: [{ticker, metric, reason, en}]."""
    if df is None:
        try:
            df = pd.read_csv(CACHE)
        except Exception:
            return []
    if tickers is not None:
        df = df[df["ticker"].isin(set(tickers))]
    return [{"ticker": r["ticker"], "metric": g["metric"], "reason": g["reason"], "en": g["en"]}
            for r in df.to_dict("records") for g in diagnose(r) if not g["ok"]]


LAG_GRACE_DAYS = 7   # i dati strutturati di EDGAR arrivano di solito in 1-2 giorni dal deposito


def lagging(today: datetime.date = None) -> list:
    """Titoli con un 10-Q/10-K depositato (data/filings_edgar.csv) da almeno LAG_GRACE_DAYS giorni che nei dati
    strutturati di EDGAR (companyfacts) non c'e' ancora: i loro fondamentali sono quelli del bilancio prima.
    Capita ai bilanci CONGIUNTI capogruppo + controllate (DUK, EXC, D, PCG, FRT, REG: dal 2026 companyfacts si
    ferma alla trimestrale di maggio). -> [{ticker, filed, data_until}]"""
    try:
        fe = pd.read_csv(CACHE, usecols=["ticker", "last_filed"]).dropna()
        fl = pd.read_csv(data("filings_edgar.csv"), usecols=["ticker", "form", "date"])
    except Exception:
        return []
    cut = ((today or datetime.date.today()) - datetime.timedelta(days=LAG_GRACE_DAYS)).isoformat()
    # solo 10-Q/10-K originali: una rettifica /A senza numeri non entra mai nei dati e sembrerebbe un ritardo
    fl = fl[fl["form"].isin(["10-Q", "10-K"]) & (fl["date"].astype(str) <= cut)]
    last_dep = fl.groupby("ticker")["date"].max()
    have = dict(zip(fe["ticker"], fe["last_filed"].astype(str)))
    return [{"ticker": t, "filed": d, "data_until": have[t]}
            for t, d in sorted(last_dep.items()) if t in have and str(d) > have[t]]


def update(tickers: list[str] = None, force: bool = False):
    """Aggiorna il cache fondamentali. Se `tickers` e' dato, solo quelli (event-driven);
    altrimenti tutti (o quelli mancanti, se non force)."""
    cons = pd.read_csv(CONSTITUENTS)[["Symbol", "CIK"]].dropna()
    cons["CIK"] = cons["CIK"].astype(int)
    cons["ticker"] = cons["Symbol"].str.replace(".", "-", regex=False)
    c2cik = dict(zip(cons["ticker"], cons["CIK"]))

    try:
        cache = pd.read_csv(CACHE)
    except FileNotFoundError:
        cache = pd.DataFrame(columns=["ticker"])

    if tickers is not None:
        todo = [t for t in tickers if t in c2cik]
    elif force:
        todo = list(c2cik)
    else:
        have = set(cache["ticker"]) if len(cache) else set()
        todo = [t for t in c2cik if t not in have]

    print(f"Fondamentali EDGAR: {len(todo)} ticker da aggiornare")
    rows = []
    t0 = time.time()
    for i, tk in enumerate(todo, 1):
        try:
            f = fundamentals(c2cik[tk], tk)
        except Exception as e:
            # errore di rete (04/12, CMG nel giro completo): resta la riga gia' in cache, non una vuota che
            # toglierebbe value/quality/growth al titolo fino al giro dopo
            print(f"  {tk}: fondamentali non scaricati ({type(e).__name__}): resta il dato precedente")
            continue
        # Fallback yfinance AD HOC (solo ticker in YF_REVENUE_FALLBACK, es. APA): se EDGAR
        # non ha il revenue, lo prendo da yfinance e ricalcolo il margine. Circoscritto.
        if tk in YF_REVENUE_FALLBACK and f.get("revenue_ttm") is None:
            try:
                import yfinance as yf
                rev = yf.Ticker(tk).info.get("totalRevenue")
                if rev:
                    f["revenue_ttm"] = float(rev)
                    if f.get("netincome_ttm") is not None:
                        f["profit_margin"] = f["netincome_ttm"] / rev
                    print(f"  {tk}: revenue da yfinance fallback (${rev/1e9:.1f}B)")
            except Exception:
                pass
        # Fallback storico AD HOC (XOM/APA): storia utili/ricavi EDGAR frammentaria (<4 anni)
        # -> prendo la serie annuale da yfinance income_stmt (immutabile). Serve per la
        # compression (soglia >=4 anni) e il growth CAGR.
        if tk in YF_HISTORY_FALLBACK:
            try:
                import json as _json
                nh = _json.loads(f.get("ni_hist") or "{}")
                rh = _json.loads(f.get("rev_hist") or "{}")
                if len(nh) < 4 or len(rh) < 4:
                    import yfinance as yf
                    inc = yf.Ticker(tk).income_stmt
                    if inc is not None:
                        if "Net Income" in inc.index:
                            for c, v in inc.loc["Net Income"].dropna().items():
                                nh[str(c.year)] = float(v)
                        if "Total Revenue" in inc.index:
                            for c, v in inc.loc["Total Revenue"].dropna().items():
                                rh[str(c.year)] = float(v)
                        f["ni_hist"] = _json.dumps(nh)
                        f["rev_hist"] = _json.dumps(rh)
                        print(f"  {tk}: storia da yfinance fallback ({len(nh)} anni utili)")
            except Exception:
                pass
        f["ticker"] = tk
        f["fetched_at"] = pd.Timestamp(datetime.date.today())
        rows.append(f)
        if i % 25 == 0 or i == len(todo):
            print(f"  [{i}/{len(todo)}] {time.time()-t0:.0f}s")
        time.sleep(0.03)

    new = pd.DataFrame(rows)
    if len(cache) and len(new):
        cache = cache[~cache["ticker"].isin(new["ticker"])]
        out = pd.concat([cache, new], ignore_index=True)
    else:
        out = new if len(new) else cache
    out.to_csv(CACHE, index=False)
    if _PIT:
        try:
            from src.collect import fundamentals_pit
            n = fundamentals_pit.save(dict(_PIT))
            print(f"  archivio bilanci: {len(_PIT)} titoli letti, {n} file cambiati")
        except Exception as e:
            print(f"  archivio bilanci: non salvato ({e})")
        _PIT.clear()
    got = out["roe"].notna().sum() if "roe" in out else 0
    print(f"\nSalvato {CACHE}: {len(out)} ticker, {got} con ROE calcolato.")
    gg = gaps(out, tickers=[r["ticker"] for r in rows])
    if gg:
        print(f"  INDICATORI NON CALCOLATI ({len(gg)}, da guardare se serve un altro modo per calcolarli):")
        for g in gg:
            print(f"    {g['ticker']:6} {g['metric']:14} {g['reason']}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true", help="rifa' tutti i ticker")
    args = ap.parse_args()
    update(force=args.force)
