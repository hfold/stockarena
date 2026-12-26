"""
daily_brief.py — BRIEF giornaliero scritto da un LLM (src.llm, Groq gratuito) dai dati della pagina NEWS.

Legge SOLO web/daily/<giorno>.json (macro, ETF, notizie nuove, portafogli, momentum 12-1 dei settori:
export_daily) e non aggiunge fonti: il brief deve poter essere controllato riga per riga contro la
pagina. Tre passaggi:

  0. PRE-FILTRO senza LLM: via il rumore riconoscibile dal titolo (liste "stocks to buy", "should you
     buy", pagine indice, pensione/dividendi per privati) e un TETTO per titolo e per settore (le
     notizie piu' recenti). Il limite gratuito e' in token al minuto: meno titoli = brief piu' veloce.
  1. EVENTI, a blocchi di NEWS_BATCH titoli, IN PARALLELO sui due modelli (il limite di 8.000 token
     al minuto e' per modello): raggruppa le notizie sullo stesso fatto, scarta il rumore rimasto, e
     per ogni evento da' categoria, settori GICS, ticker e importanza 1-3. Il numero di titoli che un
     evento raggruppa (n) dice quanto il tema domina la giornata.
  2. BRIEF (modello grande, una chiamata) a PUNTI: ogni punto e' una CONCLUSIONE ("l'inflazione viene
     dall'energia") seguita dai numeri che la provano, collegando le serie tra loro invece di elencarle.
     I portafogli si spiegano con la loro esposizione per settore e il momentum 12-1.

I NUMERI vanno al modello gia' "parlanti" (valore attuale e valore di 1 / 3 mesi / 1 anno fa, non la
differenza col segno): con le sole differenze il modello scambiava il segno (2Y "+0.06" invece di
in calo) e leggeva la variazione degli occupati come il dato del mese.

Salva data/briefs/<giorno>.json (eventi + brief) e lo inserisce nel file della pagina, che lo mostra
nel pannello BRIEF. Nessuna decisione operativa: e' una sintesi, non un allocatore.

Uso:  python -m src.brief.daily_brief                    # ultimo giorno di web/daily
      python -m src.brief.daily_brief --day 2026-10-26
      python -m src.brief.daily_brief --reuse-events     # rifa' solo il brief (eventi gia' estratti)
"""
import argparse
import datetime as dt
import json
import os
import re
from concurrent.futures import ThreadPoolExecutor

from src import llm
from src.brief import brief_facts as bf
from src.paths import data, ROOT_DIR

DAILY_DIR = os.path.join(ROOT_DIR, "web", "daily")
BRIEF_DIR = data("briefs")
NEWS_BATCH = 90               # titoli per chiamata: ~3.500 token col ragionamento, sotto gli 8.000/minuto
MAX_PER_TICKER = 3            # notizie per titolo: prima quelle che NOMINANO la societa', poi le piu' recenti
MAX_PER_SECTOR = 15           # notizie per settore dalle ricerche di settore (le piu' recenti)
TOP_EVENTS = 40               # eventi passati al brief (i piu' importanti e i piu' coperti)
BRIEF_MAX_TOKENS = 4000       # risposta + ragionamento del 120b, per ciascuna delle due chiamate
GICS = ["Information Technology", "Energy", "Health Care", "Financials", "Industrials",
        "Consumer Discretionary", "Consumer Staples", "Utilities", "Materials", "Real Estate",
        "Communication Services"]
# rumore riconoscibile dal titolo. NON i riepiloghi di mercato ("Stock market today", "Markets Wrap"):
# quelli dicono cosa e' successo nella seduta e servono al brief. "retirement/retiree", non "retire":
# "CEO to retire" e' un cambio al vertice, un fatto.
NOISE = re.compile(r"print edition|stocks? to (buy|watch|own|sell|hold)|should you (buy|sell)|better buy|"
                   r"is it time to|buy (and hold|right now|the dip)|retirement|retirees?(?![a-z])|boomers|millionaire|"
                   r"dividend stocks|\b\d+ (reasons|things|stocks)\b|\btop \d+\b|"
                   # 21/12: pezzi promozionali dei weekend ("Prediction: This 1 Vanguard ETF...", "These 3 Tech Stocks",
                   # "2 Beaten-Down ETFs", "$1.2 Million 401(k)", "Here's what $400,000...", "IBM vs. ServiceNow: ...")
                   r"^prediction:|\b\d+ (?:[\w-]+ ){0,2}(?:stocks|etfs?)\b|401\(k\)|here'?s what \$|\bvs\.? [^:]{2,40}:",
                   re.I)

EVENTS_PROMPT = """You are a financial news editor. Below are news headlines collected today (one per line:
id | category | sector | ticker | publisher | title | extra). Group headlines about the SAME fact into one
event and DISCARD noise: "stocks to buy/watch" pieces, promotional or opinion pieces with no new fact,
duplicates, local news without market relevance. 8-K filings (category filing) are events only if the item
matters (results, acquisition, executive change, restructuring, new debt, impairment).

For each event give:
  event      one neutral sentence stating the fact (no opinion, no advice, no numbers that are not in the headlines)
  category   one of: macro, markets, geopolitics, commodities, sector, company
  sectors    GICS sectors affected, ONLY from this list: {gics}
  tickers    tickers directly involved (from the headlines only; [] if none)
  importance 3 = can move the whole market or a whole sector, 2 = matters for a sector or a stock, 1 = minor
  ids        ids of ALL the headlines it groups

Keep at most {max_events} events, most important first. Reply ONLY with JSON:
{{"events": [{{"event": "...", "category": "...", "sectors": [], "tickers": [], "importance": 2, "ids": [0]}}]}}

HEADLINES:
{items}
"""

# Il brief e' fatto in DUE chiamate (dal 28/10): con tutti i dati in una sola il prompt era ~6200 token
# e il 120b ragionava fino a riempire la risposta (4000-5000 token, uscita tronca), oltre il limite di
# 8000 token al minuto di Groq (HTTP 413 nel cron del 28, picco delle trimestrali). MERCATI = numeri
# (macro, ETF, momentum, portafogli); NOTIZIE = eventi del giorno + i punti dei mercati come contesto.
BRIEF_HEAD = """You are a markets analyst writing the DAILY BRIEF of an S&P 500 stock-research tool. Use ONLY the
data below. Write in English, plain and concise. Do NOT give investment advice or trade recommendations.

HOW TO WRITE IT - the sections are lists of BULLETS, each bullet {{"lead": ..., "text": ...}}:
- "lead" is the CONCLUSION in a few words - a finding, not a topic: "Inflation is energy-driven",
  "Tech is correcting this month", "Rotation into defensives". Never just "Inflation" or "Rates".
- "text" is one or two sentences with the numbers that PROVE the lead.
- CONNECT the data instead of listing it: headline vs core inflation, oil vs energy stocks, rates vs long
  bonds and gold, jobless claims vs consumer sentiment, credit spread and VIX together. Look at the trend
  over 1-3 months and the year, not only the last session.
- Every bullet must tell the reader something that one number alone does not.

STRICT RULES ON NUMBERS:
- Every number you write must appear in the data below, copied exactly. Do not compute new numbers.
- Every ETF return carries its horizon exactly as in the data (1D, 1W, 1M, 3M, YTD, 12M): "XLE -2.7% 1M".
  The 3M or YTD figure is NEVER the 1M one. "Leads" / "top" / "worst" must match the RANKINGS for that horizon.
- For a macro series say which comparison you use ("vs a month ago", "vs 3 months ago", "vs a year ago")
  and use ONE comparison per series: lower now = it FELL over that horizon.
- THIS IS A DAILY BRIEF: the LAST SESSION and this week come FIRST, in every section. 1M, 3M and YTD are only the
  context that explains the day ("XLE -3% today, after -10.3% this week; still +40.6% YTD"), never the headline.
- SMH is semiconductors, not commodities. Only GLD, oil and the commodity ETFs are commodities.
- Monthly macro series show the month of the latest release; do not call an already released month "upcoming".
- n = how many headlines covered an event: high n = a dominant theme of the day.

"""

MARKETS_PROMPT = BRIEF_HEAD + """DATA (collected {day}). The FACTS are computed by the tool and are TRUE: build
every bullet on them. A direction (up, down, fell, rose), a ranking (leads, best, worst), a comparison (more than,
beat, below SPY) or a link to a portfolio must be one of the FACTS - never infer one yourself.

{session}MACRO FACTS (FRED, latest observation; UP / DOWN / FLAT vs each past value):
{macro}
Comparisons already computed:
{derived}

ETF FACTS (returns % to the close of {asof}):
{etf}

SECTOR MOMENTUM 12-1 (return of each sector from 12 to 1 month ago, the tool's trend ranking, best first):
{mom}

PORTFOLIO FACTS (forward-test sleeves started 1 Sep 2026, as of {pf_date}; best 1M first; sector exposure is %
of the value invested, with that sector ETF's 1M return):
{portfolios}

Reply ONLY with JSON with exactly these keys:
  macro       2-4 bullets: what the latest readings say for today's market: rates, credit and VIX, oil and the
              dollar first; inflation and labor (monthly data) only if they explain the day
  etf         3-5 bullets: the LAST SESSION first (indices, best and worst sectors 1D, VIX), then the week (1W),
              then what the day changes in the 1M picture
  portfolios  2-4 bullets: how the sleeves did in the LAST SESSION vs SPY 1D and why (their largest sectors' 1D),
              then the month only as context; say "despite" when the sectors do not match the result
"""

NEWS_PROMPT = BRIEF_HEAD + """DATA (collected {day}):
{session}
EVENTS FROM THE NEWS, by category (importance 3 = market-wide, 2 = sector/stock; n = headlines):
{events}

WHAT THE MARKET DATA SAYS TODAY (already written from the macro and ETF numbers; use it to link the news
to the markets, numbers in it count as data):
{markets}

Reply ONLY with JSON with exactly these keys:
  headline    one sentence: the main story of the LAST SESSION (what moved and why, from the news), with its number
  news        {{"macro": one sentence, "markets": one sentence, "geopolitics": one sentence,
               "sectors": [{{"sector": GICS name, "text": what drives it in the news}}] (3-5 sectors with real news)}}
  watch       2-4 short strings: things to monitor next, each tied to an event or a number above (no meetings,
              dates or releases that are not in the data)
"""


# BRIEF FORMATO 2 (04/11): la giornata in cima, i numeri in TABELLE fatte dalla pagina (MARKET MAP, portafogli),
# il modello solo per spiegare. Due chiamate: GIORNATA (seduta + fatti + eventi principali) e STORIA (temi delle
# notizie, perche' i portafogli migliori e peggiori differiscono, cosa monitorare).
DAY_PROMPT = BRIEF_HEAD + """DATA (collected {day}). The FACTS are computed by the tool and are TRUE: a direction, a
ranking or a comparison must be one of the FACTS - never infer one yourself. The page shows the full tables of
sectors, indices and portfolios next to your text: write the STORY, with few numbers (only the ones that prove it).

{session}MACRO FACTS (FRED, latest observation; UP / DOWN / FLAT vs each past value):
{macro}

ETF FACTS (returns % to the close of {asof}):
{etf}

MAIN EVENTS OF THE DAY (from the news; importance 3 = market-wide, n = headlines):
{events}

{history}Reply ONLY with JSON with exactly these keys:
  headline   one sentence: the story of the LAST SESSION with its strongest number (the most extreme move)
  day        exactly 3 bullets, in this order:
             1. what moved: the 2-3 most extreme moves of the LAST SESSION (indices, sectors, VIX)
             2. why: the 1-2 dominant events of the day behind them (only if an event really matches the move)
             3. in the bigger picture: does the day CONFIRM or BREAK the trend of the week and the month (1W, 1M FACTS)
  macro      0-2 bullets: only the rates, credit / VIX, oil / dollar moves that matter for the day ([] if none);
             monthly data (inflation, jobs) only if it explains the day
"""

STORY_PROMPT = BRIEF_HEAD + """DATA (collected {day}).

{session}THE DAY, already written from the market data (numbers in it count as data):
{day_text}

EVENTS FROM THE NEWS, by category (importance 3 = market-wide, 2 = sector/stock; n = headlines):
{events}

PORTFOLIO FACTS (the tool's forward-test sleeves; the 5 best and the 5 worst of the LAST SESSION; computed, TRUE):
{portfolios}

Reply ONLY with JSON with exactly these keys:
  themes      3-4 news themes of the day, most important first:
              [{{"theme": a few words, "sectors": [GICS names from: {gics}], "tickers": [tickers in the events],
                 "text": one sentence: what happened and why it matters for the market}}]
  portfolios  1-2 bullets: why the BEST and the WORST sleeves of the session differ, through their largest
              sectors' 1D moves (name at least one best and one worst sleeve)
  watch       3 short strings: things to monitor next, each tied to an event or a number above
"""


# BRIEF FORMATO 3 (07/11): "piu' incisivo". Ordine: cosa ha mosso il mercato, rischi, opportunita', macro, fase,
# settori, big moves. Le CAUSE dai titoli sul mercato passati cosi' come sono (con un id da citare), non dagli eventi
# raggruppati: il 5/11 il raggruppamento aveva perso il voto di midterm, il 7/11 il brief ha dato i payrolls di
# settembre come notizia del giorno. Fase, rischi, casi simili, settori e big moves li calcola il codice (brief_facts).
MOVED_PROMPT = BRIEF_HEAD + """DATA (collected {day}). The FACTS are computed by the tool and are TRUE: a direction, a
ranking or a comparison must be one of the FACTS - never infer one yourself.

{session}ETF FACTS (returns % to the close of {asof}):
{etf}

MACRO: the FRED series are NOT given here on purpose - they are days (rates, oil) or weeks (jobs, inflation) old. Macro
data released in the session come ONLY from the HEADLINES; the session's moves in bonds, the dollar, gold and oil come
from the ETF FACTS.

STOCKS OF THE SESSION (computed):
{movers}

EXPECTATIONS, RATES AND THE CLOSE (11/12):
- Markets move on SURPRISES, not on events. If the headlines show an event was expected ("seen", "expected", "priced
  in", "as expected"), say it was expected and never present the event itself as the cause of a rise or a fall: the
  cause is what DIFFERED from expectations (tone, projections, data above or below forecasts) or how rates reacted.
- A central bank decision moves SHORT rates. Stock valuations, above all tech and semiconductors, depend on LONG
  yields: read them from TLT and IEF in the ETF FACTS (bond ETF up = yields DOWN; SHY = the short end, SHY 1D 0 =
  short yields UNCHANGED, do not say they rose or fell). A rate hike
  with TLT up means long yields FELL: say that. Never write that a rate hike "lifted" or "boosted" stocks.
- When a headline and the closing FACTS disagree (headline "dollar firms", UUP 1D negative), the FACTS win: describe
  the CLOSE, not the intraday headline.

{history}MARKET HEADLINES published after the previous close (id | publisher | title). They are the ONLY source for
the CAUSES of the moves and for macro data released today (numbers in the headlines count as data):
{headlines}

Reply ONLY with JSON with exactly these keys:
  headline  one sentence: what moved the market in the LAST SESSION and WHY (the cause named in the headlines), with its
            strongest number
  moved     {n_moved} bullets [{{"lead": the cause in a few words, "text": ..., "ids": [headline ids]}}], most important
            first. Each bullet is a CHAIN: the specific event (who did what, from the headlines) -> why it matters for the
            market -> what moved in the LAST SESSION (ETF, sector or stock moves from the FACTS). Name the event, not a
            generic "AI selloff". Bullet 1 = the dominant cause WITH the most extreme moves of the session (the biggest
            index, sector or SMH move). Amplifiers reported in the headlines (forced selling, hedge funds, positioning)
            are causes too. Different moves often have DIFFERENT causes: tie a move to a cause only if a headline ties
            them (a stock or sector "rebounds from" an earlier selloff = its own bullet, not the effect of that day's
            data). ids = the headlines that report it (2 or more when they exist). Never a cause that is not in the
            headlines; never a cause for a small move. If the session was quiet, one bullet that says so and why.
  macro     0-2 bullets [{{"lead", "text", "ids"}}], in this order of priority: (a) macro data RELEASED in this
            session: if the headlines report one (jobs, inflation, GDP, retail sales...), the FIRST bullet gives its
            numbers exactly as in the headlines; (b) central bank decisions and officials' speeches in the headlines
            (rate hikes or cuts, any central bank); (c) how bonds, the dollar, gold and oil reacted IN THE SESSION, from
            the ETF FACTS (TLT, IEF, SHY, UUP, GLD, USO). [] if nothing.
"""

OUTLOOK_PROMPT = BRIEF_HEAD + """DATA (collected {day}). The computed blocks are TRUE.

{session}WHAT MOVED THE MARKET (already written; its numbers count as data):
{day_text}

MARKET PHASE (computed): {phase_label}
{phase}

RISK DASHBOARD (computed; FLAG = high vs history AND rising, or a stress level):
{risks}

WHAT HAPPENED AFTER SIMILAR SITUATIONS (computed; history, not a forecast):
{analogs}

SECTORS (computed):
{sectors}

HEADLINES ON RISKS (id | publisher | title; numbers in them count as data):
{rheads}

PORTFOLIO FACTS (the tool's forward-test sleeves; the 5 best and the 5 worst of the LAST SESSION; computed, TRUE):
{portfolios}

Reply ONLY with JSON with exactly these keys:
  risks          2-3 bullets [{{"lead", "text", "ids"}}]: the main THREATS from here, most important first: something
                 that could still hurt prices (policy, central banks, war, earnings, credit, crowded positioning), named
                 from the news (ids) and measured with a dashboard item when one fits. NOT the day's move itself (a VIX
                 jump is a symptom, not a risk). Say what to watch; never predict ("will fall", "should").
  opportunities  1-3 bullets [{{"lead", "text"}}]: what happened after similar situations (from the block above: ALWAYS
                 with n and the median, "very few cases" when n < 5), and which parts of the market hold up or lead (from
                 the PHASE and SECTORS). If the block above is empty, only the second. History, not a forecast: state
                 what happened after, no conclusions about what comes next ("suggesting upside", "will"), never advise
                 buying.
  portfolios     1-2 bullets [{{"lead", "text"}}]: why the BEST and the WORST sleeves of the session differ, through
                 their largest sectors' 1D moves (name at least one best and one worst sleeve)
"""


# EDIZIONE WEEKEND (11/11, deciso con l'utente): domenica, lunedi' e il giorno dopo un festivo la pagina riporta ancora
# la seduta gia' raccontata (le notizie del weekend venivano prese come cause di venerdi': il 9/11 "oil decline lifted
# equities" con USO +0.1% quel giorno). Qui il modello NON spiega la seduta: dice cosa e' successo dopo e cosa guardare.
WEEKEND_PROMPT = BRIEF_HEAD + """DATA (collected {day}). There was NO new trading session since the last brief: the last
session is still {asof} and it was ALREADY explained. Do NOT explain or quote the moves of that session again (no ETF,
index or sector returns), do not invent price moves (markets were closed).

HEADLINES published since the last brief ({since}) (id | publisher | title). They are the ONLY source of what
is new (numbers in them count as data):
{headlines}

EARNINGS DUE IN THE NEXT DAYS (company calendar; dates can shift):
{earnings}

Reply ONLY with JSON with exactly these keys:
  headline  one sentence: the most important development since the close of {asof}, from the headlines - a FACT
            (a decision, a statement, an event), not a market move; if the most important item is only an
            expectation (see PREVIEWS below), write it as an expectation
  since     2-4 bullets [{{"lead": ..., "text": ..., "ids": [headline ids]}}], most important first: what happened since
            the close that can matter when the market reopens (policy, central banks, geopolitics, big company news),
            and why it matters. ids = the headlines that report it.
  week      2-4 bullets [{{"lead": ..., "text": ..., "ids": [headline ids, may be empty]}}]: what to watch in the coming
            sessions - scheduled data releases and central bank meetings ONLY if a headline mentions them, and the
            largest companies reporting in the calendar above. No predictions ("will rise").
Never write headline numbers or "headline N" in the text: the sources go only in "ids".
PREVIEWS ARE EXPECTATIONS, NOT FACTS: a headline in the future tense or about what is expected ("Fed to ...", "X seen
...", "X expected to ...", "preview", "what to watch", "economists expect") reports what someone EXPECTS, not what
happened and not what an official said. Write it as an expectation and say whose it is when the headline tells
("economists expect the Fed to ...", "Bloomberg expects ..."); never turn it into a statement, a signal or a decision
("the Fed said", "the Fed signals"). Expectations about the coming days belong in "week".
"""


# VS THE PAST (04/11): la giornata e il quadro rispetto alla storia dal 2020 (data/etf_prices.csv, data/macro_fred.csv,
# solo fino alla chiusura della seduta: niente look-ahead). Il codice calcola percentili, record ed episodi simili; il
# modello li racconta SOLO se qualcosa e' davvero estremo (nel 5-10% piu' alto o piu' basso della storia). Nei giorni
# normali resta una riga riassuntiva fatta dal codice: il contesto e' stato controllato, niente frasi vuote.
def _pctile(series, x):
    """Percentile 0-100; 100 e 0 SOLO per il massimo e il minimo veri (prima +70% del VIX arrotondava a 100 e il
    modello ne faceva un record, mentre il 18/12/2024 era stato +74%)."""
    v = series.dropna()
    if not len(v):
        return None
    if x >= v.max():
        return 100
    if x <= v.min():
        return 0
    return min(99, max(1, round(float((v < x).mean() * 100))))


def _ord(n: int) -> str:
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def history_facts(snap: dict) -> dict:
    """VS THE PAST scritto dal CODICE (04/11): il modello sbagliava i confronti col passato ("stessa distanza dai
    massimi" con -17% contro -5.9%, "il salto del VIX piu' forte" quando il 18/12/2024 era stato maggiore). Ritorna
    {extreme, what, rare: [frasi], sessions: [episodi], vix_jumps: [episodi], note, summary, lines}."""
    import pandas as pd
    from src.paths import data as _data
    empty = {"extreme": False, "what": [], "rare": [], "sessions": [], "vix_jumps": [], "note": None, "summary": None, "lines": []}
    try:
        e = pd.read_csv(_data("etf_prices.csv"), index_col=0, parse_dates=True).sort_index()
    except Exception:
        return empty
    asof = pd.Timestamp(snap.get("market_asof"))
    e = e[e.index <= asof]
    if len(e) < 300 or "SPY" not in e or e.index[-1] != asof:
        return empty
    since = e.index[0].year
    spy = e["SPY"]
    r1 = spy.pct_change() * 100
    d1 = r1.iloc[-1]
    hi = lambda i: (spy.iloc[i] / spy.iloc[max(0, i - 252):i + 1].max() - 1) * 100
    fwd = lambda i, k: round((spy.iloc[i + k] / spy.iloc[i] - 1) * 100, 1) if i + k < len(spy) else None
    dd_now = hi(len(spy) - 1)
    rare, what, sessions, jumps, note = [], [], [], [], None
    # seduta
    p1 = _pctile(r1, d1)
    rank = int((r1.dropna() <= d1).sum()) if d1 < 0 else int((r1.dropna() >= d1).sum())
    if p1 is not None and (p1 <= 2 or p1 >= 98):
        what.append("SPY 1D")
        rare.append(f"SPY {d1:+.2f}% is the {_ord(rank)} {'worst' if d1 < 0 else 'best'} session since {since}.")
    if abs(d1) >= 3.5:
        for d in r1[(r1.abs() >= 3.5) & (r1.index < e.index[-1]) & ((r1 < 0) == (d1 < 0))].index:
            i = e.index.get_loc(d)
            sessions.append({"date": str(d.date()), "d1": round(r1.iloc[i], 2), "from_high": round(hi(i), 1),
                             "w1": fwd(i, 5), "m1": fwd(i, 21)})
        if sessions:
            fh = [x["from_high"] for x in sessions]
            closest = min(sessions, key=lambda x: abs(x["from_high"] - dd_now))
            if dd_now > max(fh):
                note = (f"Today SPY is only {dd_now:.1f}% from its 12M high: all {len(sessions)} past sessions this bad came "
                        f"{max(fh):.0f}% to {min(fh):.0f}% below the high, deeper into a decline.")
            else:
                note = (f"Today SPY is {dd_now:.1f}% from its 12M high; the closest past case is {closest['date']} "
                        f"({closest['from_high']:.0f}% from the high).")
    # VIX
    pv = None
    if "^VIX" in e:
        vix = e["^VIX"]
        pv = _pctile(vix, vix.iloc[-1])
        if pv is not None and (pv >= 90 or pv <= 5):
            what.append("VIX level")
            rare.append(f"VIX {vix.iloc[-1]:.2f} is higher than {pv}% of the days since {since}." if pv >= 90
                        else f"VIX {vix.iloc[-1]:.2f} is lower than {100 - pv}% of the days since {since}.")
        jump = vix.pct_change() * 100
        pj = _pctile(jump, jump.iloc[-1])
        if pj is not None and pj >= 98:
            what.append("VIX jump")
            rk = int((jump.dropna() >= jump.iloc[-1]).sum())
            top = jump.dropna().idxmax()
            rare.append(f"VIX {jump.iloc[-1]:+.0f}% in one session is the {_ord(rk)} biggest jump since {since}"
                        + (f" (the biggest: {jump[top]:+.0f}% on {top.date()})." if rk > 1 else "."))
            for d in jump[(jump >= 60) & (jump.index < e.index[-1])].index:
                i = e.index.get_loc(d)
                jumps.append({"date": str(d.date()), "vix": round(vix.iloc[i], 1), "jump": round(jump.iloc[i]),
                              "spy_d1": round(r1.iloc[i], 2), "w1": fwd(i, 5), "m1": fwd(i, 21)})
    # drawdown profondi
    for t in ("SPY", "XLK", "IWM"):
        if t in e:
            x = e[t]
            ddx = x / x.rolling(252, min_periods=60).max() - 1
            q = _pctile(ddx, ddx.iloc[-1])
            if q is not None and q <= 3:
                what.append(f"{t} drawdown")
                rare.append(f"{t} is {ddx.iloc[-1] * 100:.1f}% below its 12M high, deeper than {100 - q}% of the days since {since}.")
    # rotazione e concentrazione: solo record o 99° percentile
    m1 = e.pct_change(21) * 100
    for a_, b_, txt in (("XLP", "XLK", "consumer staples (XLP) beat tech (XLK)"),
                        ("RSP", "SPY", "the equal-weight S&P (RSP) beat the cap-weight S&P (SPY)")):
        if a_ in m1 and b_ in m1:
            sp = (m1[a_] - m1[b_]).dropna()
            rec = sp.iloc[-1] >= sp.max() - 1e-9
            q = _pctile(sp, sp.iloc[-1])
            if rec or (q is not None and q >= 99):
                what.append(f"{a_}-{b_}")
                rare.append(f"Over the month {txt} by {sp.iloc[-1]:+.1f} pt: "
                            + (f"the widest gap since {since}" if rec else f"wider than {q}% of the months since {since}")
                            + (" (the biggest companies are lagging the rest)." if a_ == "RSP" else "."))
    for t in [c for c in e.columns if c != "^VIX"]:
        x = m1[t].dropna()
        if len(x) > 300 and (x.iloc[-1] <= x.min() + 1e-9 or x.iloc[-1] >= x.max() - 1e-9):
            what.append(f"{t} 1M")
            rare.append(f"{t} {x.iloc[-1]:+.1f}% over the month: its {'worst' if x.iloc[-1] < 0 else 'best'} month since {since}.")
    # credito
    try:
        f = pd.read_csv(_data("macro_fred.csv"))
        hy = f[f["series"] == "BAMLH0A0HYM2"].assign(date=lambda d: pd.to_datetime(d["date"])).set_index("date")["value"]
        hy = hy[hy.index <= asof]
        if len(hy) > 200:
            q = _pctile(hy, hy.iloc[-1])
            if q >= 95:
                what.append("credit spread")
                rare.append(f"The high-yield spread {hy.iloc[-1]:.2f} is wider than {q}% of the days since {hy.index[0].year}.")
    except Exception:
        pass
    summary = None if what else f"Nothing unusual vs the past (since {since}): VIX percentile {pv}, SPY {dd_now:.1f}% from its 12M high."
    lines = [f"- {x}" for x in rare] + ([f"- {note}"] if note else [])
    return {"extreme": bool(what), "what": what, "rare": rare, "sessions": sessions, "vix_jumps": jumps,
            "note": note, "summary": summary, "lines": lines}


def _latest_day() -> str | None:
    try:
        return json.load(open(os.path.join(DAILY_DIR, "index.json")))["days"][0]
    except Exception:
        return None


_NAME_WORDS = None


def mentions(title: str, tk: str) -> bool:
    """Il titolo della notizia NOMINA la societa'? Ticker, prima parola significativa del nome
    ("Johnson" di Johnson & Johnson) o la sigla con & ("J&J"). La ricerca Yahoo per ticker restituisce
    anche notizie su ALTRE societa' (per NVDA: Rocket Lab, Petrobras): solo ~60% nomina il titolo."""
    global _NAME_WORDS
    if _NAME_WORDS is None:
        from src.collect import context_collector as cc
        _NAME_WORDS = {}
        for t, name in zip(cc._constituents()["ticker"], cc._constituents()["Security"]):
            w = [x for x in re.split(r"[^a-z0-9&]+", str(name).lower())
                 if x and x not in ("the", "inc", "corp", "co", "company", "group", "holdings", "&")]
            keys = set(w[:1])
            if "&" in str(name):                                  # Johnson & Johnson -> j&j
                parts = [x.strip() for x in str(name).split("&")]
                if len(parts) == 2 and parts[0] and parts[1]:
                    keys.add(f"{parts[0][0]}&{parts[1][0]}".lower())
            _NAME_WORDS[t] = keys
    t = (title or "").lower()
    if re.search(rf"(?<![a-z0-9]){re.escape(tk.lower())}(?![a-z0-9])", t):
        return True
    return any(k and (k in t if "&" in k else re.search(r"(?<![a-z0-9])" + re.escape(k), t)) for k in _NAME_WORDS.get(tk, ()))


def by_relevance(news: list, tk: str) -> list:
    """Notizie di un titolo in ordine di RILEVANZA: prima quelle che nominano la societa', poi le altre;
    a parita', le piu' recenti. Con un tetto (3 nel brief, 8 nel news score) i posti vanno prima ai
    fatti sulla societa', non agli articoli piu' recenti su altri."""
    by_time = sorted(news, key=lambda n: n.get("published") or "", reverse=True)
    return sorted(by_time, key=lambda n: not mentions(n.get("title"), tk))      # sort stabile


def prefilter(news: list) -> list:
    """Via il rumore dal titolo + tetto per titolo (prima le notizie che nominano la societa') e per
    settore (le piu' recenti)."""
    per_tk, per_sec, out = {}, {}, []
    ordered = sorted(news, key=lambda n: n.get("published") or "", reverse=True)
    rank = {}                                   # posizione di ogni notizia societaria nel suo titolo
    for tk in {n["ticker"] for n in ordered if n["category"] == "company" and n.get("ticker")}:
        for i, n in enumerate(by_relevance([n for n in ordered if n["category"] == "company"
                                            and n.get("ticker") == tk and not NOISE.search(n.get("title") or "")], tk)):
            rank[id(n)] = i
    for n in ordered:
        if NOISE.search(n.get("title") or ""):
            continue
        if n["category"] == "company" and n.get("ticker"):
            if rank.get(id(n), 0) >= MAX_PER_TICKER:
                continue
        if n["category"] == "sector" and n.get("sector"):
            per_sec[n["sector"]] = per_sec.get(n["sector"], 0) + 1
            if per_sec[n["sector"]] > MAX_PER_SECTOR:
                continue
        out.append(n)
    return out


def _batch_events(news: list, s: int, tier: str):
    part = news[s:s + NEWS_BATCH]
    lines = [" | ".join(str(x) if x else "-" for x in
                        (s + k, n["category"], n.get("sector"), n.get("ticker"), n.get("publisher"),
                         (n.get("title") or "")[:160], n.get("extra") if n["source"] == "edgar" else None))
             for k, n in enumerate(part)]
    prompt = EVENTS_PROMPT.format(gics=", ".join(GICS), max_events=25, items="\n".join(lines))
    res = llm.chat_json([{"role": "user", "content": prompt}], tier=tier, effort="low", max_tokens=5000,
                        tries=4, log=False)
    return res.get("events") if isinstance(res, dict) and isinstance(res.get("events"), list) else None


def _events(news: list) -> list | None:
    """Eventi dalle notizie: blocchi alternati sui due modelli, due code in parallelo.
    None se un blocco fallisce (brief su dati incompleti = niente brief)."""
    starts = list(range(0, len(news), NEWS_BATCH))
    queues = {"small": starts[0::2], "large": starts[1::2]}

    def run(tier):
        return [(s, _batch_events(news, s, tier)) for s in queues[tier]]
    with ThreadPoolExecutor(max_workers=2) as ex:
        results = [r for f in [ex.submit(run, t) for t in queues] for r in f.result()]
    out = []
    for s, evs in sorted(results, key=lambda x: x[0]):
        if evs is None:
            print(f"  eventi: blocco da {s} fallito ({llm.LAST_ERROR})")
            return None
        for e in evs:
            # il modello a volte mette nella lista una STRINGA invece di un evento {...}: si scarta (04/11 su GitHub
            # il brief si bloccava qui con AttributeError e la giornata restava senza brief)
            if not isinstance(e, dict):
                continue
            ids = [i for i in (e.get("ids") or []) if isinstance(i, int) and 0 <= i < len(news)]
            e["ids"] = ids
            e["sectors"] = [x for x in (e.get("sectors") or []) if x in GICS]
            e["urls"] = [news[i]["url"] for i in ids if news[i].get("url")][:3]
            out.append(e)
    return out


def _fmt_num(v, unit):
    return "-" if v is None else f"{'$' if unit == '$' else ''}{v:g}{unit if unit in ('%', 'k') else ''}"


def _fmt_macro(macro: list) -> str:
    rows = []
    for m in macro:
        if m.get("id") == "VIXCLS":
            continue          # FRED in ritardo (4/11: 16.61 mentre il VIX vero era 28.18): si usa il VIX del pannello ETF
        v, u = m["value"], m["unit"]
        ago = {k: None if m.get(k) is None else round(v - m[k], 2) for k in ("chg_1m", "chg_3m", "chg_1y")}
        when = m["date"][:7] + " (monthly)" if m["monthly"] else m["date"]
        rows.append(f"- {m['label']}: now {_fmt_num(v, u)}, 1 month ago {_fmt_num(ago['chg_1m'], u)}, "
                    f"3 months ago {_fmt_num(ago['chg_3m'], u)}, 1 year ago {_fmt_num(ago['chg_1y'], u)}; "
                    f"latest {when}")
    return "\n".join(rows)


def _fmt_etf(groups: list) -> str:
    rows = []
    for g in groups:
        for r in g["rows"]:
            name = f" ({r['name']})" if r.get("name") else ""
            vals = " ".join(f"{lbl} {r[k]:+g}" if r[k] is not None else f"{lbl} -"
                            for k, lbl in (("d1", "1D"), ("w1", "1W"), ("m1", "1M"), ("m3", "3M"),
                                           ("ytd", "YTD"), ("y1", "12M"), ("from_high", "fromHigh")))
            rows.append(f"- [{g['group']}] {r['ticker']}{name}: {vals}")
    # CLASSIFICHE gia' ordinate: confrontare a mano 30 righe portava a errori di segno (XLU +7.8 nel
    # mese letto come "fell 7.8%"). Ordinate, chi sale e chi scende e' esplicito.
    sectors = next((g["rows"] for g in groups if g["group"] == "SECTORS"), [])
    others = [r for g in groups if g["group"] not in ("SECTORS", "VOLATILITY") for r in g["rows"]]
    def rank(rs, k):
        return ", ".join(f"{r['ticker']} {r[k]:+g}" for r in sorted(rs, key=lambda r: -(r[k] or -1e9))
                         if r[k] is not None)
    rows.append("RANKINGS (best first):")
    for k, lbl in (("m1", "1M"), ("m3", "3M"), ("ytd", "YTD")):
        rows.append(f"- sectors by {lbl}: {rank(sectors, k)}")
    rows.append(f"- other ETFs by 1M: {rank(others, 'm1')}")
    rows.append(f"- other ETFs by YTD: {rank(others, 'ytd')}")
    return "\n".join(rows)


def _derived(macro: list) -> str:
    """Confronti tra serie gia' calcolati (il modello non deve fare conti): sono i collegamenti che
    rendono il brief utile, es. inflazione totale vs core = quanto pesa l'energia."""
    m = {x["id"]: x for x in macro}
    out = []
    def ago(sid, k):
        x = m.get(sid)
        return None if not x or x.get(k) is None else x["value"] - x[k]
    if "CPIAUCSL" in m and "CPILFESL" in m:
        gap = m["CPIAUCSL"]["value"] - m["CPILFESL"]["value"]
        y = ago("CPIAUCSL", "chg_1y"), ago("CPILFESL", "chg_1y")
        out.append(f"- headline CPI minus core CPI: {gap:+.2f} pt now"
                   + (f", {y[0] - y[1]:+.2f} pt 1 year ago" if None not in y else "")
                   + " (positive = energy/food push inflation above the core)")
    if m.get("DFF", {}).get("chg_3m") is not None:
        out.append(f"- Fed funds change over 3 months: {m['DFF']['chg_3m'] * 100:+.0f} bp; over 1 year: "
                   f"{m['DFF']['chg_1y'] * 100:+.0f} bp")
    for sid, lbl in (("DCOILWTICO", "WTI crude"), ("DTWEXBGS", "Dollar (broad)")):
        a = ago(sid, "chg_1y")
        if a:
            out.append(f"- {lbl} change over 1 year: {(m[sid]['value'] / a - 1) * 100:+.0f}%")
    return "\n".join(out)


NUM = re.compile(r"(?<![\w.])[-+]?\$?(\d+(?:\.\d+)?)")

HZ = {"1D": "d1", "1W": "w1", "1M": "m1", "3M": "m3", "YTD": "ytd", "12M": "y1"}
ETF_NUM = re.compile(r"([-+]?\d+(?:\.\d+)?)\s?%\s*(?:over\s+(?:the\s+)?(?:last\s+)?)?(1D|1W|1M|3M|YTD|12M)\b")


def check_etf(brief: dict, snap: dict) -> list:
    """Controllo MECCANICO (04/11): ogni "TICKER ... +x% 1M" deve essere proprio quel ticker a quell'orizzonte.
    Il numero si attacca al ticker solo se lo SEGUE direttamente (al massimo qualche parola, nessun altro numero in
    mezzo): "XLK fell 19.4% 1M", "(XLF -2.9% 1D)". Prima si attaccava all'ultimo ticker nominato e il rendimento di
    un portafoglio ("Contrarian +12.52% 1M" dopo XLRE) risultava sbagliato. Ritorna [{id, ticker, horizon, said,
    actual, note}] per le frasi sbagliate."""
    rows = {r["ticker"].replace("^", ""): r for g in snap.get("etf") or [] for r in g["rows"]}
    tks = "|".join(sorted(map(re.escape, rows), key=len, reverse=True))
    pat = re.compile(r"\b(" + tks + r")\b[^%\d]{0,30}?([-+–−]?\d+(?:\.\d+)?)\s?%\s*"
                     r"(?:over\s+(?:the\s+)?(?:last\s+|past\s+)?)?(1D|1W|1M|3M|YTD|12M)\b")
    bad = []
    for sid, (pos, text) in _sentences(brief).items():
        for m in pat.finditer(text):
            tk, hz = m.group(1), m.group(3)
            said = float(m.group(2).replace("–", "-").replace("−", "-"))
            actual = rows[tk].get(HZ[hz])
            if actual is None:
                continue
            words = text[m.start(1):m.start(2)].lower()
            neg = any(w in words for w in ("fell", "down", "drop", "lost", "slid", "slipped", "declin", "lag", "loss"))
            signed = m.group(2)[:1] in "+-–−"
            # senza segno ("XLF (2.9% 1D)") conta il valore: il segno lo dice il verbo, che qui non si legge bene
            if abs(said - actual) <= 0.051 or (said > 0 and (neg or not signed) and abs(-said - actual) <= 0.051):
                continue
            other = [h for h, k in HZ.items() if rows[tk].get(k) is not None and abs(abs(rows[tk][k]) - abs(said)) <= 0.051]
            bad.append({"id": sid, "ticker": tk, "horizon": hz, "said": said, "actual": actual,
                        "note": f"{tk} {hz} is {actual:+g}%, not {said:+g}%" + (f" ({said:+g}% is its {'/'.join(other)})" if other else "")})
    return bad


def _session(snap: dict) -> str:
    """Blocco LAST SESSION, SEMPRE (04/11: "dovrebbe essere incentrato piu' sulla giornata"): indici, settori
    migliori e peggiori della seduta, VIX aggiornato; "a big move" se |SPY 1D| >= 1.5%."""
    rows = {r["ticker"].replace("^", ""): r for g in snap.get("etf") or [] for r in g["rows"]}
    spy = (rows.get("SPY") or {}).get("d1")
    if spy is None:
        return ""
    size = "a BIG move" if abs(spy) >= 1.5 else ("a quiet session" if abs(spy) < 0.3 else "a normal session")
    sect = sorted((r for g in snap["etf"] if g["group"] == "SECTORS" for r in g["rows"] if r.get("d1") is not None),
                  key=lambda r: r["d1"])
    f = lambda r: f"{r['ticker']} {r['d1']:+g}%"
    idx = ", ".join(f(rows[t]) for t in ("SPY", "QQQ", "IWM", "SMH") if t in rows and rows[t].get("d1") is not None)
    vix = rows.get("VIX")
    return (f"LAST SESSION ({snap.get('market_asof')}) - {size}: {idx}. Worst sectors: {', '.join(map(f, sect[:3]))}. "
            f"Best sectors: {', '.join(map(f, sect[-3:][::-1]))}."
            + (f" VIX {vix['price']:g} ({vix['d1']:+g}% 1D)." if vix and vix.get("price") is not None else "") + "\n\n")


def check_numbers(brief: dict, prompt: str) -> list:
    """Numeri del brief che NON compaiono nei dati del prompt (inventati o calcolati dal modello).
    Controllo grossolano ma utile: non vede gli errori di segno, vede i numeri che non esistono."""
    have = set(NUM.findall(prompt))
    have |= {f"{float(x):g}" for x in have}
    have |= {str(round(float(x))) for x in list(have)}     # arrotondamento a intero ("VIX near 28" per 28.18)
    have |= {f"{round(float(x), 1):g}" for x in list(have)}  # e a un decimale ("above 3.3%" per 3.32)
    bad = []
    def walk(x):
        if isinstance(x, dict):
            for k, v in x.items():
                # parti scritte dal CODICE (VS THE PAST, fase, rischi, casi simili, big moves, fonti): numeri gia' calcolati
                if k not in ("history", "phase", "sectors", "risk_rows", "analogs", "big_moves", "src"):
                    walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
        elif isinstance(x, str):
            for n in NUM.findall(x):
                if n not in have and f"{float(n):g}" not in have and float(n) not in (1, 2, 3, 12):
                    bad.append(n)
    walk(brief)
    return sorted(set(bad), key=float)


# FATTI CALCOLATI DAL CODICE (04/11, punto 2): il modello sbagliava a LEGGERE ~300 numeri (colonna 3M presa per
# 1M, "energy leads" con XLE -2.7% nel mese, "short rates fall faster" con il 10Y sceso di piu'). Direzioni,
# classifiche, confronti tra serie, battuto/sotto SPY ed esposizioni dei portafogli li calcola il codice: il
# modello li trasforma in frasi. I numeri dei fatti sono nel prompt, quindi il controllo dei numeri li vede.
_FLAT = {"%": 0.03, "pt": 0.02, "k": 2.0}


def _dir(now, before, unit):
    if now is None or before is None:
        return None
    d = now - before
    tol = _FLAT.get(unit, abs(before) * 0.005)
    return "FLAT" if abs(d) <= tol else ("UP" if d > 0 else "DOWN")


def _macro_facts(macro: list, etf_rows: dict, asof: str = None) -> list:
    m = {x["id"]: x for x in macro}
    ago = lambda sid, k: None if sid not in m or m[sid].get(k) is None else round(m[sid]["value"] - m[sid][k], 2)
    out = []
    for x in macro:
        if x["id"] == "VIXCLS":
            continue
        v, u = x["value"], x["unit"]
        a1, a3, ay = ago(x["id"], "chg_1m"), ago(x["id"], "chg_3m"), ago(x["id"], "chg_1y")
        parts = [f"{_dir(v, a, u)} vs {lbl} ({_fmt_num(a, u)})" for a, lbl in ((a1, "a month ago"), (a3, "3 months ago"),
                                                                             (ay, "a year ago")) if a is not None]
        # significato della direzione, dove il modello sbagliava ("spread wider = more risk appetite")
        mean = {"BAMLH0A0HYM2": " (UP = wider spread = MORE credit stress, LESS risk appetite)",
                "T10Y2Y": " (DOWN = flatter curve)", "ICSA": " (DOWN = fewer layoffs)",
                "UMCSENT": " (DOWN = gloomier households)"}.get(x["id"], "")
        out.append(f"- {x['label']} {_fmt_num(v, u)}: " + ", ".join(parts) + mean)
    if all(k in m for k in ("DGS2", "DGS10")) and None not in (ago("DGS2", "chg_1m"), ago("DGS10", "chg_1m")):
        d2 = round(m["DGS2"]["value"] - ago("DGS2", "chg_1m"), 2)
        d10 = round(m["DGS10"]["value"] - ago("DGS10", "chg_1m"), 2)
        more = "the 10Y moved MORE than the 2Y" if abs(d10) > abs(d2) else "the 2Y moved MORE than the 10Y"
        out.append(f"- Over the month: 2Y {d2:+g} pt, 10Y {d10:+g} pt -> {more}")
    vix = etf_rows.get("VIX")
    if vix and vix.get("price") is not None:
        out.append(f"- VIX (live, last close) {vix['price']:g}: {vix['d1']:+g}% 1D, {vix['m1']:+g}% 1M (UP = more fear)")
    return out


def _etf_facts(groups: list, rows: dict) -> list:
    sect = next((g["rows"] for g in groups if g["group"] == "SECTORS"), [])
    spy = rows.get("SPY") or {}
    f = lambda r, k: f"{r['ticker']} {r[k]:+g}%"
    out = []
    for k, lbl in (("d1", "1D (last session)"), ("w1", "1W"), ("m1", "1M"), ("ytd", "YTD")):
        ok = sorted((r for r in sect if r.get(k) is not None), key=lambda r: -r[k])
        if ok:
            out.append(f"- Sectors {lbl}: best {', '.join(f(r, k) for r in ok[:3])}; worst {', '.join(f(r, k) for r in ok[-3:][::-1])}")
    if spy.get("d1") is not None:
        up = [r for r in sect if (r.get("d1") or 0) > spy["d1"]]
        pos = [r for r in sect if (r.get("d1") or 0) > 0]
        out.append(f"- Last session SPY {spy['d1']:+g}%: sectors better than SPY {', '.join(f(r, 'd1') for r in up) or 'none'}; "
                   f"sectors UP on the day: {', '.join(f(r, 'd1') for r in pos) or 'NONE - every sector fell, the best only fell less'}")
    if spy.get("m1") is not None:
        beat = [r for r in sect if r.get("m1") is not None and r["m1"] > spy["m1"]]
        out.append(f"- Over 1M SPY {spy['m1']:+g}%: sectors above SPY {', '.join(f(r, 'm1') for r in beat) or 'none'}; "
                   f"below SPY {', '.join(f(r, 'm1') for r in sect if r.get('m1') is not None and r not in beat) or 'none'}")
    corr = sorted((r for g in groups if g["group"] != "VOLATILITY" for r in g["rows"]
                   if r.get("from_high") is not None and r["from_high"] <= -10), key=lambda r: r["from_high"])
    if corr:
        out.append("- At least 10% below the 12-month high (correction): " + ", ".join(f"{r['ticker']} {r['from_high']:+g}%" for r in corr))
    for g in groups:
        if g["group"] in ("INDICES", "BONDS", "COMMODITIES & FX", "INTERNATIONAL"):
            out.append(f"- {g['group']} (1D / 1W / 1M %): " + ", ".join(f"{r['ticker']} {r['d1']:+g} / {r['w1']:+g} / {r['m1']:+g}"
                                                      for r in g["rows"] if None not in (r.get("d1"), r.get("w1"), r.get("m1"))))
    return out


def _pf_facts(pf: list, rows: dict, snap: dict) -> list:
    by_sector = {r.get("name"): r for g in snap.get("etf") or [] if g["group"] == "SECTORS" for r in g["rows"]}
    spy = pf[0].get("spy_m1") if pf else None
    spy1 = pf[0].get("spy_d1") if pf else None
    out = []
    # ordinati per la SEDUTA (il brief e' della giornata); il mese resta come contesto
    for p in sorted(pf, key=lambda p: -(p["d1"] if p.get("d1") is not None else -1e9)):
        n = p["name"].split("—")[0].strip()
        if p.get("m1") is None:
            continue
        day = "" if p.get("d1") is None or spy1 is None else \
            f"last session {p['d1']:+g}% ({'BETTER' if p['d1'] > spy1 else 'WORSE'} than SPY {spy1:+g}%); "
        vs = "" if spy is None else (f", BEAT SPY ({spy:+g}%)" if p["m1"] > spy else f", BELOW SPY ({spy:+g}%)")
        secs = []
        for name, w in (p.get("sectors") or [])[:2]:
            e = by_sector.get(name)
            secs.append(f"{name} {w}%" + (f" ({e['ticker']} {e['d1']:+g}% 1D, {e['m1']:+g}% 1M)"
                                          if e and None not in (e.get("d1"), e.get("m1")) else ""))
        out.append(f"- {n}: {day}1M {p['m1']:+g}%{vs}"
                   + (f"; since start {p['real']:+g}%" if p.get("real") is not None else "")
                   + f"; largest sectors {', '.join(secs) or '-'}")
    # solo i 5 migliori e i 5 peggiori della seduta: il brief ne racconta 2-4, e con tutti e 19 il prompt superava
    # il limite di Groq (circa 4300 token + 4000 di risposta oltre gli 8000 al minuto)
    return out if len(out) <= 10 else out[:5] + ["- ..."] + out[-5:]


def facts(snap: dict) -> dict:
    rows = {r["ticker"].replace("^", ""): r for g in snap.get("etf") or [] for r in g["rows"]}
    return {"macro": "\n".join(_macro_facts(snap["macro"], rows, snap.get("market_asof"))),
            "etf": "\n".join(_etf_facts(snap["etf"], rows)),
            "portfolios": "\n".join(_pf_facts(snap.get("portfolios") or [], rows, snap))}


def _fmt_pf(pf: list) -> str:
    f = lambda v: "-" if v is None else f"{v:+g}%"
    rows = []
    for p in sorted(pf, key=lambda p: -(p["real"] if p["real"] is not None else -1e9)):
        sec = ", ".join(f"{k} {w}%" for k, w in (p.get("sectors") or [])[:4])
        rows.append(f"- {p['name'].split('—')[0].strip()} ({p['category']}): 1M {f(p.get('m1'))}, "
                    f"since start {f(p['real'])}; sectors {sec or '-'}")
    return "\n".join(rows)


def _fmt_events(events: list, top_n: int = TOP_EVENTS) -> str:
    """Eventi per categoria: i piu' importanti e i piu' coperti (n titoli) per primi."""
    top = sorted(events, key=lambda e: (-int(e.get("importance") or 0), -len(e.get("ids") or [])))[:top_n]
    out = []
    for cat in ("macro", "markets", "geopolitics", "commodities", "sector", "company"):
        evs = [e for e in top if e.get("category") == cat]
        if not evs:
            continue
        out.append(f"{cat.upper()}:")
        out += [f"- [{e.get('importance')}, n={len(e.get('ids') or [])}] {e.get('event')}"
                + (f" (sectors: {', '.join(e['sectors'])})" if e.get("sectors") else "")
                + (f" (tickers: {', '.join(e['tickers'])})" if e.get("tickers") else "") for e in evs]
    return "\n".join(out)


# VERIFICA del brief (dal 29/10): il 120b in "medium" scrive numeri VERI attaccati alla cosa sbagliata o
# con la direzione sbagliata (28/10: il +55.6% YTD di XLE dato all'S&P 500, XLU/XLP "down YTD" a +2.5% e
# +14.4%, XLY "flat" a +5.9%). check_numbers non li vede (i numeri esistono). Una chiamata che confronta le
# frasi con la tabella li trova (verificato sul 28/10: tutti). "high" non sta negli 8000 token al minuto.
# Tre gruppi di frasi, ognuno con i SOLI dati che gli servono (un prompt unico non lascia spazio al
# ragionamento) ma con TUTTI i dati che aveva chi ha scritto (senza, segnala come nuovi numeri veri).
VERIFY_PROMPT = """You are a strict FACT-CHECKER. Below are market DATA and sentences written from it.
The FACTS blocks are computed by the tool and true: a sentence that contradicts a FACT (direction, ranking,
"more than", beat/below SPY) is WRONG.
Check EVERY sentence against the data, mechanically:
1. ATTRIBUTION: every number must belong to the thing the sentence attaches it to (ticker, series, period).
   A YTD return of one ETF given as the index's or the S&P 500's is WRONG.
2. DIRECTION: fell, down, lag, underperform, weak, flat, under pressure, rose, beat, lead must agree with the
   signs and comparisons in the data ("down YTD" with a positive YTD is WRONG; "underperformed the market"
   is WRONG if the return is above SPY's for that period; "flat" is WRONG for +5.9%).
3. CLAIMS ABOUT A GROUP must hold for the group ("commodities under pressure" is WRONG if oil is up).
4. CLOSE vs HEADLINES: a move taken from a headline that contradicts the close in the FACTS is WRONG ("the dollar
   firmed" with UUP 1D negative; "yields rose" with TLT or IEF 1D positive: bond ETF up = yields down; short-term
   yields "rose" or "fell" with SHY 1D 0 = they were unchanged). A sentence
   saying a central bank rate HIKE lifted or boosted stocks is WRONG: write what the FACTS show (e.g. long yields fell).
5. COMPUTED NUMBERS: a difference, change in basis points, ratio or rounding of numbers in the data that is
   not itself in the data is WRONG (e.g. "25 bp higher" when only the two rates are given).
NOT errors - leave them: numbers that are not about the data (they come from the day's news), thresholds
to monitor ("oil above $110"), style and opinions. MONTHLY macro series in the data (jobs, unemployment, inflation) are
OLD releases: a newer release reported in the HEADLINES (e.g. this month's payrolls) is RIGHT - never replace it with
the older monthly value. Leave out the sentences that are right.

DATA:
{data}

SENTENCES (id: text; bullets are "lead || text"):
{sentences}

Reply ONLY with JSON: {{"errors": [{{"id": sentence id, "problem": what is wrong in a few words,
"lead": the corrected lead (bullets only, it must agree with the corrected text),
"text": the corrected text, using only numbers from the data}}]}}
"""
VERIFY_MAX_TOKENS = 4000
# sezioni a punti {lead, text}: formato 2 (day, past, etf) e formato 3 (moved, risks, opportunities)
BULLETS = ("day", "moved", "since", "week", "macro", "past", "etf", "risks", "opportunities", "portfolios")


def _sentences(brief: dict) -> dict:
    """{id: (posizione nel brief, testo da verificare)}. Posizione: (sezione, indice) per i punti
    {lead, text}, ("news", chiave) / ("news", "sectors", i) / ("watch", i) / ("headline",) per le frasi."""
    out = {}
    for sec in BULLETS:
        for i, x in enumerate(brief.get(sec) or []):
            if isinstance(x, dict):
                out[f"{sec}{i + 1}"] = ((sec, i), f"{x.get('lead')} || {x.get('text')}")
    for i, x in enumerate(brief.get("themes") or []):
        if isinstance(x, dict):
            out[f"theme{i + 1}"] = (("themes", i), f"{x.get('theme')}: {x.get('text')}")
    if brief.get("headline"):
        out["headline"] = (("headline",), brief["headline"])
    nw = brief.get("news") or {}
    for k in ("macro", "markets", "geopolitics"):
        if nw.get(k):
            out[f"news_{k}"] = (("news", k), nw[k])
    for i, x in enumerate(nw.get("sectors") or []):
        out[f"sector{i + 1}"] = (("news", "sectors", i), f"{x.get('sector')}: {x.get('text')}")
    for i, w in enumerate(brief.get("watch") or []):
        out[f"watch{i + 1}"] = (("watch", i), w)
    return out


def _apply_fix(brief: dict, pos: tuple, err: dict) -> tuple:
    """Applica una correzione nella posizione `pos`; ritorna (prima, dopo) per lo storico."""
    text = (err.get("text") or "").strip()
    if not text:
        return None
    if pos[0] == "themes":
        x = brief["themes"][pos[1]]
        th = x.get("theme") or ""
        if text.startswith(th + ":"):
            text = text[len(th) + 1:].strip()
        before, x["text"] = x.get("text"), text
        return before, text
    if pos[0] in BULLETS:
        x = brief[pos[0]][pos[1]]
        before = f"{x.get('lead')} || {x.get('text')}"
        x["text"] = text
        if (err.get("lead") or "").strip():
            x["lead"] = err["lead"].strip()
        return before, f"{x['lead']} || {x['text']}"
    if pos == ("headline",):
        before, brief["headline"] = brief["headline"], text
    elif pos[0] == "news" and len(pos) == 2:
        before, brief["news"][pos[1]] = brief["news"][pos[1]], text
    elif pos[0] == "news":
        x = brief["news"]["sectors"][pos[2]]
        sec = x.get("sector") or ""
        if text.startswith(sec + ":"):               # la frase verificata era "Settore: testo"
            text = text[len(sec) + 1:].strip()
        before, x["text"] = x.get("text"), text
    else:
        before, brief["watch"][pos[1]] = brief["watch"][pos[1]], text
    return before, text


def fact_check(brief: dict, snap: dict, mom: str, hints: list = None, ctx: dict = None) -> dict:
    """Verifica il brief contro i dati e corregge SUL POSTO le frasi sbagliate. Mai bloccante: un gruppo
    che fallisce resta com'era (elencato in 'failed'). Ritorna {fixes: [...], failed: [...]}."""
    sent = _sentences(brief)
    pf = snap["portfolios"]
    p0 = pf[0] if pf else {}
    sg = lambda v: "-" if v is None else f"{v:+g}%"
    etf = _fmt_etf(snap["etf"])
    macro = (f"MACRO (value now, 1 month ago, 3 months ago, 1 year ago):\n{_fmt_macro(snap['macro'])}\n"
             f"Comparisons already computed:\n{_derived(snap['macro']) or '-'}")
    sect_etf = "\n".join(l for l in etf.split("\n") if "[SECTORS]" in l or "SPY:" in l or l.startswith("- sectors"))
    fx = facts(snap)
    macro += f"\nMACRO FACTS (computed, true):\n{fx['macro']}"
    etf_rows = etf.split("RANKINGS")[0].strip()      # le classifiche sono gia' nei FATTI
    hh = brief.get("history") or {}
    hl = [f"- {x}" for x in (hh.get("rare") or [])] + ([f"- {hh['note']}"] if hh.get("note") else [])
    ctx = ctx or {}
    if brief.get("format") == 3:
        # formato 3: i dati macro del giorno vengono dai TITOLI (FRED e' indietro), quindi il controllo li deve vedere
        # + le righe ETF di indici, bond, commodities (5/11: GLD +0.8% 1D era vero e la verifica l'aveva tolto)
        mk = "\n".join(l for l in fx["etf"].split("\n")
                       if l.startswith(("- INDICES", "- BONDS", "- COMMODITIES", "- INTERNATIONAL")))
        macro = ("MACRO (FRED, each with its own date; monthly series are OLD releases):\n" + ctx.get("macro", "")
                 + "\nETF FACTS (computed, true; 1D / 1W / 1M %):\n" + mk
                 + "\nMARKET HEADLINES of the session (their numbers are data):\n" + ctx.get("headlines", ""))
    groups = {
        "macro": (macro, lambda k: k.startswith("macro") or k == "news_macro"),
        "outlook": (f"{_session(snap)}MARKET PHASE: {ctx.get('phase', '')}\nRISK DASHBOARD (computed, true):\n"
                    f"{ctx.get('risks', '')}\nAFTER SIMILAR SITUATIONS (computed, true):\n{ctx.get('analogs', '') or '-'}\n"
                    f"SECTORS (computed, true):\n{ctx.get('sectors', '')}\nETF FACTS (computed, true):\n{fx['etf']}\n"
                    f"HEADLINES ON RISKS (their numbers are data):\n{ctx.get('rheads', '')}",
                    lambda k: k.startswith(("risks", "opportunities"))),
        "past": ("HISTORY (computed, true):\n" + "\n".join(hl), lambda k: k.startswith("past")),
        # mercati: tabella ETF senza classifiche + FATTI, il macro solo come FATTI (prima ~8500 token: HTTP 413)
        "markets": (f"{_session(snap)}" + ("RARE vs THE PAST (computed, true):\n" + "\n".join(hl) + "\n" if hl else "")
                    + f"ETF RETURNS %:\n{etf_rows}\nETF FACTS (computed, true):\n{fx['etf']}\n"
                    f"MACRO FACTS (computed, true):\n{ctx.get('macro') or fx['macro']}\nSECTOR MOMENTUM 12-1: {mom or '-'}"
                    + (f"\nSTOCKS OF THE SESSION (computed, true):\n{ctx['movers']}\nMARKET HEADLINES (their numbers are data):\n"
                       f"{ctx['headlines']}" if ctx.get("headlines") else ""),
                    lambda k: k.startswith(("etf", "sector", "watch", "day", "theme", "moved")) or k in ("headline", "news_markets",
                                                                             "news_geopolitics")),
        "portfolios": (f"PORTFOLIO FACTS (computed, true):\n{fx['portfolios']}\nSECTOR ETFs %:\n{sect_etf}\n"
                       f"SECTOR MOMENTUM 12-1: {mom or '-'}", lambda k: k.startswith("portfolios")),
    }
    fixes, failed = [], []
    for g, (data, pick) in groups.items():
        ids = [k for k in sent if pick(k)]
        if not ids:
            continue
        known = [b for b in (hints or []) if b["id"] in ids]
        hint = ("\nKNOWN ERRORS (found mechanically, these sentences MUST be fixed):\n"
                + "\n".join(f"- {b['id']}: {b['note']}" for b in known)) if known else ""
        pr = VERIFY_PROMPT.format(data=data, sentences="\n".join(f"{k}: {sent[k][1]}" for k in ids) + hint)
        # prompt + risposta nel limite di 8000 token al minuto (~2.5 caratteri per token, misurato 28/10)
        mt = int(min(VERIFY_MAX_TOKENS, 7900 - len(pr) / 2.5))
        res = llm.chat_json([{"role": "user", "content": pr}], tier="large", max_tokens=mt, tries=3)
        if not isinstance(res, dict):
            print(f"  verifica brief [{g}]: fallita ({llm.LAST_ERROR}), frasi lasciate com'erano")
            failed.append(g)
            continue
        for err in res.get("errors") or []:
            if not isinstance(err, dict) or err.get("id") not in ids:
                continue
            done = _apply_fix(brief, sent[err["id"]][0], err)
            if done and done[0] != done[1]:
                fixes.append({"id": err["id"], "problem": err.get("problem"), "before": done[0], "after": done[1]})
    return {"fixes": fixes, "failed": failed}


def _drop(brief: dict, bad: list) -> list:
    """Toglie i punti ancora sbagliati dopo la correzione (meglio un punto in meno che un numero falso). Il titolo
    sbagliato si sostituisce con la prima frase giusta dei mercati."""
    pos = {k: v[0] for k, v in _sentences(brief).items()}
    out, rm = [], {}
    for b in bad:
        p = pos.get(b["id"])
        if not p or b["id"] in [o["id"] for o in out]:
            continue
        out.append(b)
        if p[0] in BULLETS + ("themes",):
            rm.setdefault(p[0], set()).add(p[1])
        elif p == ("headline",):
            ok = [x for x in (brief.get("day") or brief.get("etf") or []) if isinstance(x, dict)]
            brief["headline"] = f"{ok[0]['lead']}: {ok[0]['text']}" if ok else None
        elif p[0] == "news" and len(p) == 2:
            brief["news"][p[1]] = None
        elif p[0] == "news":
            rm.setdefault("sectors", set()).add(p[2])
        elif p[0] == "watch":
            rm.setdefault("watch", set()).add(p[1])
    for sec, idx in rm.items():
        if sec == "sectors":
            brief["news"]["sectors"] = [x for i, x in enumerate(brief["news"]["sectors"]) if i not in idx]
        else:
            brief[sec] = [x for i, x in enumerate(brief[sec]) if i not in idx]
    return out


def _plain(o):
    """numeri e booleani di numpy/pandas nelle parti calcolate (brief_facts) -> tipi JSON"""
    return o.item() if hasattr(o, "item") else str(o)


def context3(snap: dict) -> dict:
    """Tutti i dati del brief formato 3 (calcolati, senza LLM): servono a chi scrive e a chi controlla."""
    asof = snap["market_asof"]
    heads = bf.market_headlines(snap["news"], asof, NOISE)
    rheads = [h for h in heads if bf.RISK.search(h["title"])][:20]
    mc, rd, an = bf.macro_changes(snap["macro"]), bf.risk_dashboard(asof), bf.analogs(asof)
    ph, se, bm = bf.phase(asof), bf.sectors_line(snap), bf.big_moves(snap)
    spy = next((r.get("d1") for g in snap.get("etf") or [] for r in g["rows"] if r["ticker"] == "SPY"), 0) or 0
    ctx = {"macro": "\n".join(mc["lines"]), "headlines": bf.fmt_headlines(heads), "movers": bf.fmt_movers(bm),
           "phase": ph["label"] + "\n" + "\n".join(f"- {x}" for x in ph["lines"]), "risks": "\n".join(rd["lines"]),
           "analogs": "\n".join(an["lines"]), "sectors": "\n".join(f"- {x}" for x in se["lines"]),
           "rheads": bf.fmt_headlines(rheads)}
    return {"asof": asof, "session": _session(snap), "fx": facts(snap), "hist": history_facts(snap), "heads": heads,
            "rheads": rheads, "mc": mc, "rd": rd, "an": an, "ph": ph, "se": se, "bm": bm, "spy": spy, "ctx": ctx,
            "mom": ", ".join(f"{i + 1}. {k} {v:+g}%" for i, (k, v) in enumerate(snap.get("sector_mom121") or []))}


# CONTROLLO CON UN ALTRO MODELLO (07/11): la verifica fatta dallo stesso gpt-oss che scrive ne ripeteva gli errori
# (sul 6/11 ha rimesso i payrolls di settembre al posto di +165k, ha scritto "Financials outperformed" con XLF -0.6%
# contro SPY +0.3%) e non vedeva "gold" in rialzo con GLD -0.8%. Gemini vede TUTTI i dati in una chiamata (nessun
# limite di 8000 token al minuto) e propone la correzione; le frasi corrette si ricontrollano, quelle ancora sbagliate
# si tolgono.
REVIEW_PROMPT = """You are a strict FACT-CHECKER of a daily market brief. Below are the DATA the writer had and the
SENTENCES it wrote. Computed blocks are TRUE.

Flag a sentence ONLY if the data CONTRADICTS it:
1. a number that is wrong or attached to the wrong thing (ticker, series, horizon 1D/1W/1M/3M/YTD, portfolio)
2. a direction that is wrong: rose/fell, up/down, gained/slipped, lifted, beat/lagged, outperformed/underperformed,
   best/worst, "led" - check it against the 1D column for the session, or the horizon the sentence names
3. a claim about a group that does not hold (e.g. "lifting yields, the dollar and gold" when gold fell)
4. a lead or conclusion stronger than its numbers (e.g. "tend to recover" when the 1-week and 1-month medians are
   negative; "multi-year high" with no such data)
5. a cause that no headline reports, or a move tied to a cause the headlines do not tie it to
NOT errors: numbers or facts reported in the HEADLINES (they are newer than the data: e.g. this month's payrolls
beat the old monthly FRED value); rounding (4.42 -> 4.4); style; missing information.

For each WRONG sentence give the corrected sentence, using only the data. Bullets are "lead || text": give both.
Reply ONLY with JSON: {{"errors": [{{"id": ..., "problem": "...", "evidence": "the data line that contradicts it",
"lead": "corrected lead (bullets only)", "text": "corrected text"}}]}}  ({{"errors": []}} if all are right)

DATA:
{data}

SENTENCES (id: text):
{sentences}
"""


def _review_data(snap: dict, C: dict) -> str:
    fx, ctx, hist = C["fx"], C["ctx"], C["hist"]
    etf_rows = _fmt_etf(snap["etf"]).split("RANKINGS")[0].strip()
    return (f"{C['session']}ETF RETURNS % (1D = the session):\n{etf_rows}\nETF FACTS:\n{fx['etf']}\n\n"
            f"MACRO (FRED, each with its date; monthly series are OLD releases):\n{ctx['macro']}\n\n"
            f"MARKET HEADLINES of the session:\n{ctx['headlines']}\n\nSTOCKS OF THE SESSION:\n{ctx['movers']}\n\n"
            f"MARKET PHASE: {ctx['phase']}\nRISK DASHBOARD:\n{ctx['risks']}\n"
            f"AFTER SIMILAR SITUATIONS:\n{ctx['analogs'] or '-'}\nSECTORS:\n{ctx['sectors']}\n"
            + ("RARE vs THE PAST:\n" + "\n".join(hist["lines"]) + "\n" if hist.get("lines") else "")
            + (f"EARNINGS DUE IN THE NEXT DAYS (company calendar):\n{ctx['earnings']}\n" if ctx.get("earnings") else "")
            + f"\nPORTFOLIO FACTS:\n{fx['portfolios']}")


def review(brief: dict, snap: dict, C: dict, ids: list = None) -> list | None:
    """Errori trovati da Gemini: [{id, problem, evidence, lead, text}]. None se la chiamata fallisce."""
    sent = _sentences(brief)
    ids = [k for k in sent if ids is None or k in ids]
    if not ids:
        return []
    pr = REVIEW_PROMPT.format(data=_review_data(snap, C), sentences="\n".join(f"{k}: {sent[k][1]}" for k in ids))
    res = llm.chat_json([{"role": "user", "content": pr}], tier="large", model=llm.GEMINI_CHECK,
                        max_tokens=32000, tries=3, timeout=300)
    if not isinstance(res, dict):
        return None
    return [e for e in (res.get("errors") or []) if isinstance(e, dict) and e.get("id") in ids]


def gemini_check(brief: dict, snap: dict, C: dict, only: tuple = None) -> dict | None:
    """Controllo + correzione + ricontrollo delle frasi corrette; quelle ancora sbagliate si tolgono.
    None se Gemini non risponde (si usa allora la verifica di prima)."""
    sent = _sentences(brief)
    found = review(brief, snap, C, ids=[k for k in sent if k.startswith(only)] if only else None)
    if found is None:
        return None
    fixes = []
    for err in found:
        done = _apply_fix(brief, sent[err["id"]][0], err)
        fixes.append({"id": err["id"], "problem": err.get("problem"), "evidence": err.get("evidence"),
                      "before": done[0] if done else sent[err["id"]][1], "after": done[1] if done else None})
    again = review(brief, snap, C, ids=[f["id"] for f in fixes if f["after"]]) if fixes else []
    still = [{"id": e["id"], "note": e.get("problem")} for e in (again or [])]
    no_fix = [{"id": f["id"], "note": f["problem"]} for f in fixes if not f["after"]]
    dropped = _drop(brief, still + no_fix)
    return {"checker": llm.GEMINI_CHECK, "fixes": fixes, "recheck_failed": again is None, "dropped": dropped,
            "failed": []}


def _ids_from_text(x: dict):
    """Il modello a volte scrive le fonti nel testo ("(ids [4,21])", "(id 3)") invece che nella chiave ids: le
    recupera e le toglie dal testo (11/11: l'edizione weekend perdeva tutti i punti per "nessuna fonte")."""
    pat = re.compile(r"\s*\((ids?|headlines?)?\s*:?\s*(\[)?\s*(\d+(?:\s*,\s*\d+)*)\s*\]?\s*\)", re.I)
    found = []

    def take(m):
        nums = [int(i) for i in re.split(r"\s*,\s*", m.group(3))]
        # senza "id" ne' parentesi quadre solo numeri piccoli come quelli dei titoli: "(2026)" e' un anno, resta
        if not m.group(1) and not m.group(2) and max(nums) > 60:
            return m.group(0)
        found.extend(nums)
        return ""
    x["text"] = pat.sub(take, x.get("text") or "").strip()
    if found and not x.get("ids"):
        x["ids"] = found


def _prev_brief(day: str, asof: str):
    """Il brief precedente se racconta la STESSA seduta (weekend, festivo): (giorno, brief). Altrimenti None."""
    import glob
    days = sorted(os.path.basename(f)[:10] for f in glob.glob(os.path.join(BRIEF_DIR, "20??-??-??.json")))
    for d in reversed([x for x in days if x < day]):
        try:
            prev_asof = json.load(open(os.path.join(DAILY_DIR, f"{d}.json"), encoding="utf-8")).get("market_asof")
            out = json.load(open(os.path.join(BRIEF_DIR, f"{d}.json"), encoding="utf-8"))
        except Exception:
            continue
        return (d, out) if prev_asof == asof and out.get("brief") else None
    return None


WEEKEND_MIN_HEADLINES = 5                      # meno titoli nuovi: si riusa il brief precedente
# EDIZIONE WEEKEND: spenta l'11/11 ("non voglio sprecare token, sospendi l'LLM quando il mercato e' fermo"), RIACCESA il
# 21/12 per la pagina nuova del lunedi' (e del giorno dopo una festa, export_daily.plan): stessi dati della seduta, punto
# sul mercato rifatto sui titoli del weekend. Una sola chiamata in piu' a settimana: il sabato e' una seduta nuova e i
# giri di recupero trovano il brief gia' fatto. False = si riusa sempre il brief precedente, nessuna chiamata.
WEEKEND_EDITION = True


def _save(out: dict, out_path: str, path: str, snap: dict) -> dict:
    os.makedirs(BRIEF_DIR, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1, default=_plain)
    snap["brief"] = out
    with open(path, "w", encoding="utf-8") as f:
        json.dump(snap, f, ensure_ascii=False, separators=(",", ":"), default=_plain)
    return out


def _weekend(day, path, out_path, snap, news, C, prev, t0, t1):
    """EDIZIONE WEEKEND: cosa e' successo dopo la chiusura e cosa guardare nella settimana; rischi e opportunita' del
    brief precedente (stessa seduta), parti calcolate ricalcolate. Pochi titoli nuovi = brief precedente riusato."""
    pd_, pout = prev
    asof = C["asof"]
    heads = bf.market_headlines(snap["news"], asof, NOISE, since=pout.get("generated"))
    if not WEEKEND_EDITION or len(heads) < WEEKEND_MIN_HEADLINES:
        print(f"  brief {day}: stessa seduta del {asof} e solo {len(heads)} titoli nuovi -> riuso il brief del {pd_}")
        return _save(dict(pout, day=day, reused_from=pd_, reused_note=f"no new session since the {pd_} brief"),
                     out_path, path, snap)
    C["heads"] = heads
    C["ctx"]["headlines"] = bf.fmt_headlines(heads)
    ea = bf.earnings_ahead(asof)
    earn = "\n".join(f"- {x['date']}: {x['ticker']} ({x['name']})" for x in ea) or "-"
    wk_prompt = WEEKEND_PROMPT.format(day=day, asof=asof, since=pout.get("generated"),
                                      headlines=C["ctx"]["headlines"], earnings=earn)
    res = llm.chat_json([{"role": "user", "content": wk_prompt}], tier="large",
                        max_tokens=int(min(BRIEF_MAX_TOKENS, 7900 - len(wk_prompt) / 2.5)), tries=4)
    if res is None:
        print(f"  brief: chiamata fallita ({llm.LAST_ERROR})")
        return None
    pb = pout["brief"]
    hist = C["hist"]
    hx = {"text": res.get("headline") or ""}
    _ids_from_text(hx)                         # "(ids 33,36)" anche nel titolo
    res["headline"] = re.sub(r"\s*\(?headlines?\s+\d+(?:\s*(?:,|and)\s*\d+)*\)?", "", hx["text"]).strip()
    brief = {"format": 3, "edition": "weekend", "since_brief": pd_, "headline": res.get("headline"),
             "since": res.get("since"), "week": res.get("week"),
             # stessa seduta: rischi e opportunita' del brief precedente restano validi; i portafogli si leggono dalla tabella
             "risks": pb.get("risks"), "opportunities": pb.get("opportunities"), "portfolios": [],
             "earnings_ahead": ea, "phase": C["ph"], "sectors": C["se"], "risk_rows": C["rd"]["rows"],
             "analogs": C["an"]["items"], "big_moves": C["bm"], "past": [],
             "history": {k: hist[k] for k in ("extreme", "what", "rare", "sessions", "vix_jumps", "note", "summary")},
             "news": {"sectors": []}}
    for k in BULLETS:
        if k in brief:
            brief[k] = [x for x in (brief.get(k) or []) if isinstance(x, dict) and x.get("text")]
    for k in BULLETS:
        for x in brief.get(k) or []:
            _ids_from_text(x)
    by_id = {h["id"]: h for h in heads}
    for k in ("since", "week"):
        keep = []
        for x in brief.get(k) or []:
            ids = [i for i in (x.pop("ids", None) or []) if isinstance(i, int) and i in by_id]
            x["src"] = [{"title": by_id[i]["title"], "url": by_id[i]["url"], "publisher": by_id[i]["publisher"]} for i in ids[:5]]
            x["n"] = len(ids)
            if ids or k == "week" or len(brief[k]) == 1:
                keep.append(x)
        brief[k] = keep
    t_ver = dt.datetime.now()
    C["ctx"]["earnings"] = earn
    verify = gemini_check(brief, snap, C, only=("headline", "since", "week")) if llm.has_gemini() else None
    if verify is None:
        verify = {"fixes": [], "failed": ["no checker"], "dropped": []}
    # controllo del codice: un punto nuovo che cita il rendimento di un ETF della seduta (gia' raccontata) si toglie.
    # Il 9/11 il controllore, correggendo "gold rose", ci aveva rimesso "GLD -0.8%" di venerdi'
    etfs = "|".join(sorted({r["ticker"].replace("^", "") for g in snap.get("etf") or [] for r in g["rows"]}, key=len, reverse=True))
    sess = re.compile(r"\b(" + etfs + r")\b[^.;]{0,25}?[-+–−]?\d+(?:\.\d+)?\s?%"            # "GLD fell 0.8%"
                      r"|[-+–−]?\d+(?:\.\d+)?\s?%\s*\(?\s*(" + etfs + r")\b")               # "fell 0.8% (GLD)"
    for k in ("since", "week"):
        gone = [x for x in brief.get(k) or [] if sess.search(f"{x.get('lead')} {x.get('text')}")]
        if gone:
            brief[k] = [x for x in brief[k] if x not in gone]
            verify.setdefault("dropped", []).extend({"id": k, "note": "quotes a move of the session already explained: "
                                                      + (x.get("lead") or "")} for x in gone)
    # numeri ammessi: il prompt del weekend + le parti calcolate della seduta (da cui vengono rischi e opportunita')
    known = "\n".join([wk_prompt, C["ctx"]["risks"], C["ctx"]["analogs"], C["fx"]["etf"], C["ctx"]["sectors"]])
    unverified = check_numbers(brief, known)
    t2 = dt.datetime.now()
    out = {"day": day, "generated": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
           "model": {t: llm.PROVIDERS[0]["models"][t] for t in ("small", "large")}, "model_used": llm.LAST_MODEL,
           "n_news": len(snap["news"]), "n_used": len(news), "n_events": 0,
           "seconds": {"events": 0, "brief": round((t_ver - t1).total_seconds()), "verify": round((t2 - t_ver).total_seconds())},
           "unverified_numbers": unverified, "verify": verify, "brief": brief, "events": []}
    from src.brief.brief_translate import translate        # italiano, come il brief della seduta
    out["it"] = translate(brief)
    _save(out, out_path, path, snap)
    print(f"  brief {day} (edizione weekend, stessa seduta del {asof}): {len(heads)} titoli nuovi dal brief del {pd_}, "
          f"{len(verify.get('fixes') or [])} frasi corrette" + (f"; numeri non trovati: {unverified}" if unverified else ""))
    return out


def build(day: str = None, reuse_events: bool = False) -> dict | None:
    day = day or _latest_day()
    if not day:
        print("  brief: nessun giorno in web/daily")
        return None
    path = os.path.join(DAILY_DIR, f"{day}.json")
    snap = json.load(open(path, encoding="utf-8"))
    t0 = dt.datetime.now()
    news = prefilter(snap["news"])
    out_path = os.path.join(BRIEF_DIR, f"{day}.json")
    events = []                                # formato 3: niente eventi raggruppati (~14 chiamate in meno al giorno)
    t1 = dt.datetime.now()
    C = context3(snap)
    asof, mom, session, fx, hist, heads = C["asof"], C["mom"], C["session"], C["fx"], C["hist"], C["heads"]
    rd, an, ph, se, bm, spy, ctx = C["rd"], C["an"], C["ph"], C["se"], C["bm"], C["spy"], C["ctx"]
    prev = _prev_brief(day, asof)
    if prev:                                   # nessuna seduta nuova dal brief precedente: edizione weekend
        return _weekend(day, path, out_path, snap, news, C, prev, t0, t1)
    if not llm.available():
        print("  brief: nessuna chiave LLM configurata")
        return None
    hblock = ("RARE vs THE PAST (computed by the tool, TRUE - quote it, do not recompute it):\n"
              + "\n".join(hist["lines"]) + "\n\n") if hist["extreme"] else ""
    mk_prompt = MOVED_PROMPT.format(day=day, session=session, asof=asof, etf=fx["etf"], macro=ctx["macro"],
                                    movers=ctx["movers"], history=hblock, headlines=ctx["headlines"],
                                    n_moved="2-3" if abs(spy) >= 1 or hist["extreme"] else "1-2")
    # prompt + risposta dentro gli 8000 token al minuto (~2.5 caratteri per token)
    markets = llm.chat_json([{"role": "user", "content": mk_prompt}], tier="large",
                            max_tokens=int(min(BRIEF_MAX_TOKENS, 7900 - len(mk_prompt) / 2.5)), tries=4)
    brief, nw_prompt = None, ""
    if markets is not None:
        day_text = "\n".join(f"- {x.get('lead')}: {x.get('text')}" for sec in ("moved", "macro")
                             for x in (markets.get(sec) or []) if isinstance(x, dict))
        nw_prompt = OUTLOOK_PROMPT.format(day=day, session=session, day_text=day_text or "-", phase_label=ph["label"],
                                          phase="\n".join(f"- {x}" for x in ph["lines"]), risks=ctx["risks"],
                                          analogs=ctx["analogs"] or "- none today (no similar extreme situation)",
                                          sectors=ctx["sectors"], rheads=ctx["rheads"] or "-",
                                          portfolios=fx["portfolios"])
        story = llm.chat_json([{"role": "user", "content": nw_prompt}], tier="large",
                              max_tokens=int(min(BRIEF_MAX_TOKENS, 7900 - len(nw_prompt) / 2.5)), tries=4)
        if story is not None:
            brief = {"format": 3, "headline": markets.get("headline"), "moved": markets.get("moved"),
                     "macro": markets.get("macro"), "risks": story.get("risks"),
                     "opportunities": story.get("opportunities"), "portfolios": story.get("portfolios"),
                     "phase": ph, "sectors": se, "risk_rows": rd["rows"], "analogs": an["items"], "big_moves": bm,
                     "past": [], "history": {k: hist[k] for k in ("extreme", "what", "rare", "sessions", "vix_jumps",
                                                                  "note", "summary")},
                     "news": {}}
    if brief is None:
        print(f"  brief: chiamata fallita ({llm.LAST_ERROR})")
        return None
    brief["news"] = {"sectors": []}
    for k in BULLETS:                          # le sezioni a punti devono essere liste di {lead, text}
        if k in brief:
            brief[k] = [x for x in (brief.get(k) or []) if isinstance(x, dict) and x.get("text")]
    # fonti: gli id citati diventano i titoli veri (la pagina li mostra al passaggio del mouse); una causa senza
    # nessun titolo dietro si toglie (meglio un punto in meno che una causa inventata)
    for k in BULLETS:                          # "(ids 10,14,19)" scritti nel testo invece che nella chiave ids
        for x in brief.get(k) or []:
            _ids_from_text(x)
    by_id = {h["id"]: h for h in heads}
    for k in ("moved", "since", "week", "macro", "risks"):
        keep = []
        for x in brief.get(k) or []:
            if "ids" not in x and x.get("src") is not None:    # copiato dal brief precedente: fonti gia' risolte
                keep.append(x)
                continue
            ids = [i for i in (x.pop("ids", None) or []) if isinstance(i, int) and i in by_id]
            x["src"] = [{"title": by_id[i]["title"], "url": by_id[i]["url"], "publisher": by_id[i]["publisher"]}
                        for i in ids[:5]]
            x["n"] = len(ids)
            if ids or k in ("risks", "week") or len(brief[k]) == 1:
                keep.append(x)
        brief[k] = keep
    t_ver = dt.datetime.now()
    mech = check_etf(brief, snap)
    verify = gemini_check(brief, snap, C) if llm.has_gemini() else None
    if verify is None:                         # niente Gemini (o non risponde): la verifica di prima, con gpt-oss
        verify = fact_check(brief, snap, mom, hints=mech, ctx=ctx)
    left = check_etf(brief, snap)              # ancora sbagliate dopo la correzione: si tolgono
    verify.update(mechanical=mech, dropped=(verify.get("dropped") or []) + _drop(brief, left))
    unverified = check_numbers(brief, mk_prompt + "\n" + nw_prompt)
    t2 = dt.datetime.now()
    out = {"day": day, "generated": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
           "model": {t: llm.PROVIDERS[0]["models"][t] for t in ("small", "large")},
           "model_used": llm.LAST_MODEL,             # chi ha risposto all'ultima chiamata (Groq o la riserva)
           "n_news": len(snap["news"]), "n_used": len(news), "n_events": len(events),
           "seconds": {"events": round((t1 - t0).total_seconds()), "brief": round((t_ver - t1).total_seconds()),
                       "verify": round((t2 - t_ver).total_seconds())},
           "unverified_numbers": unverified, "verify": verify, "brief": brief, "events": events}
    # ITALIANO (18/12): traduzione del testo gia' verificato, voce per voce con gli stessi numeri (brief_translate)
    from src.brief.brief_translate import translate
    out["it"] = translate(brief)
    os.makedirs(BRIEF_DIR, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1, default=_plain)
    snap["brief"] = out                        # la pagina lo mostra senza rigenerare l'export
    with open(path, "w", encoding="utf-8") as f:
        json.dump(snap, f, ensure_ascii=False, separators=(",", ":"), default=_plain)
    print(f"  brief {day}: {len(snap['news'])} notizie -> {len(news)} dopo il filtro -> {len(events)} eventi "
          f"-> brief ({out['seconds']['events']}s eventi, {out['seconds']['brief']}s brief, "
          f"{out['seconds']['verify']}s verifica: {len(verify['fixes'])} frasi corrette"
          + (f", gruppi non verificati {verify['failed']}" if verify["failed"] else "") + ")"
          + (f"; numeri non trovati nei dati: {unverified}" if unverified else ""))
    return out


ERR_FILE = os.path.join(BRIEF_DIR, "_last_error.json")


def _save_error(day):
    """Motivo del fallimento in un file che run_daily copia in llm_errors.json: senza, il giro su GitHub diceva
    solo "vedi il log dello step" e il motivo restava nel log di Actions (04/11: brief mancante, causa ignota)."""
    os.makedirs(BRIEF_DIR, exist_ok=True)
    with open(ERR_FILE, "w", encoding="utf-8") as f:
        json.dump({"day": day, "error": llm.LAST_ERROR,
                   "at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}, f, ensure_ascii=False)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--day")
    ap.add_argument("--reuse-events", action="store_true", help="riusa gli eventi gia' estratti per il giorno")
    a = ap.parse_args()
    try:
        ok = build(a.day, a.reuse_events)
    except Exception as ex:                    # un errore imprevisto: il motivo va in llm_errors come gli altri
        import traceback
        traceback.print_exc()
        llm.LAST_ERROR = f"{type(ex).__name__}: {ex}"
        ok = None
    if not ok:
        _save_error(a.day or _latest_day())
    elif os.path.exists(ERR_FILE):
        os.remove(ERR_FILE)
    raise SystemExit(0 if ok else 1)   # 1 = niente brief: run_daily lo segnala come WARN
