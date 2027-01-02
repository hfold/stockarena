"""
export_portfolio.py — Genera web/portfolios.json per la sezione portfolio del frontend.

Per ogni portafoglio: titoli attuali e usciti, e la serie "live" del CONTO (21/12, src.portfolio.account: $100.000,
meta' del capitale divisa fra le posizioni aperte a ogni ingresso o uscita) contro il benchmark, dagli ingressi e
dalle uscite del forward test reale (portfolio_state_<id>.json). Accanto, la media delle operazioni contro il
benchmark comprato e venduto negli stessi giorni (perf_live.trades).

Prezzi dal PRICE CACHE (immune ai glitch di rete): niente download fragili qui.
"""
import json
import os

import numpy as np
import pandas as pd

from src.paths import data, web, WEB_DIR
from src.rank import price_cache
from src.portfolio import account as acc
from src.export.texts_it import PORTFOLIO_IT

OUT = web("portfolios.json")


def _load_sectors() -> dict:
    """Mappa ticker -> settore GICS da sp500_constituents.csv. I constituents usano il punto per
    le dual-class (BRK.B); normalizzo a trattino (BRK-B) per allineare a cache/ranking."""
    p = data("sp500_constituents.csv")
    if not os.path.exists(p):
        return {}
    df = pd.read_csv(p)
    return {sym.replace(".", "-"): sec for sym, sec in zip(df["Symbol"], df["GICS Sector"])}


SECTOR = _load_sectors()
# gli ETF di settore di ETF MOMENTUM hanno il settore che replicano (colonna SECTOR, composizione)
from src.portfolio.sector_etf_portfolio import ETF_SECTOR as _ETF_SECTOR, OTHER_ETF_LABEL as _OTHER_ETF
SECTOR.update(_ETF_SECTOR)
SECTOR.update({t: lab for t, lab in _OTHER_ETF.items() if t not in SECTOR})   # gli ETF multi-asset (SPY resta senza)

# aspetti dei portafogli AI (src.brief.release_score): il modello copia numeri e fatti dall'8-K, il codice li confronta
AI_ASPECTS = (" (aspects read: results vs estimates, outlook, margins, buybacks and dividends, deals, legal, "
              "management; news already announced earlier does not count)")

# Metadati dei portafogli per il frontend. tickers/benchmark/start allineati a src/portfolio/portfolio.py.
PORTFOLIOS = [
    {
        "id": "core", "name": "BALANCED BEST — Top Scores, No Weak Spot", "benchmark": "SPY",
        "desc": {
            "philosophy": "The best of the Arena ranking (by overall score) among the names with <b>no "
                "weak spot</b>: every one of the 6 factors (value, quality, momentum, risk, growth, "
                "upside) must be at least 30. A high score can hide one very poor factor; the floor "
                "keeps only the genuine all-rounders. On the forward test the floor turned -1.6% into "
                "+1.4% (2 rebalances): a floor of 20 lets in strong-score names with one weak factor "
                "(NVDA, AVGO, UBER: -8%), while from 50 up only 4-5 names qualify.",
            "entry": "At each month-start, buy the names in the <b>TOP 5 by overall score</b> (among "
                "those with <b>ALL factors &ge;30</b>) <b>that aren't already held</b> "
                "&mdash; a top 5 name you already own is simply kept, not re-bought. The whole account is split equally among the positions.",
            "exit": "Hysteresis band: sell a name only when it <b>drops out of the top-15</b> OR stops "
                "passing the filters &mdash; a name between 6th and 15th is kept, not sold on small "
                "rank slips (keeps turnover and Italian capital-gains tax low). So the number of "
                "holdings <b>drifts (typically 5-7), not a fixed 5</b>.",
        },
        "start": "2026-09-01",
        "account_frac": 1.0,   # conto: tutto il capitale diviso fra le posizioni (sempre 5+ titoli; 21/12)
        "tickers": ["ACGL", "ALL", "AMZN", "GOOG", "NVDA"],
    },
    {
        # Tutti i fattori >= 40 + storno a 1 mese (balanced_dip_portfolio, motore rebuild_rebal).
        "id": "balanced_dip", "name": "BALANCED DIP — No Weak Spot, Bought on a Pullback", "benchmark": "SPY",
        "desc": {
            "philosophy": "<b>Solid all-rounders, bought on weakness</b>: names with <b>every factor at least 40</b> (no weak "
                "spot), taken only when they <b>pulled back over the last month</b>. Over one month stocks tend to "
                "reverse their recent move, and a dip on a sound company is a better entry price. On the forward "
                "test: +6.9% with a -2.0% drawdown and beta ~0.4, vs +0.8% for the same names without the dip; the "
                "dip helps with every window tried (2 weeks to 3 months). A sector-regime filter was tested and "
                "rejected: it made every variant worse. By style it sits close to the DEFENSIVE sleeves (~0.7 "
                "correlated with CONTRARIAN). From Nov 12 the top 5 are the <b>most discounted</b> names (biggest "
                "1-month drop) instead of the highest score: +3.5% -> +12.0% on the forward test.",
            "entry": "At each month-start, among names with <b>ALL factors &ge;40</b> and a <b>1-month "
                "return &le;0</b>, buy the <b>TOP 5 most discounted</b> (biggest 1-month drop) that aren't "
                "already held. The whole account is split equally among the positions.",
            "exit": "Hysteresis band: at each month-start, sell a name that is no longer in the top-15 "
                "qualifiers &mdash; i.e. it recovered its dip, or a factor dropped under 40.",
        },
        "start": "2026-09-01",
        "account_frac": 1.0,   # conto: tutto il capitale diviso fra le posizioni (sempre 5+ titoli; 21/12)
        "event_driven": True,
    },
    {
        # MULTI-ASSET MOMENTUM (multi_asset_portfolio): le regole di ETF MOMENTUM su 17 ETF multi-asset, pesi per rischio.
        "id": "multimom", "name": "MULTI-ASSET MOMENTUM — Stocks, Bonds, Gold, Oil: the 3 Strongest, on a Pullback",
        "benchmark": "SPY",
        "desc": {
            "philosophy": "<b>Follow the trend wherever it is</b>, not only in US stocks: the rules of ETF MOMENTUM applied to "
                "17 ETFs across asset classes. It was an <b>out-of-sample check</b>: the rules were found on the "
                "sector ETFs and held on these ETFs too. 6-year backtest (Nov 2021-Nov 2026, daily, 0.1% cost): "
                "<b>+17.2% a year</b> with volatility 14.4% and max drawdown -16.1% (SPY +11.7%, -24.5%; a 60/40 "
                "+6.6%); in 2022 +1.6% while SPY lost 18%.",
            "entry": "Every day, rank <b>SPY, QQQ, IWM, DIA, RSP, SMH, EFA, EEM, FXI, GLD, SLV, USO, TLT, IEF, HYG, LQD, "
                "UUP</b> by <b>12-1 momentum</b>. A <b>top-3 ETF</b> not held is bought at the next open once its "
                "<b>RSI14 drops below 45</b> (a pullback), if a slot is free (at most 3). Each ETF gets an equal share of half the account.",
            "exit": "An ETF that <b>drops below 6th place</b> by 12-1 momentum is sold at the next open, on any day; at "
                "the end of each month, one that is no longer in the top 3 is sold too. The band (in within the top 3, out "
                "below 6th) frees a slot for a new leader without selling on small swings: on the backtest +18.2% a year "
                "instead of +16.9% selling only at month-end, same drawdown.",
        },
        "start": "2026-09-01",
        "event_driven": True,
    },
    {
        "id": "aggressive", "name": "STRONG MOMENTUM — Fast Growers in a Strong Trend", "benchmark": "SPY",
        "desc": {
            "philosophy": "<b>High-conviction momentum/growth</b>: chase the strongest trends in the "
                "ranking, but <b>without the most volatile names</b> and with <b>at most 3 per sector</b> "
                "(from Nov 8: in the first 3 rebalances this cut volatility from 38% to 24% and the max "
                "drawdown from -27% to -9%). Not sector-bound, so it's measured against the broad market (SPY).",
            "entry": "At each month-start, buy the <b>TOP 5 by score</b> (among names passing "
                "<b>momentum&ge;70, quality&ge;70, growth&ge;60, upside&ge;30 and risk&ge;20</b>, at most "
                "<b>3 per sector</b>) <b>that aren't already held</b> &mdash; a "
                "top 5 name already owned is kept, not re-bought. The whole account is split equally among the positions.",
            "exit": "Hysteresis band: sell only when a name <b>drops under the top-15</b> OR stops "
                "passing the filters (a 6th-15th name is kept). The number of holdings <b>drifts "
                "(typically 5-7), not a fixed 5</b>.",
        },
        "start": "2026-09-01",
        "account_frac": 1.0,   # conto: tutto il capitale diviso fra le posizioni (sempre 5+ titoli; 21/12)
        "tickers": ["NVDA", "MU", "STX", "IBKR", "GOOG"],
    },
    {
        "id": "smartmoney", "name": "SMART VALUE — Informed Buying at a Fair Price", "benchmark": "SPY",
        # La soglia interna e' sul grezzo (smart_money >= 1.75), ma qui va detta nella scala
        # che l'utente VEDE: la colonna SMART del ranking mostra il bonus (-5..+10), e
        # la soglia e' +7 sulla scala 5-10 del bonus (vedi portfolio.py).
        "desc": {
            "philosophy": "<b>Follow the informed</b>: a strong smart-money signal (two signals "
                "combined, or one top-track-record politician) paired with sound fundamentals.",
            "entry": "At each month-start, buy the <b>TOP 5 by score</b> (among names with "
                "<b>SMART&ge;+7</b>, <b>value &ge;30</b> and <b>upside &ge;30</b>: not expensive, with room to "
                "the analysts' target; no trend filter) <b>that aren't already held</b>. The whole account is split equally among the positions.",
            "exit": "Hysteresis band (sell under the top-15), but the <b>SMART&ge;+7</b> filter is so "
                "strict that only a handful qualify, so in practice a position is sold <b>when the "
                "smart-money signal fades</b> (drops out of the filter) before the top-15 band ever bites.",
        },
        "start": "2026-09-01",
        "account_frac": 1.0,   # conto: tutto il capitale diviso fra le posizioni (sempre 5+ titoli; 21/12)
        "tickers": ["NVDA", "GOOG", "META", "BSX", "AMAT"],
    },
    {
        # Segnale smart money forte + storno a 1 mese, SENZA filtri fondamentali (smart_dip_portfolio,
        # motore rebuild_rebal).
        "id": "smartdip", "name": "SMART DIP — Strong Signal, Bought on a Pullback", "benchmark": "SPY",
        "desc": {
            "philosophy": "<b>Follow the informed, but buy on weakness</b>: names with a strong smart-money signal (insiders, "
                "buybacks, politicians) taken only when the stock <b>pulled back over the last month</b>. Informed "
                "buying on a dip is a better entry price, and over one month stocks tend to reverse their recent move"
                " (dips bounce, last month's winners give back). <b>No fundamental filters</b>: with the dip, they "
                "only shrank the list. On the forward test the dip works with every ranking tried (+10% to +19%), "
                "while without it almost every version loses &mdash; the dip is what matters. <b>Very low beta "
                "(~0.2)</b>, shallow drawdown, only ~0.3 correlated with SMART VALUE.",
            "entry": "At each month-start, among names with <b>SMART&ge;+7</b> and a <b>1-month return "
                "&le;0</b>, buy the <b>TOP 5 by score</b> that aren't already held. The whole account is split equally among the positions.",
            "exit": "Hysteresis band: at each month-start, sell a name that is no longer in the top-15 "
                "qualifiers &mdash; i.e. the signal faded or it recovered its dip.",
        },
        "start": "2026-09-01",
        "account_frac": 1.0,   # conto: tutto il capitale diviso fra le posizioni (sempre 5+ titoli; 21/12)
        "event_driven": True,
    },
    {
        "id": "smartdef", "name": "SMART DEFENSIVE — Calm Insiders", "benchmark": "SPY",
        "desc": {
            "philosophy": "<b>Follow the informed, but on steady companies</b>: the same signal as "
                "SMART VALUE, restricted to low-volatility names (utilities, staples, solid banks, "
                "big-tech anchors like AEP/KO/CB/EQIX/JNJ/AAPL). The volatility floor flips the "
                "profile to <b>near-zero / negative beta</b> (acts like a hedge), decorrelated from "
                "the aggressive smart-money sleeve.",
            "entry": "At each month-start, buy the <b>TOP 5 by score</b> (among names with "
                "<b>SMART&ge;+6 AND risk&ge;60</b>, the calmer 40% of the S&P 500) <b>that aren't "
                "already held</b>. The whole account is split equally among the positions.",
            "exit": "Hysteresis band: sell only <b>under the top-15</b> OR when the <b>smart-money "
                "signal fades</b> (a 6th-15th name is kept). The number of holdings <b>drifts "
                "(typically 5-7), not a fixed 5</b>.",
        },
        "start": "2026-09-01",
        "account_frac": 1.0,   # conto: tutto il capitale diviso fra le posizioni (sempre 5+ titoli; 21/12)
        "tickers": ["AEP", "KO", "CB", "EQIX", "JNJ", "AAPL"],
    },
    {
        # EVENT-DRIVEN: non ha una lista fissa ne' filtri di ranking. Entra chi diventa big
        # mover con driver predittivo (value+ / upside / momentum), tiene 1 mese, esce. Le
        # posizioni sono dinamiche (dallo stato), quindi niente "tickers" ne' backtest sim.
        "id": "bigmovers", "name": "BIG MOVERS — Score Jumps", "benchmark": "SPY",
        "desc": {
            "philosophy": "<b>Event-driven</b>: ride stocks whose SCORE jumped on a predictive "
                "driver. The two accepted drivers balance each other — value jumps are volatile "
                "rebounds, momentum-down jumps are defensive names — so the sleeve sits at a "
                "<b>near-market beta (~1)</b> with a shallow drawdown, no trend or volatility filter "
                "needed.",
            "entry": "Buy on the session a stock's score jumps on <b>VALUE up</b> (a beaten-down name "
                "rebounding) <b>OR MOMENTUM, either direction</b> (NOT smart money, NOT upside — both "
                "proved noisy). Per-stock entry, not monthly rebalancing.",
            "exit": "<b>Hold each name 1 month</b>, then sell. Per-stock timer.",
        },
        "start": "2026-09-01",
        "event_driven": True,       # niente lista tickers fissa ne' backtest simulato
    },
    {
        # EVENT-DRIVEN: variante dello smartmoney che entra/esce sul segnale invece del
        # ribilancio mensile. Posizioni dinamiche (dallo stato), niente backtest sim.
        "id": "smartevent", "name": "SMART LIVE — Strong Signal on a Pullback, Held While It Lasts", "benchmark": "SPY",
        "desc": {
            "philosophy": "<b>Event-driven smart money</b>: checked every session instead of once a month. "
                "Enter like SMART DIP and SMART VALUE (strong signal, a pullback, a fair price), then stay "
                "as long as the informed buyers are still there.",
            "entry": "Buy a name not already held when it has the <b>strong smart-money signal (SMART&ge;+7)</b>, "
                "is <b>not expensive (value&ge;30)</b>, has <b>room to the analysts' target (upside&ge;30)</b> "
                "and is <b>on a 1-month pullback</b>, for 2 sessions in a row, and is among the <b>top 5 by score</b> "
                "of those names that day. No cap on the number of holdings. (From Nov 12.)",
            "exit": "<b>Hold while the smart-money signal lasts</b>: sell when SMART drops below +7 for 2 sessions. "
                "The pullback, value and upside only matter on entry.",
        },
        "start": "2026-09-01",
        "event_driven": True,
    },
    {
        # EVENT-DRIVEN: COMPARSA di smart money subito dopo l'earning. Entra al balzo del bonus
        # (da 0 a >=5) entro 3 sedute dalla trimestrale, tiene finche' il segnale resta.
        "id": "postearning", "name": "SMART POST EARNING — Smart Money Reaction", "benchmark": "SPY",
        "desc": {
            "philosophy": "<b>Follow the informed RIGHT AFTER the earnings</b>: an insider/buyback/"
                "politician starting to buy in the days just after a quarterly result is reacting to "
                "a number the market hasn't fully priced yet. Event study: these names tend to rise "
                "(71% positive). Catches the immediate reaction, filtering out slow signals.",
            "entry": "Buy when the smart-money bonus <b>JUMPS from 0 to &ge;5</b> within <b>3 trading "
                "sessions</b> of the company's earnings (same window as the JUST-REPORTED badge), "
                "<b>unless the company's own filings show a negative</b>: no buy if, from a week before the "
                "signal to the morning of the buy, an 8-K rated by the AI has a <b>negative aspect</b> (e.g. EPS "
                "below estimates, outlook cut, margins squeezed) &mdash; informed buyers stepping in after a "
                "report the market sold. Entered at the open of the next session (no look-ahead). The filter "
                "exists since 26 Oct 2026; earlier entries assume no negative filing.",
            "exit": "<b>Hold while the signal lasts</b>; sell when the bonus fades (below 5 for 2 "
                "sessions).",
        },
        "start": "2026-09-01",
        "event_driven": True,
    },
    {
        # EVENT-DRIVEN sugli ASPETTI dei COMUNICATI 8-K (src.brief.release_score, dal 30/10 al posto delle notizie):
        # 8-K senza aspetti negativi (almeno un +1) di un titolo detenuto da un portafoglio positivo, tiene 10 sedute
        # (rinnovo su un nuovo segnale). Live dal 26/10/2026, storico rivalutato coi comunicati, niente backtest.
        "id": "ainews", "name": "AI CONVICTION — Strong Filings on Stocks We Already Hold", "benchmark": "SPY",
        "desc": {
            "philosophy": "<b>Let an LLM read what the company itself files</b>: every day gpt-oss reads the "
                "official filings (SEC form 8-K and its press release) of the stocks we hold, copies the numbers "
                "and facts, and the code rates them aspect by aspect &mdash; no headlines, no prices, no ranking, "
                "so it is a separate signal. <b>Live since 26 Oct 2026, no backtest</b>.",
            "entry": "Buy a stock when <b>both</b> hold: it is held that day by one of our factor portfolios <b>in "
                "profit</b> (not the AI ones) &middot; it files an 8-K with <b>no negative aspect</b> and <b>at least "
                "2 of 3 positive</b> among earnings, guidance and capital return" + AI_ASPECTS + ". Beating the "
                "estimates alone is not enough. At the open of the next session.",
            "exit": "<b>Hold 10 sessions</b> (two weeks); a new qualifying filing while held renews the timer.",
        },
        "start": "2026-10-26",
        "event_driven": True,
    },
    {
        # EVENT-DRIVEN sugli aspetti degli 8-K FUORI dalle trimestrali: qualsiasi societa' S&P con un 8-K rilevante
        # non di risultati senza aspetti negativi, tiene 10 sedute. Live dal 26/10/2026.
        "id": "aievents", "name": "AI SHAREHOLDER — Buybacks & Dividend Raises Outside Earnings", "benchmark": "SPY",
        "desc": {
            "philosophy": "<b>Money handed back to shareholders, announced on its own</b>: outside the earnings "
                "release a company files an 8-K with a <b>new buyback</b> or a <b>dividend increase</b> (or new "
                "guidance). gpt-oss reads the filing and the code rates it aspect by aspect. Deals, regulatory steps "
                "and management changes are <b>not</b> a reason to buy (from Nov 8): for the buyer an acquisition is "
                "a coin flip, the target is pinned to the offer price. <b>Live since 26 Oct 2026, no backtest</b>.",
            "entry": "Buy any S&amp;P 500 name that files a <b>relevant 8-K other than results</b> (results go to AI "
                "POST EARNING) with <b>no negative aspect</b> and a positive on <b>capital return, guidance or "
                "earnings</b>" + AI_ASPECTS + ". At the open of the next session.",
            "exit": "<b>Hold 10 sessions</b> (two weeks); a new qualifying filing while held renews the timer.",
        },
        "start": "2026-10-26",
        "event_driven": True,
    },
    {
        # EVENT-DRIVEN sugli aspetti degli 8-K dei BIG MOVERS: un titolo che ha appena fatto un balzo dei fattori
        # (qualsiasi driver, detenuto o no) e ha depositato un 8-K senza aspetti negativi, tiene 10 sedute.
        "id": "aimovers", "name": "AI MOVERS — Big Moves Backed by Strong News", "benchmark": "SPY",
        "desc": {
            "philosophy": "<b>Check a jump with the company's own filing</b>: a big mover's factor score has just "
                "jumped, but the jump alone does not say why. When the company has also filed an 8-K, gpt-oss "
                "reads it and the code rates it aspect by aspect; a strong filing behind the move is the "
                "confirmation. Every driver counts (growth, smart money, value, momentum...), held or not. "
                "<b>Live since 26 Oct 2026, no backtest</b>.",
            "entry": "Buy a stock when <b>both</b> hold: it was a <b>big mover</b> in the last session with a "
                "<b>5-day score jump</b> (up or down, any driver; a 1-day jump that does not show on the week does "
                "not count) &middot; it files an 8-K with <b>no negative aspect</b> and "
                "<b>at least 2 of 3 positive</b> among earnings, guidance and capital return" + AI_ASPECTS
                + " (from Nov 8: beating the estimates alone is not enough). At the open of the next session.",
            "exit": "<b>Hold 10 sessions</b> (two weeks); a new qualifying filing while held renews the timer.",
        },
        "start": "2026-10-26",
        "event_driven": True,
    },
    {
        # EVENT-DRIVEN sugli aspetti del COMUNICATO DI RISULTATI (8-K item 2.02), il giorno dopo la trimestrale:
        # nessun aspetto negativo su qualsiasi titolo che ha appena riportato, tiene 20 sedute (post-earnings drift).
        "id": "aireported", "name": "AI POST EARNING — Results the AI Reads as Strong", "benchmark": "SPY",
        "desc": {
            "philosophy": "<b>Ride the post-earnings drift, picked from the official release</b>: after a positive "
                "earnings surprise a stock tends to keep rising for weeks (one of the most documented effects in "
                "finance). The day after each report gpt-oss reads the company's earnings release (8-K) and copies "
                "the numbers; the code checks EPS against analysts' estimates and the new outlook against the "
                "previous one. A beat with a weaker outlook or squeezed margins is out. <b>Live since 26 Oct 2026, "
                "no backtest</b>.",
            "entry": "Buy a company right after its <b>earnings release</b> (SEC 8-K) when <b>all three</b> hold: "
                "<b>no negative aspect</b> in the release &middot; <b>outlook raised or confirmed</b> vs the previous "
                "one &middot; <b>new capital returned</b> (new buyback or dividend increase). Beating estimates alone "
                "is not enough. Any S&amp;P 500 name, at the open of the next session.",
            "exit": "<b>Hold 20 sessions</b> (about a month): the drift after earnings lasts weeks, longer than "
                "a plain news effect. A new qualifying release while held renews the timer.",
        },
        "start": "2026-10-26",
        "event_driven": True,
    },
    {
        # EVENT-DRIVEN: contrarian value-stabile. Entra sui titoli economici/stabili/sani in
        # correzione 3m, tiene 2 mesi. Posizioni dinamiche, niente backtest sim.
        "id": "contrarian", "name": "CONTRARIAN — Buy the Dip", "benchmark": "SPY",
        "desc": {
            "philosophy": "<b>Contrarian value with mean-reversion timing</b>: buy cheap, stable, "
                "still-growing companies the market has punished, and wait for the rebound. Robust on "
                "6 years of backtest (<b>64% win rate</b>), unlike contrarian on growth/tech names "
                "which trend instead.",
            "entry": "At each month-start, take the <b>TOP 5 most-discounted</b> names passing "
                "<b>value&ge;60, risk&ge;60, growth&ge;40</b> with a <b>3-month return &le; 0</b> "
                "(beaten down).",
            "exit": "<b>Sold at the rebalance 2 months after purchase</b>, the same day new names are bought, "
                "whatever its rank: the rebound needs time, so exits run on a timer. If it is still in the top 5 "
                "that day, it is bought back.",
        },
        "start": "2026-09-01",
        "account_frac": 1.0,   # conto: tutto il capitale diviso fra le posizioni (sempre 5+ titoli; 21/12)
        "event_driven": True,
    },
    {
        # EVENT-DRIVEN: contrarian MOMENTUM "pullback in uptrend". L'opposto del contrarian
        # value: entra sui titoli AD ALTO MOMENTUM e VOLATILI quando stornano, scommettendo sul
        # ritorno del trend. SPERIMENTALE (il tech storicamente trend-followa). Vs SPY (mercato).
        "id": "contrarian_aggr", "name": "MOMENTUM PULLBACK — Uptrend Names on a Dip",
        "benchmark": "SPY",
        "desc": {
            "philosophy": "The opposite of contrarian value: <b>buy the dip INSIDE a strong trend</b> "
                "&mdash; high-momentum names when they pull back, betting the trend resumes. Picking the "
                "soundest fundamentals instead of the most crashed tamed it from an extreme bet (beta ~2.2, "
                "-12% drawdown) to a controlled one (beta ~1.25, -3%). Experimental.",
            "entry": "At each month-start, among names with <b>momentum&ge;70 and risk&gt;10</b> that "
                "<b>pulled back (3-month return &le;0)</b>, buy the <b>TOP 5 by VALUE+QUALITY</b> &mdash; the "
                "healthy names the market punished, not the falling knives &mdash; <b>at most 1 per GICS "
                "sector</b> (two dips in the same sector tend to fall together). The whole account is split equally among the positions.",
            "exit": "<b>Sold at the rebalance 2 months after purchase</b>, the same day new names are bought, "
                "whatever its rank. If it is still in the top 5 that day, it is bought back.",
        },
        "start": "2026-09-01",
        "account_frac": 1.0,   # conto: tutto il capitale diviso fra le posizioni (sempre 5+ titoli; 21/12)
        "event_driven": True,
    },
    {
        # EVENT-DRIVEN (19/12, momentum_drop_portfolio): calo forte del momentum (BIG MOVERS) + attesa dell'ipervenduto
        # dell'ETF del settore. Segnale debole sullo storico, tenuto per i dati dal vivo.
        "id": "momdrop", "name": "MOMENTUM DROP — Fallen Names Bought When Their Sector Capitulates",
        "benchmark": "SPY",
        "desc": {
            "philosophy": "<b>A stock that just lost its momentum, bought only when its whole sector has been sold too "
                "hard</b>. A momentum drop alone does not bounce (2013-2026, rebuilt daily momentum: -0.3% vs SPY "
                "over 20 sessions); waiting for the sector to capitulate turned it slightly positive: <b>+1.4% vs SPY"
                " over 20 sessions</b> (297 cases, 7 years out of 14; about +0.6% before 2026). Adding a "
                "business-quality filter did not help in a stable way.",
            "entry": "A stock becomes a <b>BIG MOVER on momentum, downwards</b> (1 or 5 sessions). From that day, wait "
                "up to <b>10 sessions</b> for its <b>SPDR sector ETF</b> to close <b>oversold</b> (RSI14 below 30 or "
                "more than 2.5 standard deviations below its 20-day average, the ETF REBOUND rule); then buy at the "
                "next open. If the sector does not get there, the signal expires. An equal share of half the account per stock, no cap on "
                "positions.",
            "exit": "Sold at the next open when the <b>sector ETF's RSI14 is back above 50</b> (the sector has bounced, "
                "the ETF REBOUND rule) or after <b>21 sessions</b>, whichever comes first. On the history this exit "
                "kept most of the gain in about half the time (12 sessions on average).",
        },
        "start": "2026-09-01",
        "event_driven": True,
    },
    {
        # RIBILANCIO MENSILE: top-3 settori per momentum 12-1 -> 2 titoli VALUE per settore.
        # Posizioni dinamiche, niente lista fissa ne' backtest sim. Motore: regime_portfolio.
        "id": "regime", "name": "SECTOR MOMENTUM VALUE — Cheap Names, Top-3 Sectors", "benchmark": "SPY",
        "desc": {
            "philosophy": "<b>Ride the strongest sectors, but buy their cheap names</b>. Sectors are picked by <b>12-1 "
                "momentum</b> (return from 12 to 1 month ago, skipping the last month, which tends to reverse): on "
                "2022-2026 prices the top-3 beat the sector average by ~+1.9% over the next 3 months, while the old "
                "0-100 regime filter had no predictive power. Inside each sector, a cheap stock still has room to "
                "run, while the top-ranked names are often bought at the highs.",
            "entry": "At each month-start, take the <b>3 sectors with the highest 12-1 momentum</b> and buy "
                "the <b>2 cheapest names (by VALUE) in each</b> &mdash; 6 stocks, always spread over the 3 "
                "sectors. The whole account is split equally among the positions.",
            "exit": "At each month-start, sell a name that is <b>no longer among the selected</b> (its sector "
                "left the top-3 or cheaper names overtook it); names still selected are kept.",
        },
        "start": "2026-09-01",
        "account_frac": 1.0,   # conto: tutto il capitale diviso fra le posizioni (sempre 5+ titoli; 21/12)
        "event_driven": True,
    },
    {
        # RIBILANCIO MENSILE: top 5 QUALITY dell'S&P, hold 2 mesi. Nato da WEAK SECTOR QUALITY: il
        # filtro sui settori deboli non cambiava i titoli scelti, quindi e' stato tolto.
        "id": "quality", "name": "QUALITY — The Most Solid Businesses", "benchmark": "SPY",
        "desc": {
            "philosophy": "<b>Own the highest-quality businesses in the S&P 500</b> (margins, returns on capital, balance-sheet"
                " strength) and give them time. It started as a weak-sectors variant, but the sector filter changed "
                "nothing: the top-quality names (Visa, Mastercard, MSCI, Verisk, Yum, Altria) were already outside "
                "the bullish sectors, so the same 6 stocks came out either way. <b>Near-zero beta</b>: quality names "
                "move on their own fundamentals, not with the market.",
            "entry": "At each month-start, buy the <b>TOP 5 by QUALITY</b> across the whole S&P 500 "
                "that aren't already held, among the names with a <b>LOW-RISK score of at least 50</b> (the calmer "
                "half of the index: no volatile names), <b>capped at 5 holdings per sector</b>. "
                "The whole account is split equally among the positions.",
            "exit": "Held <b>2 months</b>, until the rebalance two months later. If at a rebalance it is still in "
                "the top 5 it is <b>renewed</b> for 2 more months; it is sold when its 2 months end and it is no "
                "longer in the top 5.",
        },
        "start": "2026-09-01",
        "account_frac": 1.0,   # conto: tutto il capitale diviso fra le posizioni (sempre 5+ titoli; 21/12)
        "event_driven": True,
    },
    {
        # SOLID AND FAIR 10 (15/12, mensile dal 16/12, longterm_portfolio): verdetto "closer look" del BUSINESS CHECK +
        # QUALITY >= 70, i 10 piu' scontati sul valore stimato, controllo alla prima seduta del mese, si tiene finche'
        # resta closer look.
        "id": "longterm", "name": "SOLID AND FAIR 10 — The Most Discounted Quality Businesses", "benchmark": "SPY",
        "desc": {
            "philosophy": "<b>Buy good businesses when they are not expensive, and keep them</b>. It does not use the score: "
                "the signal is the <b>BUSINESS CHECK</b> of the stock page (10 checks on the last 10 years of annual "
                "reports, and a value estimated from the cash the company generates) plus the <b>QUALITY</b> factor. "
                "Rebuilt month by month on the historical S&P 500 members (2013-2025), the 10 most discounted names "
                "with QUALITY of at least 70 returned 17.1% a year (worst year -11.2%), against 12.5% (-16.7%) for "
                "the equal-weight index, changing about 2 names a year.",
            "entry": "At the start, and then at the <b>first session of every month</b> (each company files its reports "
                "on a different date): among the names rated <b>GOOD BUSINESS, FAIR PRICE</b> (quality EXCELLENT or GOOD and a "
                "price not above the estimated value) with <b>QUALITY of at least 70</b>, buy the <b>most discounted</b> "
                "to their value until <b>10 names</b> are held. The whole account is split equally among the positions.",
            "exit": "Checked at the monthly rebalance: a name is sold when it is <b>no longer GOOD BUSINESS, FAIR PRICE</b> "
                "(the quality checks fail or the price rises above the estimated value). Otherwise it is kept, even "
                "if its QUALITY score drops or cheaper names appear.",
        },
        "start": "2026-09-01",
        "account_frac": 1.0,   # conto: tutto il capitale diviso fra le posizioni (sempre 5+ titoli; 21/12)
        "event_driven": True,
    },
    {
        # SOLID AND FAIR ALL (16/12, longterm_portfolio): TUTTI i titoli col verdetto "closer look", senza soglia di
        # quality, controllo alla prima seduta del mese.
        "id": "longterm_all", "name": "SOLID AND FAIR ALL — Every Good Business at a Fair Price", "benchmark": "SPY",
        "desc": {
            "philosophy": "<b>Own every good business that is not expensive</b>: the whole list of names rated GOOD BUSINESS, FAIR PRICE "
                "by the <b>BUSINESS CHECK</b> of the stock page, with no ranking and no limit. It is the "
                "baseline of SOLID AND FAIR 10: the same signal without the QUALITY filter and the choice of the most "
                "discounted. Rebuilt month by month on the historical S&P 500 members (2013-2025) it returned 14.0% a "
                "year (worst year -12.2%) against 12.5% (-16.7%) for the equal-weight index, holding about 80 names and "
                "changing about 50 a year, as prices cross the estimated value.",
            "entry": "At the start, and then at the <b>first session of every month</b>: buy <b>every name rated "
                "GOOD BUSINESS, FAIR PRICE</b> (quality EXCELLENT or GOOD and a price not above the estimated value) that is not "
                "already held. The whole account is split equally among the positions.",
            "exit": "Checked at the monthly rebalance: a name is sold when it is <b>no longer GOOD BUSINESS, FAIR PRICE</b> "
                "(the quality checks fail or the price rises above the estimated value).",
        },
        "start": "2026-09-01",
        "account_frac": 1.0,   # conto: tutto il capitale diviso fra le posizioni (sempre 5+ titoli; 21/12)
        "event_driven": True,
    },
    {
        # RIBILANCIO MENSILE: top-3 settori per momentum 12-1 -> 3 titoli in STORNO a 1 mese per
        # settore, i piu' solidi per QUALITY. Motore: regime_portfolio.build_sector_state.
        "id": "regime_dip", "name": "SECTOR MOMENTUM DIP — Quality Dips, Top-3 Sectors", "benchmark": "SPY",
        "desc": {
            "philosophy": "<b>Buy the dip inside the strongest sectors</b>: the 3 sectors with the highest <b>12-1 momentum</b>"
                " (the sector signal with predictive power on 2022-2026 prices), and inside each the names that "
                "<b>pulled back over the last month</b>, keeping the <b>most solid by QUALITY</b>. A quality name "
                "that just dipped inside a trending sector tends to catch up with it: over one month stocks tend to "
                "reverse their recent move. The <b>most volatile</b> names are left out (from Nov 7: in the first 3 "
                "rebalances this cut volatility from 25% to 16% and the max drawdown by half).",
            "entry": "At each month-start, take the <b>3 sectors with the highest 12-1 momentum</b> and, in "
                "each, among the names with a <b>1-month return &le;0</b> and a <b>LOW-RISK score of at least "
                "20</b> (not among the 20% most volatile), buy the <b>3 with the highest QUALITY</b> &mdash; "
                "up to 9 stocks, always spread over the 3 sectors. The whole account is split equally among the positions.",
            "exit": "At each month-start, sell a name that is <b>no longer among the selected</b> &mdash; it "
                "recovered its dip, its sector left the top-3, or more solid dips overtook it.",
        },
        "start": "2026-09-01",
        "account_frac": 1.0,   # conto: tutto il capitale diviso fra le posizioni (sempre 5+ titoli; 21/12)
        "event_driven": True,
    },
    {
        # SECTOR MOMENTUM con gli ETF SPDR di settore (sector_etf_portfolio): top 3 per momentum 12-1, mensile.
        "id": "sectoretf", "name": "ETF MOMENTUM — Top-3 Sector ETFs, Bought on a Pullback", "benchmark": "SPY",
        "desc": {
            "philosophy": "<b>The sector-momentum signal, bought with ETFs</b>: the same 12-1 momentum as SECTOR "
                "MOMENTUM, but held through the SPDR sector ETFs instead of single stocks &mdash; 3 positions, easy "
                "to replicate, no single-stock risk. Sector momentum tends to persist over 6-12 months, and a "
                "leading sector that has a few weak days tends to bounce: so a leader is bought <b>on a pullback</b>, "
                "not on a fixed day. 6-year backtest (Nov 2021-Nov 2026, daily, 0.1% cost, cash in "
                "SHY, no survivorship bias with ETFs): <b>+18.3% a year</b> vs +13.6% buying at each month-start and "
                "+11.7% for SPY, volatility 15.9%, max drawdown -15.0% (SPY -24.5%), <b>better in all 6 years</b>. "
                "Trend filters (selling below a moving average) made it worse: they sell right before the bounce.",
            "entry": "Every day, rank the <b>11 SPDR sector ETFs</b> (XLB, XLC, XLE, XLF, XLI, XLK, XLP, XLRE, XLU, "
                "XLV, XLY) by <b>12-1 momentum</b> (return from 12 months to 1 month ago). A <b>top-3 ETF</b> not held "
                "is bought at the next open once its <b>RSI14 drops below 45</b> (a pullback), if a slot is free "
                "(at most 3). Each ETF gets an equal share of half the account.",
            "exit": "At the end of each month, an ETF that is <b>no longer in the top 3</b> is sold at the next open; "
                "a top-3 ETF is kept.",
        },
        "start": "2026-09-01",
        "event_driven": True,
    },
    {
        # ETF REBOUND (etf_rebound_portfolio): ETF di settore in ipervenduto forte, venduti al rimbalzo. Event-driven.
        "id": "etfrebound", "name": "ETF REBOUND — Sector ETFs Bought on Heavy Selling", "benchmark": "SPY",
        "desc": {
            "philosophy": "<b>Buy the sector that has been sold too hard, sell the bounce</b>. On single stocks the classic "
                "oversold signals did not work (a stock can keep falling, or fail); on the sector ETFs they did. "
                "Mostly in cash: it steps in after heavy selling and steps out when the pressure is over. 6-year "
                "backtest (Dec 2021-Nov 2026, 0.1% cost per trade): 31 trades a year, <b>87% positive</b>, +2.3% per "
                "trade, invested 48% of the time; on the capital at work +19.8% a year with a -10.3% max drawdown.",
            "entry": "Buy one of the <b>11 sector ETFs</b> or <b>EFA, EEM, FXI</b> (developed, emerging, China) or "
                "<b>USO</b> (oil) or <b>GLD</b> (gold) &mdash; where the same rule also worked, unlike bonds and the dollar &mdash; "
                "not already held, when at the close its <b>RSI14 is below 30</b> or its price is "
                "<b>more than 2.5 standard deviations below its 20-day average</b>. Executed at the next open. "
                "Each ETF gets an equal share of half the account.",
            "exit": "Sell at the next open when <b>RSI14 is back above 50</b> (the selling is over) or after "
                "<b>21 sessions</b>, whichever comes first.",
        },
        "start": "2026-09-01",
        "event_driven": True,
    },
    {
        # SECTOR REBOUND UPSIDE (sector_rebound_portfolio): segnale di ETF REBOUND, ma compra i 3 titoli del settore con
        # l'upside piu' alto. Event-driven.
        "id": "sectorrebound", "name": "SECTOR REBOUND UPSIDE — Most Room to the Target in a Bouncing Sector", "benchmark": "SPY",
        "desc": {
            "philosophy": "<b>The sector ETF says when, the analysts' targets say what</b>: when a whole sector has been sold "
                "too hard (the ETF REBOUND signal), buy the stocks of that sector with the <b>most room to the "
                "analysts' target</b> &mdash; usually the ones that fell the most, so they bounce the most. On the "
                "forward test (8 sector signals since Sep 2) the 5 highest-upside names beat their sector by +4.8% "
                "per trade, 7 times out of 8.",
            "entry": "When a <b>sector ETF</b> closes with <b>RSI14 below 30</b> or more than <b>2.5 standard deviations "
                "below its 20-day average</b>, buy at the next open the <b>3 stocks of that sector with the highest "
                "upside</b> in that day's ranking. An equal share of half the account per stock, at most <b>15 positions</b> (the most oversold "
                "sectors first).",
            "exit": "The 3 stocks of a sector are sold together at the next open when the <b>ETF's RSI14 is back above "
                "50</b> or after <b>21 sessions</b>.",
        },
        "start": "2026-09-01",
        "event_driven": True,
    },
    {
        # SECTOR REBOUND DEF (sector_rebound_defensive_portfolio): gemello di SECTOR REBOUND UPSIDE, sceglie i 3 titoli
        # del settore col LOW-RISK piu' alto. Event-driven.
        "id": "sectorreboundlr", "name": "SECTOR REBOUND DEF — The Calmest Stocks in a Bouncing Sector", "benchmark": "SPY",
        "desc": {
            "philosophy": "<b>The same timing as SECTOR REBOUND UPSIDE, the calm side of the sector</b>: when a whole sector "
                "has been sold too hard (the ETF REBOUND signal), buy its stocks with the <b>highest LOW-RISK "
                "score</b> (low volatility, shallow drawdowns) instead of those with the most upside. On the forward "
                "test (8 sector signals since Sep 2) it returned about a third of the UPSIDE version with a third of "
                "the volatility, and more than the sector ETF itself, with less risk. The two versions buy different "
                "names, so they complement each other.",
            "entry": "When a <b>sector ETF</b> closes with <b>RSI14 below 30</b> or more than <b>2.5 standard deviations "
                "below its 20-day average</b>, buy at the next open the <b>3 stocks of that sector with the highest "
                "LOW-RISK score</b> in that day's ranking. An equal share of half the account per stock, at most <b>15 positions</b> (the most oversold "
                "sectors first).",
            "exit": "The 3 stocks of a sector are sold together at the next open when the <b>ETF's RSI14 is back above "
                "50</b> or after <b>21 sessions</b>.",
        },
        "start": "2026-09-01",
        "event_driven": True,
    },
    {
        # CYBER REBOUND UPSIDE (cyber_rebound_portfolio, 02/01/2027, categoria THEMATIC): i titoli cyber dell'S&P 500 sopra
        # la media a 200 sedute, comprati quando XLK e' in ipervenduto, i 5 con l'upside piu' alto, tenuti 63 sedute
        "id": "cyberrebound", "name": "CYBER REBOUND UPSIDE — Cybersecurity Leaders Bought When Tech Is Oversold", "benchmark": "SPY",
        "desc": {
            "philosophy": "<b>A theme portfolio that waits for its moment</b>: cybersecurity keeps growing faster than the "
                "rest of software, but the stocks are volatile and holding them means living with deep drops (-48% at worst "
                "since 2016). Here they are bought only when <b>the whole tech sector has been sold too hard</b>, and only "
                "the ones <b>still in their long-term uptrend</b>, then held for three months. Rebuilt on the prices of "
                "2016-2026, the same entry made about 21% a year with a worst drawdown of -19%, invested a third of the "
                "time. The oversold signal of the cyber ETFs themselves (HACK, CIBR) gave no edge: a sell-off of the whole "
                "sector passes, one of the theme alone often goes on.",
            "entry": "When <b>XLK</b> closes with <b>RSI14 below 30</b> or more than <b>2.5 standard deviations below its "
                "20-day average</b>, buy at the next open the cybersecurity stocks of the S&P 500 (PANW, CRWD, FTNT, OKTA, "
                "GEN, AKAM, FFIV) that close <b>above their 200-day average</b>, the <b>highest upside first</b>, up to "
                "<b>3 positions</b>. An equal share of half the account per stock.",
            "exit": "Each stock is sold at the next open after <b>63 sessions</b> (about three months). No stop, no exit on "
                "the RSI: on the history both cut the gain without cutting the drawdown.",
        },
        "start": "2026-09-01",
        "event_driven": True,
    },
    {
        # SECTOR REBOUND CLAUDE (sector_rebound_claude_portfolio, 24/12): i giri di SECTOR REBOUND UPSIDE, ma compra solo
        # i titoli che Claude ha valutato COMPRA prima dell'apertura (data/claude_evaluations.json). Event-driven.
        "id": "sectorreboundclaude", "name": "SECTOR REBOUND CLAUDE — The Same Bounces, Each Stock Checked by Claude", "benchmark": "SPY",
        "desc": {
            "philosophy": "<b>The automatic picks of SECTOR REBOUND UPSIDE, checked one by one</b>: the rule buys the most "
                "fallen, most volatile names of an oversold sector, often for reasons that have little to do with the sector "
                "(an AI-power stock in the utilities, a bitcoin bet in the banks). Before each entry Claude reads a card "
                "with the facts of the day &mdash; does the stock follow its sector, how much of the fall is its own, are the "
                "analysts cutting their targets, factors, annual reports, results due, macro theme, news &mdash; and says "
                "BUY, WAIT or SKIP with the reason. Every decision is kept below, with how the stock did in the round, "
                "skipped ones included: the comparison with SECTOR REBOUND UPSIDE says whether the judgment adds anything.",
            "entry": "Same signal and candidates as SECTOR REBOUND UPSIDE (a <b>sector ETF</b> with <b>RSI14 below 30</b> or "
                "more than <b>2.5 standard deviations below its 20-day average</b>, its <b>3 stocks with the highest upside</b>). "
                "A candidate is bought at the next open only if Claude rated it <b>BUY before that open</b>; WAIT, SKIP, "
                "no rating or a rating written after the open leave its slot empty. The rounds from 22 October (when the news "
                "collection starts) to 15 December were rated afterwards, on 24 December, and are marked as such.",
            "exit": "The stocks of a round are sold together with those of SECTOR REBOUND UPSIDE: at the next open when the "
                "<b>ETF's RSI14 is back above 50</b> or after <b>21 sessions</b>.",
        },
        "start": "2026-10-23",
        "event_driven": True,
    },
    {
        # MOMENTUM PULLBACK CLAUDE (momentum_pullback_claude_portfolio, 24/12): i ribilanci di MOMENTUM PULLBACK, ma compra
        # solo i titoli valutati COMPRA da Claude (data/claude_evaluations.json, source contrarian_aggr). Event-driven.
        "id": "momentumpullbackclaude", "name": "MOMENTUM PULLBACK CLAUDE — The Same Dips in a Trend, Each Stock Checked by Claude",
        "benchmark": "SPY",
        "desc": {
            "philosophy": "<b>The monthly picks of MOMENTUM PULLBACK, checked one by one</b>: the rule buys the 5 soundest "
                "names in a strong trend that went nowhere over the last 3 months. Some are real dips in a trend; others "
                "are names flat at their highs, already above the analysts' targets, or broken by their own results. Before "
                "each rebalance Claude reads the card of each stock &mdash; how deep the dip is and why, analysts' targets, "
                "factors, annual reports, results due, macro theme, news &mdash; and says BUY, WAIT or SKIP with the reason. "
                "Every decision is kept below with how the stock did over the two months, skipped ones included.",
            "entry": "Same rebalance and candidates as MOMENTUM PULLBACK (at each month-start, names with <b>momentum &ge; 70</b> "
                "and a <b>3-month return &le; 0</b>, the <b>5 soundest by value + quality</b>, at most 1 per sector). A candidate "
                "is bought at the open of the rebalance only if Claude rated it <b>BUY before that open</b>; the other slots stay "
                "empty. Starts with the 2 November rebalance, the first after the news collection began; the November and "
                "December rebalances were rated afterwards, on 24 December, and are marked as such.",
            "exit": "Sold together with those of MOMENTUM PULLBACK: at the rebalance <b>2 months after purchase</b>. A name still held that the rule proposes again is rated again: if Claude rates it <b>SKIP</b>, it is sold earlier, at the open of that rebalance.",
        },
        "start": "2026-11-02",
        "account_frac": 1.0,
        "event_driven": True,
    },
    {
        # QUALITY CLAUDE (quality_claude_portfolio, 25/12): i ribilanci di QUALITY, ma compra solo i titoli nuovi valutati
        # COMPRA da Claude (data/claude_evaluations.json, source quality). Event-driven.
        "id": "qualityclaude", "name": "QUALITY CLAUDE — The Most Solid Businesses, Each One Checked by Claude",
        "benchmark": "SPY",
        "desc": {
            "philosophy": "<b>The monthly picks of QUALITY, checked one by one</b>: the rule buys the 5 calm names with the "
                "highest measured quality. Some are truly solid businesses; for others the score is inflated &mdash; returns "
                "on a negative equity left by buybacks funded with debt &mdash; or the business is already slipping while the "
                "annual reports still look fine. Before each rebalance Claude reads the card of each new name &mdash; whether "
                "the quality is real, results, analysts' targets, how the price is moving, the price paid, macro theme, news "
                "&mdash; and says BUY, WAIT or SKIP with the reason. Every decision is kept below with how the stock did.",
            "entry": "Same rebalance and candidates as QUALITY (at each month-start, the <b>top 5 by QUALITY</b> among the names "
                "with a <b>LOW-RISK score of at least 50</b>). A new name is bought at the open of the rebalance only if Claude "
                "rated it <b>BUY before that open</b>; the other slots stay empty. Names already held and still in the top 5 "
                "are renewed without a new rating. Starts with the 2 November rebalance, the first after the news collection "
                "began; the November and December rebalances were rated afterwards, on 25 December, and are marked as such.",
            "exit": "Same as QUALITY: held <b>2 months</b>, renewed if still in the top 5 at the rebalance.",
        },
        "start": "2026-11-02",
        "account_frac": 1.0,
        "event_driven": True,
    },
    {
        # SMART POST EARNING CLAUDE (post_earning_claude_portfolio, 25/12): i segnali di SMART POST EARNING, ma entra solo
        # chi e' valutato COMPRA da Claude (data/claude_evaluations.json, source postearning). Event-driven.
        "id": "postearningclaude", "name": "SMART POST EARNING CLAUDE — The Smart-Money Reaction, Each Signal Checked by Claude",
        "benchmark": "SPY",
        "desc": {
            "philosophy": "<b>The signals of SMART POST EARNING, checked one by one</b>: the rule buys when a smart-money signal "
                "appears right after the results. Some are executives buying with their own money or a large new buyback; "
                "others are routine buyback renewals, amounts misread from the press release, or results the market sold. "
                "Before each entry Claude reads the card &mdash; who is buying and how much, how the market took the results, "
                "the company's filings, analysts, macro theme, news &mdash; and says BUY, WAIT or SKIP with the reason. Every "
                "decision is kept below with how the stock did, skipped ones included.",
            "entry": "Same signals as SMART POST EARNING (the smart-money bonus <b>jumps from 0 to &ge;5</b> within <b>3 sessions</b> "
                "of the results, with no negative aspect in the filings). A signal is bought at the next open only if Claude rated "
                "it <b>BUY before that open</b>. Starts on 19 October, when the news collection began; the signals up to 23 December "
                "were rated afterwards, on 25 December, and are marked as such.",
            "exit": "Same as SMART POST EARNING: <b>held while the signal lasts</b>, sold when the bonus fades.",
        },
        "start": "2026-10-21",
        "event_driven": True,
    },
    {
        # SECTOR MOMENTUM VALUE CLAUDE (sector_momentum_value_claude_portfolio, 25/12): i ribilanci di SECTOR MOMENTUM VALUE, ma
        # compra solo i titoli nuovi valutati COMPRA da Claude (data/claude_evaluations.json, source regime). Event-driven.
        "id": "regimeclaude", "name": "SECTOR MOMENTUM VALUE CLAUDE — Cheap Names in the Top Sectors, Each One Checked by Claude",
        "benchmark": "SPY",
        "desc": {
            "philosophy": "<b>The monthly picks of SECTOR MOMENTUM VALUE, checked one by one</b>: the rule buys the 2 cheapest "
                "names in each of the 3 sectors with the strongest 12-1 momentum. Some are cheap for a passing reason and ride "
                "their sector; others are cheap because the business is shrinking, or move on their own and not with the sector "
                "the bet is on. Before each rebalance Claude reads the card of each new name &mdash; how closely it follows the "
                "sector, its own fall, falling price or growth (value trap), analysts, annual reports, macro theme, news &mdash; "
                "and says BUY, WAIT or SKIP with the reason. Every decision is kept below with how the stock did.",
            "entry": "Same rebalance and candidates as SECTOR MOMENTUM VALUE (at each month-start, the <b>2 cheapest names by "
                "VALUE</b> in each of the <b>3 sectors with the highest 12-1 momentum</b>). A new name is bought at the open of the "
                "rebalance only if Claude rated it <b>BUY before that open</b>; the other slots stay empty, and a skipped name "
                "still selected the next month is rated again. Names already held and still selected are kept without a new "
                "rating. Starts with the 2 November rebalance, the first after the news collection began; the November and "
                "December rebalances were rated afterwards, on 25 December, and are marked as such.",
            "exit": "Same as SECTOR MOMENTUM VALUE: sold at the rebalance when it is <b>no longer among the selected</b>.",
        },
        "start": "2026-11-02",
        "account_frac": 1.0,
        "event_driven": True,
    },
    {
        # STRONG MOMENTUM CLAUDE (strong_momentum_claude_portfolio, 25/12): i ribilanci di STRONG MOMENTUM, ma compra solo i
        # titoli nuovi valutati COMPRA da Claude (data/claude_evaluations.json, source aggressive). Event-driven.
        "id": "aggressiveclaude", "name": "STRONG MOMENTUM CLAUDE — Fast Growers in a Strong Trend, Each One Checked by Claude",
        "benchmark": "SPY",
        "desc": {
            "philosophy": "<b>The monthly picks of STRONG MOMENTUM, checked one by one</b>: the rule buys the best-scored "
                "fast growers in a strong trend. Some keep running; others are already breaking down, have gone vertical and are "
                "priced for perfection, or trade above the analysts' targets. Before each rebalance Claude reads the card of each "
                "new name &mdash; how healthy the trend is, how stretched the run is, targets and estimates, results, annual "
                "reports, macro theme, news &mdash; and says BUY, WAIT or SKIP with the reason. Every decision is kept below with "
                "how the stock did.",
            "entry": "Same rebalance and candidates as STRONG MOMENTUM (at each month-start, the <b>top 5 by score</b> among names "
                "with <b>momentum&ge;70, quality&ge;70, growth&ge;60, upside&ge;30 and risk&ge;20</b>, at most <b>3 per sector</b>). "
                "A new name is bought at the open of the rebalance only if Claude rated it <b>BUY before that open</b>; the other "
                "slots stay empty, and a skipped name still in the top 5 the next month is rated again. Names already held are kept "
                "without a new rating. Starts with the 2 November rebalance, the first after the news collection began; the "
                "November and December rebalances were rated afterwards, on 25 December, and are marked as such.",
            "exit": "Same as STRONG MOMENTUM: sold when it <b>drops under the top 15</b> or stops passing the filters.",
        },
        "start": "2026-11-02",
        "account_frac": 1.0,
        "event_driven": True,
    },
    {
        # CONTRARIAN CLAUDE (contrarian_claude_portfolio, 25/12): i ribilanci di CONTRARIAN, ma compra solo i titoli valutati
        # COMPRA da Claude (data/claude_evaluations.json, source contrarian). Event-driven.
        "id": "contrarianclaude", "name": "CONTRARIAN CLAUDE — Cheap Stocks on a Dip, Each One Checked by Claude",
        "benchmark": "SPY",
        "desc": {
            "philosophy": "<b>The monthly picks of CONTRARIAN, checked one by one</b>: the rule buys cheap, stable, still-growing "
                "companies the market has punished. Most fell for a passing reason (fear, an out-of-favour sector, a weak quarter) "
                "and rebound; some are value traps, cheap because the business is shrinking. Before each rebalance Claude reads the "
                "card of each name &mdash; why it fell, results and guidance, analysts' targets, equity and annual reports, macro "
                "theme, news &mdash; and says BUY, WAIT or SKIP with the reason. Every decision is kept below with how the stock did.",
            "entry": "Same rebalance and candidates as CONTRARIAN (at each month-start, the <b>TOP 5 most-discounted</b> names "
                "passing <b>value&ge;60, risk&ge;60, growth&ge;40</b> with a <b>3-month return &le; 0</b>). A name is bought at the "
                "open of the rebalance only if Claude rated it <b>BUY before that open</b>; the other slots stay empty. Starts with "
                "the 2 November rebalance, the first after the news collection began; the November and December rebalances were "
                "rated afterwards, on 25 December, and are marked as such.",
            "exit": "Same as CONTRARIAN: <b>sold at the rebalance 2 months after purchase</b>. A name still held that the rule proposes again is rated again: if Claude rates it <b>SKIP</b>, it is sold earlier, at the open of that rebalance.",
        },
        "start": "2026-11-02",
        "account_frac": 1.0,
        "event_driven": True,
    },
    {
        # SECTOR MOMENTUM DIP CLAUDE (sector_momentum_dip_claude_portfolio, 25/12): i ribilanci di SECTOR MOMENTUM DIP, ma
        # compra solo i titoli nuovi valutati COMPRA da Claude (data/claude_evaluations.json, source regime_dip). Event-driven.
        "id": "regimedipclaude", "name": "SECTOR MOMENTUM DIP CLAUDE — Quality Dips in the Top Sectors, Each One Checked by Claude",
        "benchmark": "SPY",
        "desc": {
            "philosophy": "<b>The monthly picks of SECTOR MOMENTUM DIP, checked one by one</b>: the rule buys the most solid "
                "names that dipped over the last month inside the 3 sectors with the strongest 12-1 momentum. Some are passing "
                "dips that the sector carries back up; others fell on news that changes the company, do not follow their "
                "sector, or look solid only on paper. Before each rebalance Claude reads the card of each new name &mdash; the "
                "dip and its cause, how closely it follows the sector, whether the quality is real, results, analysts, macro "
                "theme, news &mdash; and says BUY, WAIT or SKIP with the reason. Every decision is kept below with how the stock did.",
            "entry": "Same rebalance and candidates as SECTOR MOMENTUM DIP (at each month-start, in each of the <b>3 sectors with "
                "the highest 12-1 momentum</b>, the <b>3 highest by QUALITY</b> among the names with a <b>1-month return &le;0</b> "
                "and a LOW-RISK score of at least 20). A new name is bought at the open of the rebalance only if Claude rated it "
                "<b>BUY before that open</b>; the other slots stay empty, and a skipped name still selected the next month is "
                "rated again. Starts with the 2 November rebalance; the November and December rebalances were rated afterwards, "
                "on 25 December, and are marked as such.",
            "exit": "Same as SECTOR MOMENTUM DIP: sold at the rebalance when it is <b>no longer among the selected</b>.",
        },
        "start": "2026-11-02",
        "account_frac": 1.0,
        "event_driven": True,
    },
    {
        # AI SHAREHOLDER CLAUDE (ai_shareholder_claude_portfolio, 25/12): i segnali di AI SHAREHOLDER, ma entra solo chi e'
        # valutato COMPRA da Claude (data/claude_evaluations.json, source aievents). Event-driven.
        "id": "aieventsclaude", "name": "AI SHAREHOLDER CLAUDE — Buybacks & Dividend Raises, Each Filing Checked by Claude",
        "benchmark": "SPY",
        "desc": {
            "philosophy": "<b>The signals of AI SHAREHOLDER, checked one by one</b>: the rule buys when a company files an 8-K "
                "outside its results with money handed back to shareholders or better guidance. Some are large new buybacks; "
                "others are routine renewals, the yearly dividend raise, small amounts, or news the price already took. "
                "Before each entry Claude reads the card &mdash; what the filing announces, how large the buyback is against the "
                "market value, how much the price already moved, results due in the two weeks, analysts, macro theme, news "
                "&mdash; and says BUY, WAIT or SKIP with the reason. Every decision is kept below with how the stock did.",
            "entry": "Same signals as AI SHAREHOLDER (a <b>relevant 8-K other than results</b> with no negative aspect and a "
                "positive on <b>capital return, guidance or earnings</b>). A signal is bought at the next open only if Claude "
                "rated it <b>BUY before that open</b>. A new filing on a name already held renews it without a new rating. The "
                "signals up to 24 December were rated afterwards, on 25 December, and are marked as such.",
            "exit": "Same as AI SHAREHOLDER: <b>held 10 sessions</b>, renewed by a new qualifying filing.",
        },
        "start": "2026-10-26",
        "event_driven": True,
    },
    {
        # CLAUDE (claude_blend_portfolio, 25/12): le posizioni dei quattro portafogli CLAUDE in un conto solo
        # (unione seduta per seduta, un titolo tenuto da piu' d'uno = una posizione), tutto il capitale diviso fra le
        # posizioni aperte. Parte il 2/11, primo giorno con tutti e quattro attivi.
        "id": "claudeblend", "name": "CLAUDE — The Four Claude Portfolios in One Account",
        "benchmark": "SPY",
        "desc": {
            "philosophy": "<b>The four CLAUDE portfolios run as one real account</b>: SECTOR REBOUND CLAUDE (stocks of a sector "
                "sold too hard), MOMENTUM PULLBACK CLAUDE (dips in a trend), QUALITY CLAUDE (the most solid businesses) and "
                "SMART POST EARNING CLAUDE (smart money right after the results). Four different signals, each stock checked "
                "by Claude before buying: together they hold 7 to 15 names from different angles, so no single signal "
                "drives the account. Unlike ALL, BEST and the other blends, which average the returns of their portfolios, "
                "here every trade happens in the same account, as in BEST 4.",
            "entry": "A stock is bought at the open when <b>any of the four</b> buys it (after Claude's BUY). A stock held by "
                "more than one is a single position. The <b>whole capital</b> ($100,000) is split equally among the open "
                "positions at every entry or exit. Starts on <b>2 November</b>, the first day with all four active; the "
                "names already held that day were bought at its open.",
            "exit": "Sold at the open when <b>the last of the four</b> that held it sells it, with the rules of that portfolio.",
        },
        "start": "2026-11-02",
        "account_frac": 1.0,
        "event_driven": True,
    },
    {
        # BEST 4 (claude_blend_portfolio, 25/12, nome dell'utente): lo stesso conto del blend CLAUDE con i quattro
        # portafogli base, senza il controllo di Claude. Accanto a CLAUDE misura quanto aggiunge il giudizio di Claude.
        "id": "best4", "name": "BEST 4 — Four of the Strongest Portfolios in One Account",
        "benchmark": "SPY",
        "desc": {
            "philosophy": "<b>Four of the strongest portfolios of the site run as one real account</b>: SECTOR REBOUND UPSIDE "
                "(stocks of a sector sold too hard), MOMENTUM PULLBACK (dips in a trend), QUALITY (the most solid "
                "businesses) and SMART POST EARNING (smart money right after the results). Four signals that move "
                "differently: together they hold 25 to 40 names, so no single one drives the account and it sits closer "
                "to the market. Every signal of their rules is bought. They are the same four the CLAUDE portfolios "
                "check: side by side with the CLAUDE blend it shows what Claude's judgement adds, with the same rules and "
                "the same days.",
            "entry": "A stock is bought at the open when <b>any of the four</b> buys it. A stock held by more than one is a "
                "single position. The <b>whole capital</b> ($100,000) is split equally among the open positions at every "
                "entry or exit. Starts on <b>2 November</b>, like the CLAUDE blend; the names already held that day were bought "
                "at its open.",
            "exit": "Sold at the open when <b>the last of the four</b> that held it sells it, with the rules of that portfolio.",
        },
        "start": "2026-11-02",
        "account_frac": 1.0,
        "event_driven": True,
    },
    {
        # ETORO (etoro_plan_portfolio; piano rifatto il 30/12 con l'utente): il conto vero su eToro, 1.073,78 $ (1.000 euro convertiti). Si monitorano
        # cinque portafogli e i titoli si scelgono di volta in volta con le schede di analisi: il portafoglio e' il registro
        # delle scelte (data/etoro_picks.json). Conto proprio (own_account), dal 4/1/2027 come i ribilanci degli altri portafogli.
        "id": "etoroplan", "name": "ETORO — A Portfolio Replicated on eToro: Five Portfolios Watched, Stocks Picked with the Analyses",
        "benchmark": "SPY",
        "desc": {
            "philosophy": "No fixed rule: the candidates of "
                "five portfolios are watched &mdash; MOMENTUM PULLBACK (dips in a trend), SECTOR REBOUND UPSIDE (stocks of a "
                "sector sold too hard), QUALITY (the most solid businesses), SMART POST EARNING (smart money right after the "
                "results) and CYBER REBOUND UPSIDE (cybersecurity leaders bought when tech is oversold; it replaced STRONG "
                "MOMENTUM on 2 January 2027) &mdash; and each stock is chosen case by case "
                "with its <b>analysis</b> (numbers, technical levels, the statistics of its events, news, macro). The plan is "
                "dynamic: it changes as the analyses and the results teach something.",
            "entry": "A stock is bought when its analysis makes the case: which stock, how much and when are decided each "
                "time, among the candidates of the five portfolios. Bought at the open, fractions of a "
                "share allowed. The first picks, META and MSCI, were due on 4 January 2027; on 2 January they were put <b>on hold</b> "
                "until they reach their entry levels.",
            "exit": "Decided with the analysis of each stock: the exit it sets (a date such as the day before the results, "
                "a price level, or the exit of the portfolio it came from), reviewed when the facts change.",
        },
        "start": "2027-01-04",
        "account_frac": 1.0,
        "own_account": True,
        "event_driven": True,
    },
    {
        # TREND FOLLOWING (trend_following_portfolio): trend assoluto sui 28 ETF, pesi per rischio, ribilancio mensile.
        "id": "trendfollow", "name": "TREND FOLLOWING — Every ETF in an Uptrend, Sized by Risk", "benchmark": "SPY",
        "desc": {
            "philosophy": "<b>The defensive part of the basket</b>: hold everything that is going up, and nothing that is "
                "not. No ranking: each of 28 ETFs (11 sectors, US and foreign stock indices, gold, silver, oil, bonds, the "
                "dollar) is judged against its own past. How much is invested is decided by the market &mdash; 21-23 ETFs "
                "in the rallies of 2021 and 2023, only 4 at the end of 2022 (energy, oil, the dollar, utilities) with the rest "
                "in cash. 6-year backtest (Nov 2021-Nov 2026): <b>+6.7% a year</b>, volatility 8.6%, <b>max drawdown -10.8%</b> "
                "(SPY +11.7%, -24.5%); <b>2022 -6.6%</b> while SPY lost 18% and a 60/40 16%. It beats SPY only in falling "
                "years: half SPY and half TREND FOLLOWING made +9.4% a year with a -16.4% drawdown, better than a 60/40 "
                "(+6.6%, -21%).",
            "entry": "At the end of each month, every ETF whose <b>12-1 momentum is positive</b> (return from 12 months to "
                "1 month ago) is held, <b>sized by risk</b>: weight = 20% / its 3-month volatility / 28, at most 3 times the "
                "equal share, no leverage (scaled down if the total goes above 100%). The rest stays in cash. Rebalanced at "
                "the next open: every position is brought back to its new weight.",
            "exit": "An ETF whose 12-1 momentum <b>turns negative</b> at a month-end is sold at the next open. No stop: "
                "a trend following portfolio gives up part of each fall to avoid selling on short swings.",
        },
        "start": "2026-09-01",
        "event_driven": True,
    },
    {
        # EVENT-DRIVEN: MINIMUM VARIANCE, il diversificatore low-beta. Compra i piu' STABILI,
        # non cerca rendimento. Beta ~0, decorrela dal resto. Posizioni dinamiche.
        "id": "minvar", "name": "MINIMUM VARIANCE — Low Beta", "benchmark": "SPY",
        "desc": {
            "philosophy": "<b>The diversifier, not a return engine</b>: hold the most stable S&P 500 "
                "names to anchor the blend. <b>Near-zero beta</b> and only ~0.3 correlated "
                "with the contrarian, so it decouples from the rest. Flat on its own, but it lowers "
                "the blend's beta and drawdown and holds up when the market falls — an insurance sleeve.",
            "entry": "At each month-start, buy the <b>TOP 5 MOST STABLE</b> names (<b>risk&ge;85</b>) "
                "that also clear a <b>sanity floor (value, quality, growth and momentum &ge;20)</b> — so "
                "stable-but-rotten bond-proxies (e.g. quality=2, value=13) are dropped; upside is left out, "
                "it swings with every analyst target revision — equal-weight, <b>capped at 1 "
                "per GICS sector</b>, and <b>only if not already held</b> (a top 5 name you own is kept).",
            "exit": "Hysteresis band: sell a name only when it <b>drops below the top-15</b> by "
                "stability (a 6th-15th name is kept, low turnover). So the number of holdings "
                "<b>drifts (typically 5-7), not a fixed 5</b>.",
        },
        "start": "2026-09-01",
        "account_frac": 1.0,   # conto: tutto il capitale diviso fra le posizioni (sempre 5+ titoli; 21/12)
        "event_driven": True,
    },
]

SIM_MONTHS = 12   # mesi di storico simulato all'indietro

# Soglie dei filtri, ESPOSTE al frontend: servono al ranking filtrato (stocks.html?pf=<id>) e
# a evidenziare quali valori di un titolo in portafoglio sono finiti fuori soglia.
# Sono in forma dichiarativa (colonna -> minimo, con gruppi in OR) perche' i filtri veri in
# portfolio.py sono lambda Python, non serializzabili. DUPLICAZIONE CONSAPEVOLE, coperta da
# un test che verifica che i due selezionino gli stessi titoli: se qualcuno cambia una soglia
# di la' e non qui, il test diventa rosso invece di lasciare il sito a mentire.
# NON PUBBLICATI (08/11, deciso con l'utente): BIG MOVERS teneva 60+ titoli, impraticabile da replicare. Il motore
# continua a girare (data/portfolio_state_bigmovers.json) per le statistiche sui driver, ma non va sul sito, ne' nei
# blend, ne' nel 'detenuto da un portafoglio' di AI NEWS.
HIDDEN = {"bigmovers", "trendfollow", "multimom"}   # 19/12 TREND FOLLOWING e MULTI-ASSET MOMENTUM nascosti su richiesta (continuano a girare)

FILTER_SPEC = {
    # BALANCED BEST (26/10): top 5 per score_100 tra i titoli con TUTTI i 6 fattori >= 30 (nessun punto debole).
    # Prima momentum>=60 + lowrisk>=50 (-1.6%); floor 30 circa +1.4% su 2 ribilanci, floor 20 fa entrare titoli con un
    # fattore debole (NVDA, AVGO, UBER: -8%), da 50 in su passano solo 4-5 titoli.
    "core": {"all": {"value": 30, "quality": 30, "momentum": 30, "lowrisk": 30, "growth": 30, "upside": 30}},
    # STRONG MOMENTUM (08/11, deciso con l'utente: "troppo volatile"): momentum 80->70, growth 70->60, upside 45->30,
    # lowrisk 5->20, + massimo 3 per settore (rebuild_rebal.SECTOR_CAP). Forward 2/9-6/11 (3 ribilanci): REAL -19.2% ->
    # -2.2%, vol 38% -> 24%, max DD -27% -> -9%, ~5 titoli invece di 3-4 (il collo di bottiglia era upside>=45);
    # correlazione media con gli altri 0.24 (resta diversificante). Upside tolto del tutto: piu' titoli ma rende meno.
    "aggressive": {"all": {"quality": 70, "momentum": 70, "growth": 60, "upside": 30, "lowrisk": 20}},
    # SMART MONEY TOP 5 (12/11, deciso con l'utente): smart >= 7 + VALUE >= 30 + UPSIDE >= 30. Prima: (value|upside >= 71)
    # e (momentum|growth >= 71). Provati sul forward test 2/9-6/11 un filtro alla volta (momentum peggiora sempre: a 70
    # -12%; quality e growth peggiorano; value, upside, lowrisk aiutano) e le combinazioni a 30: value+upside +10.3% contro
    # +3.6% (corr 0.93 con la versione di prima), lowrisk da solo +6.6% ma un altro portafoglio (0.58), tutti e tre +3.5%
    # con 2 soli candidati il 30/9. Rischio noto: il 30/9 i candidati erano 4 (come prima). smart_bonus a 6 peggiorava.
    "smartmoney": {"all": {"smartmoney": 7, "value": 30, "upside": 30}},
    # SMART DIFENSIVO: stesso SEGNALE smart money (insider/buyback/politici) dello smartmoney, ma
    # filtrato sui titoli STABILI (lowrisk>=60, il 40% meno volatile). Soglia smart_bonus a 6 (non 7)
    # per allargare il pool sui titoli tranquilli, che raramente hanno il segnale FORTE. L'incrocio
    # "smart money su titoli noiosi" da' beta NEGATIVO (~-0.3, copertura) e decorrela dallo smartmoney
    # aggressivo (corr -0.12): titoli come AEP/KO/CB/EQIX/JNJ/AAPL invece di NVDA/MRNA.
    "smartdef": {"all": {"smartmoney": 6, "lowrisk": 60}},
    # NB i contrarian (contrarian, contrarian_aggr) NON sono qui: sono event-driven e il loro
    # ingresso richiede il DIP di prezzo (ret 3m<=0), che non e' un percentile del ranking e non
    # e' esprimibile come soglia. Il frontend li mostra via holdings/exited reali, non col ranking
    # filtrato. FILTER_SPEC copre solo i portafogli a ribilancio di portfolio.py (core/aggr/smart).
}


def _rules() -> dict:
    """REGOLE DI SELEZIONE in forma ordinata (08/11, pagina STOCKS ?pf=<id>): filtri, ordine, acquisti, uscita.
    Le soglie vengono dalle COSTANTI dei motori, cosi' la pagina non resta indietro se cambiano."""
    from src.portfolio import (contrarian_portfolio as ct, contrarian_aggressive_portfolio as ca, minvar_portfolio as mv,
                               quality_portfolio as ql, balanced_dip_portfolio as bd, smart_dip_portfolio as sd,
                               regime_portfolio as rg, regime_dip_portfolio as rdp, rebuild_rebal as rr,
                               longterm_portfolio as lt)
    L = {"value": "VALUE", "quality": "QUALITY", "momentum": "MOMENTUM", "lowrisk": "LOW-RISK", "growth": "GROWTH",
         "upside": "UPSIDE", "smartmoney": "SMART MONEY"}
    spec = lambda s: [f"{L[k]} ≥ {v}" for k, v in (s.get("all") or {}).items()] + \
        [" or ".join(f"{L[k]} ≥ {v}" for k, v in g.items()) for g in (s.get("any") or [])]
    top = f"the top {rr.TOP_ENTRY} at each month-start"
    keep = f"sold at the next rebalance when it falls below #{rr.TOP_EXIT} or fails the filters"
    out = {pid: {"filters": spec(FILTER_SPEC[pid]), "order": "total score, highest first",
                 "buy": top + (f" (at most {rr.SECTOR_CAP[pid]} per sector)" if rr.SECTOR_CAP.get(pid) else ""), "exit": keep}
           for pid in ("core", "aggressive", "smartmoney", "smartdef")}
    out["balanced_dip"] = {"filters": spec(bd.SPEC) + ["1-month return ≤ 0"], "order": "1-month return, biggest drop first",
                           "buy": top, "exit": keep}
    out["smartdip"] = {"filters": spec(sd.SPEC) + ["1-month return ≤ 0"], "order": "total score, highest first",
                       "buy": top, "exit": keep}
    out["minvar"] = {"filters": [f"LOW-RISK ≥ {mv.LOWRISK_MIN}"] + [f"{L[k]} ≥ {v}" for k, v in mv.SANITY_MIN.items()],
                     "order": "LOW-RISK, highest first (one per sector first)", "buy": f"the top {mv.TOP_ENTRY} at each month-start",
                     "exit": f"sold at the next rebalance when it falls below #{mv.TOP_EXIT} or fails the filters"}
    out["quality"] = {"filters": [f"LOW-RISK ≥ {ql.LOWRISK_MIN}"], "order": "QUALITY, highest first",
                      "buy": f"the top {ql.TOP_ENTRY} at each month-start (at most {ql.MAX_PER_SECTOR} per sector)",
                      "exit": f"held {ql.HOLD_REB} months; renewed if still in the top {ql.TOP_ENTRY} at that rebalance"}
    out["contrarian"] = {"filters": [f"VALUE ≥ {ct.VALUE_MIN}", f"LOW-RISK ≥ {ct.LOWRISK_MIN}", f"GROWTH ≥ {ct.GROWTH_MIN}",
                                     f"3-month return ≤ {ct.RET3M_MAX:g}"],
                         "order": "3-month return, most fallen first", "buy": f"the top {ct.TOP_N} at each month-start",
                         "exit": f"sold at the rebalance {ct.HOLD_REB} months after purchase, wherever it ranks"}
    out["contrarian_aggr"] = {"filters": [f"MOMENTUM ≥ {ca.MOM_MIN}", f"LOW-RISK > {ca.LOWRISK_MIN}",
                                          f"3-month return ≤ {ca.RET3M_MAX:g}"],
                              "order": "VALUE + QUALITY, highest first (one per sector first)",
                              "buy": f"the top {ca.TOP_N} at each month-start (at most {ca.MAX_PER_SECTOR} per sector)",
                              "exit": f"sold at the rebalance {ca.HOLD_REB} months after purchase, wherever it ranks"}
    out["regime"] = {"filters": [f"sector among the top {rg.TOP_SECTORS} by 12-1 momentum"],
                     "order": "VALUE inside each sector, highest first", "buy": f"{rg.PER_SECTOR} per sector at each month-start",
                     "exit": "sold at the next rebalance when it is no longer chosen"}
    out["regime_dip"] = {"filters": [f"sector among the top {rg.TOP_SECTORS} by 12-1 momentum", "1-month return ≤ 0",
                                     f"LOW-RISK ≥ {rdp.LOWRISK_MIN}"],
                         "order": "QUALITY inside each sector, highest first",
                         "buy": f"{rdp.PER_SECTOR} per sector at each month-start",
                         "exit": "sold at the next rebalance when it is no longer chosen"}
    out["longterm"] = {"filters": ["BUSINESS CHECK verdict: GOOD BUSINESS, FAIR PRICE", f"QUALITY ≥ {lt.QUALITY_MIN}"],
                       "order": "discount to the estimated value, cheapest first",
                       "buy": f"up to {lt.TOP_N} names, at the start and at the first session of each month",
                       "exit": "sold at the monthly rebalance when it is no longer GOOD BUSINESS, FAIR PRICE"}
    from src.portfolio import post_earning_portfolio as pe
    out["postearning"] = {"filters": [f"results expected in the next {pe.CAND_DAYS} days"],
                          "order": "results date, soonest first (grouped by date)",
                          "buy": f"only if within {pe.POST_EARN_SESSIONS} sessions after the results the smart money score "
                                 f"goes from 0 to {pe.SMART_APPEAR}+ (new buyback, insider buy, admitted politician) and the "
                                 "8-K has no negative aspect; bought at the next open",
                          "exit": f"sold at the next open after the score stays below {pe.SMART_HOLD} for 2 sessions"}
    from src.portfolio import sector_rebound_portfolio as srp, etf_rebound_portfolio as erp
    out["sectorrebound"] = {"filters": [f"sector ETF RSI14 < {erp.RSI_IN} or {abs(erp.Z_IN):g} st.dev. below its 20-day average "
                                        f"(near: RSI14 < {srp.NEAR_RSI} or z < {srp.NEAR_Z:g})"],
                            "order": f"sectors closest to oversold first (lowest RSI14); inside each sector UPSIDE, highest "
                                     f"first (the top {srp.CAND_PER_SECTOR} shown)",
                            "buy": f"the top {srp.PER_SECTOR} of an oversold sector at the next open (at most {srp.MAX_POS} "
                                   "positions, most oversold sectors first)",
                            "exit": f"the {srp.PER_SECTOR} names are sold together at the next open when the ETF RSI14 is "
                                    f"back above {erp.RSI_OUT} or after {erp.MAX_HOLD} sessions"}
    from src.portfolio import cyber_rebound_portfolio as cyb
    out["cyberrebound"] = {"filters": [f"{cyb.SIGNAL_ETF} RSI14 < {erp.RSI_IN} or {abs(erp.Z_IN):g} st.dev. below its "
                                       "20-day average",
                                       f"stock above its {cyb.MA_LONG}-day average",
                                       "cybersecurity stocks of the S&P 500: " + ", ".join(cyb.UNIVERSE)],
                           "order": "UPSIDE, highest first",
                           "buy": f"up to {cyb.MAX_POS} positions at the next open after the signal",
                           "exit": f"each stock sold at the next open after {cyb.HOLD} sessions"}
    out["longterm_all"] = {"filters": ["BUSINESS CHECK verdict: GOOD BUSINESS, FAIR PRICE"],
                           "order": "discount to the estimated value, cheapest first",
                           "buy": "every name that passes, at the start and at the first session of each month",
                           "exit": "sold at the monthly rebalance when it is no longer GOOD BUSINESS, FAIR PRICE"}
    return out


def _cand_hist(pid: str):
    path = data(f"portfolio_state_{pid}.json")
    if not os.path.exists(path):
        return None
    with open(path) as f:
        return json.load(f).get("cand_hist")


def candidates_history(result: list):
    """web/candidates_hist.json (08/11, pagina STOCKS ?pf=<id>): per ogni portafoglio a ribilancio i candidati di ogni
    data del ranking + le regole; e i punteggi DI QUEL GIORNO dei titoli che compaiono (ranking_history), cosi' la
    tabella di una data passata non mostra i punteggi di oggi. File a parte: lo carica solo quella pagina."""
    pf, need = {}, {}
    rules = _rules()
    for p in result:
        h = _cand_hist(p["id"])
        if not h or not h.get("dates"):
            continue
        pf[p["id"]] = dict(h, rules=rules.get(p["id"]))
        held_on = {r["date"]: [x["ticker"] for x in r.get("detail") or []] for r in p.get("live") or []}
        for d, items in h["dates"].items():
            need.setdefault(d, set()).update(it[0] for it in items)
            need[d].update(held_on.get(d, []))
    f = {}
    if need and os.path.exists(data("ranking_history.csv")):
        rh = pd.read_csv(data("ranking_history.csv"))
        rh["date"] = pd.to_datetime(rh["date"]).dt.strftime("%Y-%m-%d")
        cols = ["rank", "score_100", "value_p", "quality_p", "momentum_p", "lowrisk_p", "growth_p", "upside_p", "smart_bonus"]
        rh = rh[rh["date"].isin(need)]
        for d, sub in rh.groupby("date"):
            sub = sub[sub["ticker"].isin(need[d])]
            f[d] = {r["ticker"]: [None if pd.isna(r[c]) else int(round(r[c])) for c in cols] for _, r in sub.iterrows()}
    path = web("candidates_hist.json")
    with open(path, "w") as fh:
        json.dump({"cols": ["rank", "score", "value", "quality", "momentum", "lowrisk", "growth", "upside", "smartmoney"],
                   "pf": pf, "f": f}, fh, separators=(",", ":"))
    print(f"Salvato {path}: storico candidati di {len(pf)} portafogli, {len(f)} date.")


def _history(pid: str) -> list:
    path = data(f"portfolio_state_{pid}.json")
    return json.load(open(path)).get("history", []) if os.path.exists(path) else []


def account(pid: str, opens, frac: float = acc.FRACTION) -> dict | None:
    """CONTO del portafoglio (src.portfolio.account, 21/12): $100.000, una quota `frac` del capitale divisa fra le
    posizioni aperte a ogni ingresso o uscita (meta' di norma; tutto per i mensili con sempre 5+ titoli, campo
    account_frac in PORTFOLIOS), sugli ingressi e le uscite registrati dal motore. `opens`: il cache delle aperture
    gia' completato da main() (qui non si scarica nulla)."""
    hist = _history(pid)
    if not hist:
        return None
    return acc.simulate(hist, lambda t, d: price_cache._open_lookup(opens, t, d), frac=frac)


def _bench_px(bench: str, d: str, cache, opens) -> float | None:
    """Benchmark all'apertura del giorno d (si compra e si vende all'apertura); riserva: la chiusura della seduta prima."""
    o = price_cache._open_lookup(opens, bench, d)
    if o:
        return float(o)
    s = price_cache.series(cache, bench)
    s = s[s.index < pd.Timestamp(d)]
    return float(s.iloc[-1]) if len(s) else None


def _bench_ret(bench: str, d_in, d_out, cache, opens) -> float | None:
    """Rendimento % del benchmark comprato e venduto negli stessi giorni dell'operazione (aperta: all'ultima chiusura)."""
    if not d_in:
        return None
    a = _bench_px(bench, d_in, cache, opens)
    if d_out:
        b = _bench_px(bench, d_out, cache, opens)
    else:
        s = price_cache.series(cache, bench)
        b = float(s.iloc[-1]) if len(s) else None
    return round((b / a - 1) * 100, 2) if a and b else None


def attach_account(holdings: list, exited: list, A: dict | None, bench: str, cache, opens) -> list:
    """Valore, peso e utile del CONTO su ogni titolo (al posto dei EUR2000 a titolo di prima) e il benchmark negli stessi
    giorni di ogni operazione. Ritorna gli item per trade_stats (aperte all'ultima chiusura)."""
    rows = A["rows"] if A else []
    eq = rows[-1]["equity"] if rows else None
    last = {x["ticker"]: x for x in (rows[-1]["holdings"] if rows else [])}
    trades = A["trades"] if A else []
    pnl_open = {t["ticker"]: t["pnl"] for t in trades if not t["out"]}
    pnl_closed = {(t["ticker"], t["in"]): t["pnl"] for t in trades if t["out"]}
    items = []
    for h in holdings:
        x = last.get(h["ticker"])
        h.pop("cost", None)
        h["value"] = round(x["value"], 2) if x else None
        h["weight"] = round(x["value"] / eq * 100, 1) if x and eq else None
        h["profit"] = round(pnl_open[h["ticker"]], 2) if h["ticker"] in pnl_open else None
        h["bret"] = _bench_ret(bench, h.get("buy_date"), None, cache, opens)
        items.append({"ret": h.get("ret_live"), "bret": h["bret"], "open": True})
    for e in exited:
        pr = pnl_closed.get((e["ticker"], e.get("buy_date")))
        e["profit"] = round(pr, 2) if pr is not None else None
        e["bret"] = _bench_ret(bench, e.get("buy_date"), e.get("exit_date"), cache, opens)
        items.append({"ret": e.get("ret"), "bret": e["bret"]})
    return items


def sector_contrib(A: dict | None, total) -> dict | None:
    """CONTRIBUTO PER SETTORE del conto: utile in dollari di ogni giro (ribilanci compresi) diviso il capitale, in
    punti di rendimento; sommati danno il rendimento del conto. all: tutti i giri; now: quelli ancora aperti."""
    if not A or not A["trades"]:
        return None
    cap = A["capital"]

    def by_sector(trs):
        out = {}
        for t in trs:
            c = out.setdefault(SECTOR.get(t["ticker"]) or "Other", {"pt": 0.0, "usd": 0.0, "tks": set()})
            c["pt"] += t["pnl"] / cap * 100
            c["usd"] += t["pnl"]
            c["tks"].add(t["ticker"])
        return {s: {"pt": round(v["pt"], 3), "usd": round(v["usd"]), "tks": sorted(v["tks"])} for s, v in out.items()}
    return {"all": by_sector(A["trades"]), "now": by_sector([t for t in A["trades"] if not t["out"]]), "total": total}


def internal_corr(pid: str, cache) -> dict | None:
    """Correlazione INTERNA: quanto i TITOLI dentro il portafoglio si muovono insieme. Matrice NxN
    sui rendimenti giornalieri (dal cache prezzi) + un numero sintetico = correlazione media delle
    coppie (bassa = portafoglio ben diversificato al suo interno, alta = titoli ridondanti). Diverso
    dalla correlazione TRA portafogli (recap.json).

    SOLO i titoli ATTIVI oggi (positions correnti): la metrica descrive la diversificazione del
    portafoglio che detieni ORA, non di titoli usciti mesi fa che non contribuiscono piu' al rischio.
    Finestra = TUTTA la storia prezzi disponibile nel cache (non solo dal forward-test): la
    correlazione tra due titoli e' una proprieta' stabile, piu' dati = stima piu' affidabile."""
    path = data(f"portfolio_state_{pid}.json")
    if not os.path.exists(path):
        return None
    tickers = sorted(json.load(open(path)).get("positions", {}).keys())
    if len(tickers) < 2:
        return None
    # rendimenti giornalieri dei titoli attivi, su tutta la storia prezzi disponibile nel cache
    cols = {}
    for tk in tickers:
        s = price_cache.series(cache, tk)
        if s is None or len(s) < 3:
            continue
        cols[tk] = s.pct_change()
    if len(cols) < 2:
        return None
    rets = pd.DataFrame(cols).dropna(how="all")
    cc = rets.corr().round(2)
    labels = list(cc.columns)
    rows = [[None if pd.isna(v) else float(v) for v in cc.loc[r]] for r in labels]
    # media delle coppie OFF-diagonale (la diagonale e' sempre 1)
    off = [cc.iat[i, j] for i in range(len(labels)) for j in range(len(labels))
           if i < j and not pd.isna(cc.iat[i, j])]
    avg = round(float(np.mean(off)), 2) if off else None
    return {"labels": labels, "rows": rows, "avg": avg}


def _px_at(cache, tk: str, ts) -> float | None:
    """Chiusura di `tk` alla data `ts` (esatta, non l'ultima disponibile): serve per il
    dettaglio per-seduta, dove un prezzo di un altro giorno falserebbe la variazione."""
    if tk not in cache.columns:
        return None
    try:
        v = cache.at[ts, tk]
    except (KeyError, TypeError):
        return None
    return float(v) if pd.notna(v) else None


def holdings_and_exited(pid: str, cache, start: str) -> tuple[list, list]:
    """Dai positions/history dello STATO ricava i titoli ATTIVI (in portafoglio oggi) e quelli
    USCITI (comprati e poi venduti a un ribilancio). Non usa la lista hardcoded PORTFOLIOS,
    che resta ferma all'avvio e si disallinea dopo le rotazioni.

    ATTIVI: le positions correnti, con rendimento dal prezzo di acquisto reale (buy_price) a oggi.
    USCITI: ticker apparsi nei `holdings` storici ma non piu' nelle positions. Per ognuno il
    rendimento FATTO mentre era in portafoglio = da buy_price all'ultimo prezzo detenuto, con
    le date di ingresso/uscita e le sedute di permanenza."""
    path = data(f"portfolio_state_{pid}.json")
    if not os.path.exists(path):
        return [], []
    with open(path) as f:
        st = json.load(f)
    positions = st.get("positions", {})
    hist = st.get("history", [])
    attivi_tk = set(positions)

    # ATTIVI: dalle positions reali. Prezzo e rendimento live dal buy_price registrato.
    attivi = []
    for tk, pos in positions.items():
        full = price_cache.series(cache, tk)
        if not len(full):
            continue
        last_px = float(full.iloc[-1])
        s12 = full.tail(SIM_MONTHS * 22)
        ret_12m = (s12.iloc[-1] / s12.iloc[0] - 1) * 100 if len(s12) > 1 else None
        bp = pos.get("buy_price")
        ret_live = (last_px / bp - 1) * 100 if bp else None
        # CAPITALE investito su questo titolo: 'cost' (somma acquisti) se tracciato, altrimenti
        # shares*buy_price (event-driven: POSITION_EUR per posizione). value = valore di mercato.
        cost = pos.get("cost")
        if cost is None and bp:
            cost = round(pos.get("shares", 0) * bp, 2)
        attivi.append({"ticker": tk, "price": round(last_px, 2),
                       "sector": SECTOR.get(tk),              # settore GICS (per il recap COMPARE)
                       "ret_12m": round(ret_12m, 1) if ret_12m is not None else None,
                       "ret_live": round(ret_live, 2) if ret_live is not None else None,
                       "buy_price": round(bp, 2) if bp else None,
                       "buy_date": pos.get("buy_date"),
                       "cost": cost,                          # capitale versato sul titolo
                       "value": round(pos.get("shares", 0) * last_px, 2),  # valore di mercato
                       "buys": pos.get("buys", [])})          # storico acquisti (per il dettaglio)

    # USCITI: ricostruiti dai `holdings` congelati di ogni seduta, come GIRI (ingresso -> uscita). Un titolo che
    # esce e poi RIENTRA ha piu' giri: prima ne restava uno solo per ticker e, se il titolo era di nuovo in
    # portafoglio, la sua uscita precedente spariva (BALANCED BEST: JCI e MSFT usciti il 1/10, ricomprati il 2/11).
    giri, aperti = [], {}
    prev = set()
    for h in hist:
        cur = set()
        for x in h.get("holdings", []):
            tk = x["ticker"]
            cur.add(tk)
            g = aperti.get(tk)
            if g is None:
                g = aperti[tk] = {"ticker": tk, "buy_date": h["date"], "sedute": 0}
            g["buy_price"] = x.get("buy_price")      # l'ultimo: e' il costo su cui il motore calcola il realizzato
            g["last_price"] = x.get("price")
            g["last_date"] = h["date"]
            g["shares"] = x.get("shares")
            g["sedute"] += 1
        for tk in prev - cur:                          # non piu' detenuto: giro chiuso
            giri.append(aperti.pop(tk))
        prev = cur
    # i giri ancora aperti a fine storia sono le posizioni attuali (gia' tra gli ATTIVI)

    # EXIT PRICE all'OPEN della seduta DOPO l'ultima detenuta: il titolo si vende all'apertura
    # della prima seduta in cui non e' piu' in portafoglio (coerente col modello open X+1), non
    # all'ultima chiusura detenuta. Scarico gli open necessari.
    sedute_idx = {d: i for i, d in enumerate(cache.index)}
    sedute_list = list(cache.index)
    nxt = lambda g: (sedute_list[sedute_idx[pd.Timestamp(g["last_date"])] + 1].strftime("%Y-%m-%d")
                     if pd.Timestamp(g["last_date"]) in sedute_idx
                     and sedute_idx[pd.Timestamp(g["last_date"])] + 1 < len(sedute_list) else None)
    exit_opens_need = [(g["ticker"], nxt(g)) for g in giri if nxt(g)]
    exit_opens = price_cache.ensure_opens(exit_opens_need) if exit_opens_need else price_cache.load_opens()

    exited = []
    for g in giri:
        tk, bp = g["ticker"], g.get("buy_price")
        # prezzo d'uscita = OPEN della seduta dopo l'ultima detenuta; fallback all'ultima chiusura
        exit_date, lp = g["last_date"], None
        nd = nxt(g)
        if nd:
            lp = price_cache.open_price(exit_opens, tk, nd)
            if lp is not None:
                exit_date = nd
        if lp is None:
            lp = g.get("last_price")      # fallback: ultima chiusura detenuta
        ret = (lp / bp - 1) * 100 if (bp and lp) else None
        sh = g.get("shares")
        profit = round(sh * (lp - bp), 2) if (sh and bp and lp) else None
        exited.append({"ticker": tk,
                       "sector": SECTOR.get(tk),              # settore GICS (colonna SECTOR degli usciti)
                       "buy_price": round(bp, 2) if bp else None,
                       "exit_price": round(lp, 2) if lp else None,
                       "ret": round(ret, 1) if ret is not None else None,
                       "profit": profit,     # utile/perdita in EUR realizzato su questa uscita
                       "buy_date": g["buy_date"], "exit_date": exit_date,
                       "sessions": g["sedute"]})
    exited.sort(key=lambda x: x["exit_date"], reverse=True)   # usciti di recente in cima
    return attivi, exited


def _candidates(pid: str):
    """Candidati di oggi salvati dal motore nello stato (None per i live e per chi non li calcola)."""
    path = data(f"portfolio_state_{pid}.json")
    if not os.path.exists(path):
        return None
    with open(path) as f:
        return json.load(f).get("candidates")


def sim_series(cache, tickers, benchmark):
    """Serie giornaliera equal-weight del portafoglio vs benchmark, ultimi SIM_MONTHS (SIMULATA,
    look-ahead). Prezzi dal cache. Ritorna lista {date, port, bench} normalizzati a 100."""
    need = tickers + [benchmark]
    missing = [t for t in need if t not in cache.columns]
    if missing:
        raise RuntimeError(f"price cache incompleto per {missing}: rigenera il cache prima dell'export")
    win = cache[tickers + [benchmark]].tail(SIM_MONTHS * 22).dropna()
    if not len(win):
        raise RuntimeError(f"nessuna riga completa nel cache per {need}")
    norm = win[tickers] / win[tickers].iloc[0]
    port = norm.mean(axis=1) * 100
    bench = win[benchmark] / win[benchmark].iloc[0] * 100
    return [{"date": dt.strftime("%Y-%m-%d"),
             "port": round(float(port[dt]), 2),
             "bench": round(float(bench[dt]), 2)} for dt in win.index]


def live_series(A: dict | None, benchmark: str, cache) -> list:
    """Serie LIVE del CONTO (account(): $100.000, meta' del capitale divisa fra le posizioni aperte) contro il
    benchmark sulle stesse date, base 100 dal giorno in cui il conto si ATTIVA (primo acquisto, all'apertura).
    Per seduta: port (indice del conto), value (patrimonio), invested, cash, realized (utile delle operazioni
    chiuse), variazione del giorno e il dettaglio per titolo (prezzo, variazione, valore, peso, dall'acquisto)."""
    rows = (A or {}).get("rows") or []
    if not rows:
        return []
    cap = A["capital"]
    dates = [r["date"] for r in rows]
    act = next((r["date"] for r in rows if r["invested"] > 0), None)
    # benchmark: base = la sua apertura nel giorno di attivazione (riserva: la chiusura della seduta prima)
    bser = price_cache.series(cache, benchmark)
    b0 = None
    if act is not None:
        o = price_cache.open_price(price_cache.ensure_opens([(benchmark, act)]), benchmark, act)
        before = bser[bser.index < pd.Timestamp(act)]
        b0 = o or (float(before.iloc[-1]) if len(before) else None)
    out, prev_p, prev_b, prev_h = [], None, None, {}
    for r in rows:
        d = r["date"]
        bp = bser[bser.index <= pd.Timestamp(d)]
        bp = float(bp.iloc[-1]) if len(bp) else None
        if b0 is None and act is not None and d >= act and bp is not None:
            b0 = bp
        b_idx = 100.0 if act is None or d < act else (bp / b0 * 100 if (bp and b0) else None)
        idx = r["equity"] / cap * 100
        row = {"date": d, "port": round(idx, 2), "bench": round(b_idx, 2) if b_idx is not None else None,
               "value": round(r["equity"], 2), "invested": round(r["invested"], 2), "cash": round(r["cash"], 2),
               "realized": round(r["realized"], 2)}
        if prev_p is not None:
            row["day_port"] = round((idx / prev_p - 1) * 100, 2)
            if b_idx is not None and prev_b:
                row["day_bench"] = round((b_idx / prev_b - 1) * 100, 2)
        # DETTAGLIO per titolo: chi e' entrato oggi parte dal prezzo d'acquisto (l'apertura), gli altri dalla chiusura di ieri
        det = []
        for x in r["holdings"]:
            tk, px, buy = x["ticker"], x["price"], x.get("buy_price")
            entered = tk not in prev_h
            base = buy if entered else prev_h[tk]["price"]
            det.append({"ticker": tk, "price": round(px, 2), "day": round((px / base - 1) * 100, 2) if base else None,
                        "entered": entered, "value": round(x["value"], 2),
                        "since_buy": round((px / buy - 1) * 100, 2) if buy else None})
        # VENDUTI oggi all'apertura (25/12): variazione dalla chiusura di ieri al prezzo di vendita. A parte da `detail`
        # (che resta 'tenuti a fine seduta': lo usano la composizione storica e la pagina STOCKS)
        sold = [{"ticker": s["ticker"], "price": round(s["price"], 2),
                 "day": round((s["price"] / s["prev"] - 1) * 100, 2) if s.get("prev") else None,
                 "value": round(s["shares"] * s["price"], 2),
                 "since_buy": round((s["price"] / s["buy_price"] - 1) * 100, 2) if s.get("buy_price") else None}
                for s in r.get("sold") or []]
        if sold:
            row["sold"] = sorted(sold, key=lambda x: -x["value"])
        if det or sold:
            tot = r["equity"] or 1
            for x in det:
                x["weight"] = round(x["value"] / tot * 100, 1)
            det.sort(key=lambda x: -x["value"])
            if r["cash"] > 0.5:
                det.append({"ticker": "CASH", "price": None, "day": 0.0, "value": round(r["cash"], 2),
                            "since_buy": None, "weight": round(r["cash"] / tot * 100, 1)})
            row["detail"] = det
        out.append(row)
        prev_p, prev_b, prev_h = idx, b_idx, {x["ticker"]: x for x in r["holdings"]}
    # solo dal giorno di attivazione; il primo giorno rende gia' (si compra all'apertura)
    if act is None:
        return []
    out = [r for r in out if r["date"] >= act]
    if out:
        out[0]["day_port"] = round(out[0]["port"] - 100, 2)
        if out[0].get("bench") is not None:
            out[0]["day_bench"] = round(out[0]["bench"] - 100, 2)
    return out


def _pending(pid: str) -> dict | None:
    """Operazioni alla PROSSIMA APERTURA (src.portfolio.next_open): {date, buy: [{ticker, why}],
    sell: [{ticker}]}; None se non calcolate o se non c'e' niente da fare."""
    try:
        x = json.load(open(data("next_open.json"))).get(pid)
    except Exception:
        return None
    return x if x and (x.get("buy") or x.get("sell")) else None


def main():
    cache = price_cache.load()   # LEGGE soltanto (il refresh completo aggiorna il cache)
    # aperture che servono ai conti (ribilanci e uscite) e al benchmark (operazioni): scaricate tutte insieme
    shown = [p for p in PORTFOLIOS if p["id"] not in HIDDEN]
    pairs = []
    for p in shown:
        hist = _history(p["id"])
        pairs += acc.open_pairs(hist) + [(p["benchmark"], h["date"]) for h in hist]
    opens = price_cache.ensure_opens_batch(pairs, verbose=True)

    result = []
    for p in PORTFOLIOS:
        if p["id"] in HIDDEN:       # calcolati ma non pubblicati (solo statistiche)
            continue
        bench = p["benchmark"]
        event_driven = p.get("event_driven", False)
        # ATTIVI (dalle positions reali) + USCITI: la lista hardcoded p["tickers"] resta
        # all'avvio e si disallinea dopo le rotazioni -> non piu' usata qui.
        holdings, exited = holdings_and_exited(p["id"], cache, p["start"])
        # CONTO (21/12, regola Darwinex Zero): $100.000, meta' del capitale (tutto per i mensili diversificati)
        # divisa fra le posizioni aperte
        A = account(p["id"], opens, p.get("account_frac", acc.FRACTION))
        if p.get("own_account"):     # 26/12 ETORO: il conto lo calcola il portafoglio (posizioni fisse, commissioni)
            _st = json.load(open(data(f"portfolio_state_{p['id']}.json"))) if os.path.exists(data(f"portfolio_state_{p['id']}.json")) else {}
            A = _st.get("account") if (_st.get("account") or {}).get("rows") else None
        live = live_series(A, bench, cache)
        trade_items = attach_account(holdings, exited, A, bench, cache, opens)

        # BACKTEST tolto (11/11, deciso con l'utente: "poco indicativo"): simulava 12 mesi con i titoli di OGGI
        # (look-ahead). Non si calcola piu' e la pagina mostra solo il forward test reale.
        sim, perf_sim = [], None

        perf_live = None
        if live and live[-1]["bench"] is not None:
            benchret = round(live[-1]["bench"] - 100, 1)
            real = round(live[-1]["port"] - 100, 1)
            perf_live = {
                # rendimento del CONTO dall'attivazione ('real' per compatibilita': brief, pagina NEWS, Telegram)
                "real": real,
                "capital": A["capital"], "frac": A["frac"],
                "bench": benchret,
                "extra": round(real - benchret, 1),
                "port": real,
                # media delle OPERAZIONI contro il benchmark comprato e venduto negli stessi giorni
                "trades": acc.trade_stats(trade_items)}

        it = PORTFOLIO_IT.get(p["id"], {})   # testi italiani (texts_it.py): se mancano la pagina usa l'inglese
        result.append({"id": p["id"], "name": p["name"], "desc": p["desc"],
                       "desc_it": {k: v for k, v in it.items() if k in ("philosophy", "entry", "exit") and v},
                       "tagline_it": it.get("tagline", ""),
                       "start": p["start"], "benchmark": bench,
                       "filters": FILTER_SPEC.get(p["id"]),
                       "event_driven": event_driven,
                       "holdings": holdings, "exited": exited, "sim": sim, "live": live,
                       "perf_sim": perf_sim, "perf_live": perf_live,
                       "internal_corr": internal_corr(p["id"], cache),
                       # titoli che il portafoglio comprera' all'open della prossima seduta (event-driven
                       # che li calcolano, es. AI NEWS / AI POST EARNING)
                       "pending": _pending(p["id"]),
                       # candidati di oggi nell'ordine del motore (pagina STOCKS ?pf=<id>, CURRENT RANKING)
                       "candidates": _candidates(p["id"]),
                       # contributo per settore del conto (utile di ogni giro / capitale)
                       "sector": sector_contrib(A, (perf_live or {}).get("real")),
                       # conto proprio (ETORO): capitale iniziale anche prima del primo giorno
                       **({"capital": _st.get("capital0")} if p.get("own_account") else {})})

    # BLEND come conti veri (claude_blend_portfolio, 25/12: CLAUDE e BEST 4): i portafogli che contengono, per la
    # correlazione fra i componenti sulla loro pagina
    try:
        from src.portfolio.claude_blend_portfolio import BLENDS as CBL
        for r in result:
            if r["id"] in CBL:
                r["components"] = list(CBL[r["id"]])
    except Exception as e:
        print(f"  [WARN] componenti dei blend non esportati: {e}")

    # VALUTAZIONI di Claude (24/12): per ogni portafoglio CLAUDE, ogni valutazione col risultato del giro del motore
    # controllato sullo stesso titolo (anche gli scartati) e i candidati ancora da valutare. Se il motore aveva il titolo
    # da prima, rendimento dall'ingresso del giro valutato (ret_fn, 25/12)
    try:
        from src.research import evaluations as EV
        for src, (cid, _) in EV.ENGINES.items():
            cl = next((r for r in result if r["id"] == cid), None)
            if cl is not None:
                base = next((r for r in result if r["id"] == src), None)
                cl["evaluations"] = EV.site_rows(EV.load(), base, src,
                                                 ret_fn=lambda tk, a, b: _bench_ret(tk, a, b, cache, opens), own=cl)
                cl["to_evaluate"] = EV.todo(src)
    except Exception as e:
        print(f"  [WARN] valutazioni di Claude non esportate: {e}")

    os.makedirs(WEB_DIR, exist_ok=True)
    with open(OUT, "w") as f:
        json.dump({"updated": pd.Timestamp.today().strftime("%Y-%m-%d"),
                   "portfolios": result}, f, separators=(",", ":"))
    print(f"Salvato {OUT}: {len(result)} portafogli.")
    stock_index(result)
    candidates_history(result)


def stock_index(result: list):
    """INDICE PER TITOLO (07/11, pagina del titolo): in quali portafogli e' dentro (ingresso, rendimento, peso),
    dove e' candidato oggi (posizione nella lista del motore) e le uscite recenti. Un file piccolo: la pagina del
    titolo non deve scaricare portfolios.json (~800 KB) per sapere dove compare un ticker."""
    held, cand, out, pend = {}, {}, {}, {}
    for p in result:
        nm = p["name"].split("—")[0].strip()
        tot = sum(h.get("value") or 0 for h in p["holdings"]) or None
        for h in p["holdings"]:
            held.setdefault(h["ticker"], []).append({
                "id": p["id"], "name": nm, "buy_date": h.get("buy_date"), "buy_price": h.get("buy_price"),
                "ret": h.get("ret_live"), "weight": round(100 * (h.get("value") or 0) / tot, 1) if tot else None,
                "buys": len(h.get("buys") or [])})
        c = p.get("candidates") or {}
        for i, x in enumerate(c.get("items") or []):
            cand.setdefault(x["t"], []).append({"id": p["id"], "name": nm, "pos": i + 1, "zone": x.get("zone"),
                                                "date": c.get("date"), "entry": c.get("entry"), "keep": c.get("keep")})
        for e in p.get("exited") or []:
            out.setdefault(e["ticker"], []).append({"id": p["id"], "name": nm, "buy_date": e.get("buy_date"),
                                                    "exit_date": e.get("exit_date"), "ret": e.get("ret")})
        pn = p.get("pending") or {}                   # prossima apertura: {date, buy: [{ticker, why}], sell: [...]}
        for side in ("buy", "sell"):
            for t in pn.get(side) or []:
                pend.setdefault(t["ticker"], []).append({"id": p["id"], "name": nm, "side": side,
                                                         "date": pn.get("date"), "why": t.get("why")})
    out = {t: sorted(v, key=lambda e: e.get("exit_date") or "", reverse=True)[:6] for t, v in out.items()}
    path = web("stock_portfolios.json")
    with open(path, "w") as f:
        json.dump({"updated": pd.Timestamp.today().strftime("%Y-%m-%d"), "held": held, "candidate": cand,
                   "exited": out, "pending": pend}, f, separators=(",", ":"))
    print(f"Salvato {path}: {len(held)} titoli detenuti, {len(cand)} candidati.")


if __name__ == "__main__":
    main()
