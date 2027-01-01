"""
release_score.py — ASPETTI dai COMUNICATI UFFICIALI (8-K su EDGAR), al posto delle notizie.

Deciso con l'utente il 30/10/2026: le notizie hanno troppo rumore (titoli su altre societa', anteprime,
articoli di commento che ripescano fatti vecchi, il titolo "FY27 Outlook" senza la direzione). L'8-K e' la
fonte primaria: lo deposita la societa', ha data e ora certe, dice i fatti per esteso.

Per ogni 8-K RILEVANTE (cc.FILING_ITEMS) dall'ultima giornata di borsa prima del giorno:
  - si scarica il deposito completo (.txt) e se ne prendono gli allegati EX-99 (il comunicato; nome del
    file libero, es. Visa "q42026earningsrelease.htm") o, se non ci sono, il testo dell'8-K stesso;
  - UNA chiamata al modello (gpt-oss-120b) che ESTRAE numeri e fatti, senza fare conti;
  - il CODICE fa i confronti e da' gli aspetti +1/0/-1:
      earnings          sorpresa sugli utili per azione da Yahoo (solo 8-K di risultati, item 2.02)
      guidance          SOLO se il comunicato dice che la previsione e' alzata (+1), abbassata (-1) o
                        confermata (0) rispetto alla precedente. NON si confronta la crescita prevista con
                        quella passata: Visa prevede un rallentamento (circa 11% dopo il 15%) ed e' salita
                        del 3.9%, il rallentamento era atteso. Senza le stime degli analisti non si giudica.
      margins           utili previsti che crescono MENO dei ricavi previsti (oltre 1 punto) -1, di piu' +1:
                        FFIV +3.8% contro +8.5% -> -1 (titolo -20%); Visa in linea o sopra -> 0
      capital_return, deals, legal_regulatory, management, other: dal modello, SOLO fatti NUOVI (il
                        comunicato riassume anche fatti gia' annunciati: Visa ripete l'acquisizione di
                        BioCatch del 3 agosto). Un fatto datato piu' di NEW_DAYS prima del deposito e' vecchio.
  Piu' 8-K dello stesso titolo nel giorno: aspetto = segno della media (come le notizie).
  Ingresso nei portafogli AI con la stessa regola: nessun aspetto negativo e almeno un +1 (verdict).

Costo: ~4-5k token a 8-K (misurato con LAST_USAGE, ragionamento medium), una chiamata per 8-K; per un
comunicato di risultati anche la previsione del comunicato PRECEDENTE (solo i passaggi sull'outlook, ~1.5k
token), una volta sola: i numeri estratti restano in data/release_numbers.json. Nei giorni di picco delle
trimestrali (60-75 8-K) servono 300-400k token: con il limite di 200k al giorno per chiave servono tutte
le chiavi Groq (GROQ_API_KEY, _2, _3, _4), alternate. I titoli non valutati si rifanno al run seguente.

Salva data/release_scores.csv (una riga per giorno e titolo; il rerun dello stesso giorno tiene le righe
gia' fatte sugli stessi 8-K) e la mette nel file della pagina NEWS (news_scores, stessa forma di prima).

Uso:  python -m src.brief.release_score                       # ultimo giorno di web/daily (il cron)
      python -m src.brief.release_score --day 2026-10-28
      python -m src.brief.release_score --day 2026-10-28 --tickers FFIV,V   # prova: stampa e non salva
"""
import argparse
import datetime as dt
import glob
import html
import json
import os
import queue
import re
import threading
import time

import pandas as pd

from src import llm
from src.brief.daily_brief import DAILY_DIR, _latest_day
from src.brief.news_score import _rotation, verdict
from src.collect import context_collector as cc
from src.collect import filings as fl
from src.paths import data

METHOD = "release-v1"
MAX_CHARS = 12000             # testo al modello (~3k token): il comunicato vero e proprio, senza tabelle
NEW_DAYS = 3                  # un fatto datato prima di (deposito - NEW_DAYS) e' gia' noto: non conta (aveva
                              # il suo 8-K: Hilton ripete il passaggio al Nasdaq annunciato il 20/10)
MARGIN_PTS = 1.0              # soglia (punti %) tra crescita prevista degli utili e dei ricavi
# previsione dello stesso anno: conta il SEGNO della variazione, senza soglia (deciso con l'utente il 30/10).
# Con una soglia a occhio dello 0.5% gli aumenti piccoli dichiarati "raised" (ESS +0.1%, IQV e ITW +0.4%,
# HUBB +0.5%) finivano a 0; senza soglia decidono solo i numeri: su, giu', identica (EXR 8.325 -> 8.325 = 0)
SINGLE_KEY_THREADS = 6                 # thread in parallelo quando c'e' una sola chiave (quella a pagamento)
HISTORY = data("release_scores.csv")    # una riga per giorno e titolo, come data/news_scores.csv
CACHE = data("release_numbers.json")    # numeri estratti per comunicato (accession): il precedente non si rifa'
RAW = data("release_raw.json")          # risposta completa del modello per 8-K: le regole si ricalcolano senza LLM
ASPECTS = ["earnings", "guidance", "margins", "capital_return", "deals", "legal_regulatory", "management", "other"]
FACTS = ["capital_return", "deals", "legal_regulatory", "management", "other"]
# fatti di ROUTINE che il modello scambiava per accordi o fatti positivi: finanziamenti e consiglio di amministrazione
ROUTINE = re.compile(r"(?i)credit agreement|credit facilit|revolving|term loan|\bnotes?\b|debentures?|indenture|"
                     r"underwrit|depositary shares|preferred (stock|shares)|offering|commercial paper|"
                     r"board of directors|to (its|the) board|\bdirector\b|financing|\bdebt\b|"
                     r"exchange listing|listing (of|on) (the|its)|\blisting to\b|gain on (the )?sale|"
                     # rimandi ad altre parti del documento, non fatti (ARE: "Refer to Dispositions ...")
                     r"^\s*\(?\d?\)?\s*(refer to|see)\b")
# "other" NEGATIVO solo per un evento negativo vero, non per un dettaglio dei risultati (CHRW 29/10: "SG&A
# expenses increased 29.7%" era "other -1"; i risultati stanno gia' in earnings / guidance / margins)
NEGATIVE_EVENT = re.compile(r"(?i)impair|restructur|layoff|lay off|workforce reduction|job cuts|severance|"
                            r"clos(e|es|ed|ing|ure)\b.{0,40}(plant|facilit|site|store|operation)|write[- ]?(down|off)|"
                            r"special charge|one-time charge|\bcharge of|(million|billion) (non-cash )?charge|"
                            r"wind[- ]?down|recall|delist|bankrupt|"
                            r"material weakness|restat|going concern|suspend|discontinu|exit(ing)? (the|its)")
ASSUMPTION = re.compile(r"(?i)\btax rate\b|\bassum(e|es|ed|ing|ption|ptions)\b|\bbased on\b")
COMPLETED = re.compile(r"(?i)\bcomplet(e|es|ed|ion)\b|\bclos(e|es|ed|ing)\b (of )?(the|its|their)\b")
# buyback / dividendo: +1 solo se NUOVO (autorizzato, aumentato), non i riacquisti sul programma esistente
CAPITAL_NEW = re.compile(r"(?i)authori[sz]|increas|rais|new .{0,40}(program|repurchase)|special (cash )?dividend|"
                         r"initiat")

PROMPT = """Below is an official SEC 8-K filing of {name} ({tk}), filed {date} (items {items}), with its press release.
Use ONLY this text. Do not compute anything: copy numbers as written (plain numbers, no % or $; null if not stated).

"numbers" (only for an earnings release, else all null). Guidance tables often have several columns (the outlook
given in earlier quarters): the NEW outlook is the CURRENT / most recent column; an earlier column is the prior one.
  eps_quarter_reported          adjusted / non-GAAP diluted EPS of the quarter just reported (GAAP if no adjusted)
  rev_growth_year_pct           revenue growth of the fiscal year just closed (null if the year is not closed)
  rev_growth_quarter_pct        revenue growth of the quarter just reported
  guided_fiscal_year            the FULL fiscal year the outlook refers to (e.g. 2026; the current year or the
                                next one), null if there is no full-year outlook (a quarter-only outlook is null)
  guided_rev_growth_low_pct, guided_rev_growth_high_pct   guided revenue growth for that fiscal year
  eps_year_reported             adjusted / non-GAAP diluted EPS of the fiscal year just CLOSED (null if not closed)
  guided_eps_low, guided_eps_high   guided ADJUSTED / non-GAAP diluted EPS in DOLLARS for that full fiscal year, as
                                reported (including every charge the company includes, e.g. acquired IPR&D),
                                e.g. "Diluted EPS, adjusted for special items, is projected to be between $X and $Y"
  guided_eps_underlying_low, guided_eps_underlying_high   ONLY if the company ALSO gives an "underlying" range that
                                EXCLUDES acquired IPR&D / milestone charges / acquisition dilution; else null
  prior_guided_eps_low, prior_guided_eps_high   the PREVIOUS range of guided_eps AS STATED IN THIS TEXT ("from $X
                                to $Y", "previously $X to $Y", the earlier column of the guidance table); else null
  prior_guided_eps_underlying_low, prior_guided_eps_underlying_high   the same for the underlying range
  iprd_charge_in_guidance_eps   per-share acquired IPR&D / milestone charges that the text says LOWERED the EPS
                                outlook since the previous one (e.g. "raised underlying EPS guidance by $4.07, more
                                than offset by $4.57 of acquired IPR&D charges" -> 4.57); else null
  guided_eps_growth_low_pct, guided_eps_growth_high_pct   if the EPS outlook is given as a GROWTH RATE (%) instead
                                of dollars (then guided_eps_low/high are null)
  guided_gaap_eps_low, guided_gaap_eps_high   guided GAAP diluted EPS range for that full fiscal year
                                (e.g. "Diluted EPS is projected to be between $X and $Y")
  guided_ffo_low, guided_ffo_high   REITs only: guided Core / Normalized / adjusted FFO (or AFFO) PER SHARE range
                                for that full fiscal year (null for non-REITs)
  prior_guided_ffo_low, prior_guided_ffo_high   REITs only: the PREVIOUS FFO per share range as stated in this text
  guidance_vs_prior             "raised" / "lowered" / "reaffirmed" ONLY if the text says the outlook changed
                                (or not) vs a PREVIOUS outlook; null if it is a first outlook or not stated

"facts": for each aspect +1 positive, -1 negative, null if the text says nothing; quote the sentence.
The COMPLETION or closing of an acquisition, merger or sale announced before is NOT new ("new": false): the
market priced it when it was announced.
"date": when the event was FIRST announced, as YYYY-MM-DD or YYYY-MM if only the month is stated ("In
September" -> the September before the filing date); null if not stated. "new": false if the text recaps an
event already announced before (e.g. "previously announced", "in September ... announced", an acquisition
included in the guidance), true only if it is announced in THIS filing.
  capital_return    NEW buyback authorization or dividend INCREASE +1; dividend cut or suspended -1; a regular
                    unchanged dividend, or shares repurchased under an existing program, is null. Also give
                    "dividend_per_share" (declared in THIS filing), "previous_dividend_per_share" (the previous
                    QUARTER's, only if stated) and "new_buyback_usd" (a NEW authorization made now, in dollars)
  deals             acquisition, divestiture, major commercial contract or partnership: favorable +1,
                    failed/terminated -1. FINANCING IS NOT A DEAL: credit agreements, revolving facilities, term
                    loans, notes / bonds / preferred or depositary shares offerings, underwriting agreements,
                    indentures, debt exchanges are null. Also give "type": one of acquisition, merger,
                    divestiture, contract, partnership, product, marketing, other; "counterparty" (the other
                    company, if named); "value_usd" (if stated)
  legal_regulatory  approval +1; probe, fine, lawsuit, settlement cost -1 (listing of notes or securities is null)
  management        CEO/CFO exit without successor -1; orderly change or appointment null; new board
                    directors are null
  other             any other material NON-results fact: positive +1, negative -1 (restructuring with layoffs,
                    impairment, plant closure, delisting...). The quarter's results, growth rates, "record"
                    revenue or profit and management's comments on them are NOT "other": null; financing (see
                    deals), board appointments, sustainability reports, awards are null

Reply ONLY with JSON: {{"numbers": {{"eps_quarter_reported": null, ...}},
"facts": {{"capital_return": {{"score": null, "quote": null, "date": null, "new": true, "dividend_per_share": null,
"previous_dividend_per_share": null, "new_buyback_usd": null}}, "deals": {{"score": null, "quote": null,
"date": null, "new": true, "type": null, "counterparty": null, "value_usd": null}},
"legal_regulatory": {{...}}, "management": {{...}}, "other": {{...}}}}}}

FILING:
{text}
"""


def _plain(raw: str) -> str:
    raw = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", raw)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", raw))).strip()


def filing_text(cik: int, accession: str) -> str:
    """Testo del deposito per il modello: gli allegati EX-99 (comunicato, presentazione) o, senza
    allegati, l'8-K stesso. Del comunicato si tiene la parte prima delle note legali e dei prospetti
    contabili (i numeri che servono sono nel testo, le tabelle costano token)."""
    acc = accession.replace("-", "")
    full = cc._get(f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{acc}/{accession}.txt",
                   ua=cc.UA_EDGAR).decode("utf-8", "ignore")
    docs = re.findall(r"(?s)<DOCUMENT>\s*<TYPE>([^\s<]+)(.*?)</DOCUMENT>", full)
    ex = [_plain(d) for t, d in docs if t.upper().startswith("EX-99")]
    main = [_plain(d) for t, d in docs if t.upper().startswith("8-K")]
    parts = []
    for t in (ex or main):
        cut = re.search(r"(?i)forward-looking statements|condensed consolidated (statements|balance)|"
                        r"consolidated statements of|safe harbor", t)
        parts.append(t[:cut.start()] if cut and cut.start() > 2500 else t)
    text = " || ".join(parts)
    if len(text) <= MAX_CHARS:
        return text
    # comunicato LUNGO (ARE: un fascicolo di decine di pagine, i primi 12k caratteri erano indice e copertina
    # e la sezione Guidance restava fuori): l'inizio (i fatti principali) piu' i passaggi sulle previsioni
    head = text[:MAX_CHARS - 6000]
    return head + " ... " + _outlook(text[len(head):], 6000)


def _num(v):
    if v is None or isinstance(v, bool):
        return None
    try:
        return float(re.sub(r"[^0-9.\-]", "", str(v)))
    except ValueError:
        return None


def _mid(lo, hi):
    lo, hi = _num(lo), _num(hi)
    return None if lo is None and hi is None else ((lo + hi) / 2 if lo is not None and hi is not None else (lo or hi))


def _fy(n: dict):
    v = _num((n or {}).get("guided_fiscal_year"))
    return int(v) if v and 2000 < v < 2100 else None


def _rng(d: dict, base: str):
    return _mid((d or {}).get(base + "_low"), (d or {}).get(base + "_high"))


def _guidance(n: dict, prev: dict, reit: bool, same_year: bool, info: dict):
    """Voto della guidance dai NUMERI, o None se non ci sono numeri confrontabili. Ordine dei confronti:
    1) la previsione precedente DICHIARATA nello stesso comunicato ("from $12.00 to $13.00": BIIB 29/10; nel
       comunicato di luglio il modello aveva preso la colonna di febbraio, 15.75, e la riga 'underlying');
    2) quella del comunicato di risultati precedente, stesso anno.
    In entrambi prima la previsione 'underlying' (senza oneri IPR&D e acquisizioni: LLY 30/10 alza l'underlying
    di $4.07 ma gli oneri IPR&D la portano sotto la precedente), poi quella riportata, poi la GAAP.
    Controllo di plausibilita': un rapporto fuori da 2/3-1.5 non e' una previsione confrontabile (HSY: crescita
    % letta come dollari, 8.44 -> 37.25; LHX 5.85 -> 12.30), si scarta."""
    pairs = []
    if reit:
        pairs.append(("FFO/share", _rng(n, "guided_ffo"), _rng(n, "prior_guided_ffo"), "stated in the release"))
        if same_year:
            pairs.append(("FFO/share", _rng(n, "guided_ffo"), _rng(prev, "guided_ffo"), "previous release"))
    else:
        pairs += [("underlying EPS", _rng(n, "guided_eps_underlying"), _rng(n, "prior_guided_eps_underlying"),
                   "stated in the release"),
                  ("EPS", _rng(n, "guided_eps"), _rng(n, "prior_guided_eps"), "stated in the release")]
        if same_year:
            pairs += [("underlying EPS", _rng(n, "guided_eps_underlying"), _rng(prev, "guided_eps_underlying"),
                       "previous release"),
                      ("EPS", _rng(n, "guided_eps"), _rng(prev, "guided_eps"), "previous release"),
                      ("GAAP EPS", _rng(n, "guided_gaap_eps"), _rng(prev, "guided_gaap_eps"), "previous release")]
    # oneri IPR&D dichiarati che hanno abbassato la previsione riportata: si sommano prima del confronto
    # (LLY: 35.5 + 4.57 contro 36; investimenti in farmaci acquistati, non un peggioramento del business)
    iprd = _num(n.get("iprd_charge_in_guidance_eps")) if not reit else None
    for label, cur, pri, src in pairs:
        if not (cur and pri and pri > 0):
            continue
        if iprd and iprd > 0 and label == "EPS":
            cur, label = cur + iprd, "EPS excl. acquired IPR&D"
        if not (2 / 3 <= cur / pri <= 1.5):
            info.setdefault("guidance_not_comparable", []).append(f"{label} {pri:g} -> {cur:g} ({src})")
            continue
        # punti medi arrotondati: (4.6 + 4.8) / 2 in virgola mobile e' 4.6999.., "piu' basso" di 4.70 (PNR)
        c4, p4 = round(cur, 4), round(pri, 4)
        info["guidance_change"] = f"FY {label} guide {pri:g} -> {cur:g} ({(cur / pri - 1) * 100:+.1f}%, {src})"
        return 1 if c4 > p4 else (-1 if c4 < p4 else 0)
    if same_year:
        cur_r, prev_r = _rng(n, "guided_rev_growth"), _rng(prev, "guided_rev_growth")
        if cur_r is not None and prev_r is not None:
            cur_r, prev_r = round(cur_r, 4), round(prev_r, 4)
            info["guidance_change"] = f"FY revenue growth guide {prev_r:g}% -> {cur_r:g}% (previous release)"
            return 1 if cur_r > prev_r else (-1 if cur_r < prev_r else 0)
    return None


def _capital(v: dict, q: str):
    """capital_return dai NUMERI quando ci sono: dividendo dichiarato contro quello del trimestre PRIMA
    (VICI "+2.2% year-over-year" e' un aumento vecchio: 0.46 come il trimestre prima), nuova autorizzazione
    al buyback in dollari. None = numeri assenti: decide la regola sulla frase (CAPITAL_NEW)."""
    # nome del campo tollerante: VICI 29/10 aveva il buyback nuovo da $2 miliardi in "new_buyout_usd"
    buy = next((_num(x) for kk, x in v.items() if str(kk).lower().startswith("new_buy") and _num(x)), None)
    now, before = _num(v.get("dividend_per_share")), _num(v.get("previous_dividend_per_share"))
    if now is not None and before is not None and now < before:
        return -1                                           # dividendo tagliato
    if (now is not None and before is not None and now > before) or (buy and buy > 0):
        return 1
    if now is not None and before is not None:
        return 0                                            # dividendo invariato, nessun buyback nuovo
    if now is not None and re.search(r"(?i)year[- ]over[- ]year|prior year|corresponding period|same period", q):
        return 0        # "+7.7% sul trimestre dell'anno prima" (KIM): aumento gia' fatto in un trimestre precedente
    return None


def _deal_counts(v: dict, q: str):
    """deals dal TIPO dato dal modello: acquisizioni, fusioni e cessioni contano; un contratto solo con un valore
    dichiarato; una partnership solo con una controparte con nome ed 'exclusive'/'strategic'. Prodotti e
    marketing mai (KO 28/10: "Coca-Cola e Sprite a 60 festival"; RDDT: un prodotto). None = tipo assente
    (risposte salvate prima del 30/10): vale la regola di prima."""
    t = str(v.get("type") or "").lower()
    if not t:
        return None
    if t in ("acquisition", "merger", "divestiture"):
        return True
    if t == "contract":
        return bool(_num(v.get("value_usd"))) or bool(re.search(r"(?i)\$\s?[\d.,]+\+?\s*(million|billion)|multi-?billion", q))
    if t == "partnership":
        return bool(v.get("counterparty")) and bool(re.search(r"(?i)exclusive|strategic", q))
    return False


# un fatto SENZA data conta come nuovo solo se la frase lo annuncia adesso (PNR 28/10: "the guidance includes the
# acquisition of Taco", un'acquisizione gia' fatta, passava per nuova)
ANNOUNCED_NOW = re.compile(r"(?i)\btoday\b|\bannounc\w*|\bsigned\b|\bentered into\b|\bagreed\b|\bwill acquire\b|"
                           r"\bto acquire\b|\bauthori[sz]ed\b|\bdeclared\b|\bapproved\b|\breceived\b|\bawarded\b|"
                           # LHX 30/10: "Captured a $6.3 billion ... contract" cadeva come fatto senza data
                           r"\bcaptur\w*|\bwon\b|\bsecured\b|\bselected\b")
QUARTER_N = {"first": 1, "second": 2, "third": 3, "fourth": 4, "1q": 1, "2q": 2, "3q": 3, "4q": 4}


def _earlier_quarter(q: str, filed: str) -> bool:
    """La frase parla di un trimestre PRECEDENTE a quello appena riportato? (MA 30/10: "a restructuring charge in
    the first quarter of 2026" era "other -1" su un fatto di sette mesi prima). Trimestre riportato = quello
    chiuso prima del mese del deposito (ottobre -> terzo)."""
    y, m = int(filed[:4]), int(filed[5:7])
    rep_q, rep_y = ((m - 1) // 3, y) if m > 3 else (4, y - 1)
    for w, yr in re.findall(r"(?i)\b(first|second|third|fourth)[- ]quarter(?: of (20\d\d))?", q):
        qy = int(yr) if yr else rep_y
        if (qy, QUARTER_N[w.lower()]) < (rep_y, rep_q):
            return True
    return False


def aspects_from(res: dict, filed: str, surprise: float = None, prev: dict = None, reit: bool = False,
                 yahoo: dict = None) -> tuple:
    """Risposta del modello (+ sorpresa Yahoo, + numeri del comunicato di risultati PRECEDENTE) ->
    (aspetti, dettagli). I confronti li fa il codice.
    guidance: quello che dice il comunicato ("raised"/"lowered"/"reaffirmed") oppure, se tace, il
    confronto con la previsione sugli utili dello STESSO anno nel comunicato precedente (Hilton, come
    molte, da' solo il nuovo intervallo): piu' alta +1, piu' bassa -1, identica 0.
    margins: solo per la PRIMA previsione di un anno nuovo (non c'e' una precedente con cui confrontarla).
    REIT (settore Real Estate): il mercato guarda l'FFO per azione, non l'utile. La sorpresa di Yahoo e'
    sull'utile contabile (PSA -8%, WELL -6% il 26/10; ARE senza stima): per i REIT 'earnings' non si usa e
    la guidance si confronta sull'FFO per azione previsto."""
    n, fa, asp, info = res.get("numbers") or {}, res.get("facts") or {}, {}, {}
    yahoo = yahoo or {}
    if surprise is None:
        surprise = yahoo.get("surprise")
    # SORPRESA: stima di Yahoo, ma il risultato del COMUNICATO quando Yahoo riporta un utile diverso (oltre il 5%)
    # da quello rettificato del comunicato: Yahoo a volte confronta l'utile contabile (con oneri straordinari)
    # con una stima sul rettificato (GOOGL 29/10 -29.5%)
    rel, est, rep = _num(n.get("eps_quarter_reported")), _num(yahoo.get("estimate")), _num(yahoo.get("reported"))
    if rel is not None and est and rep is not None and abs(rel - rep) > 0.05 * max(abs(rep), 0.01):
        surprise = (rel - est) / abs(est) * 100
        info["eps_surprise_source"] = f"release EPS {rel:g} vs estimate {est:g} (Yahoo reported {rep:g})"
    if surprise is not None and not pd.isna(surprise) and not reit:
        asp["earnings"] = 1 if surprise > 0 else (-1 if surprise < 0 else 0)
        info["eps_surprise_pct"] = round(float(surprise), 2)
    gv = str(n.get("guidance_vs_prior") or "").lower()
    ge = _rng(n, "guided_eps")
    same_year = _fy(n) is not None and _fy(n) == _fy(prev)
    # PRIMA il confronto sui NUMERI (lo fa il codice), POI quello che dice il modello: Hilton alza gli utili
    # previsti (8.95 -> 9.10) ma scrive "lower expectations" sull'EBITDA, e il modello rispondeva "lowered"
    g = _guidance(n, prev, reit, same_year, info)
    if g is not None:
        asp["guidance"] = g
    elif gv in ("raised", "lowered", "reaffirmed"):
        asp["guidance"] = {"raised": 1, "lowered": -1, "reaffirmed": 0}[gv]   # senza numeri confrontabili
    gr = _mid(n.get("guided_rev_growth_low_pct"), n.get("guided_rev_growth_high_pct"))
    er = _num(n.get("eps_year_reported"))
    if not same_year and not reit and gr is not None and ge and er and er > 0:
        eg = (ge / er - 1) * 100
        asp["margins"] = -1 if eg < gr - MARGIN_PTS else (1 if eg > gr + MARGIN_PTS else 0)
        info.update(guided_rev_growth=round(gr, 1), guided_eps_growth=round(eg, 1))
    old = (pd.Timestamp(filed) - pd.Timedelta(days=NEW_DAYS)).strftime("%Y-%m-%d")
    for k in FACTS:
        v = fa.get(k) if isinstance(fa.get(k), dict) else {}
        if v.get("score") not in (1, -1):
            continue
        d = str(v.get("date") or "")
        stale = (re.match(r"\d{4}-\d{2}-\d{2}$", d) and d < old) or (re.match(r"\d{4}-\d{2}$", d) and d < filed[:7])
        # il COMPLETAMENTO di un'acquisizione gia' annunciata e' un fatto vecchio (deciso con l'utente il 30/10:
        # il mercato la prezza all'annuncio): CRH-Arcosa e VRT il 26-27/10 erano trattati in modo diverso
        done = k == "deals" and COMPLETED.search(v.get("quote") or "")
        undated = k == "deals" and not re.match(r"\d{4}-\d{2}", d) and not ANNOUNCED_NOW.search(v.get("quote") or "")
        before = _earlier_quarter(v.get("quote") or "", filed)
        if v.get("new") is False or stale or done or undated or before:
            info.setdefault("old_facts", []).append(f"{k}: {(v.get('quote') or '')[:120]}")
            continue
        q = v.get("quote") or ""
        if k == "capital_return":                        # dai numeri, se il modello li ha dati
            cap = _capital(v, q)
            if cap is not None:
                if cap:
                    asp[k] = cap
                    info.setdefault("quotes", {})[k] = q[:200]
                else:
                    info.setdefault("routine", []).append(f"{k}: {q[:120]}")
                continue
        if k == "deals" and v["score"] == 1 and _deal_counts(v, q) is False:
            info.setdefault("routine", []).append(f"deals ({v.get('type')}): {q[:110]}")
            continue
        # ROUTINE nel codice, non solo nel prompt: finanziamenti e nomine nel CdA passavano come "deals +1"
        # (26-27/10: linee di credito MRVL/DRI/WST, obbligazioni WDAY/BAC/PNC/LVS, consiglieri NDAQ/KKR);
        # un buyback +1 solo se autorizzato o aumentato (CDNS: riacquisti sul programma che c'era gia')
        amounts = [float(x) for x in re.findall(r"\$\s?(\d+(?:\.\d+)?)", q)]
        raised = len(amounts) >= 2 and amounts[0] > amounts[1]      # "$0.94 ... $0.87" (CINF): aumento
        # "other" conta solo in NEGATIVO (ristrutturazioni, svalutazioni, chiusure): i positivi del 26-27/10
        # erano tutti comunicazione (anniversari KO, report di sostenibilita' PSA, una lounge AXP, il listino
        # GM, un prodotto CDNS, il debito ridotto IVZ); i fatti positivi veri stanno in deals / capital_return
        if (k != "capital_return" and ROUTINE.search(q)) or \
                (k == "capital_return" and v["score"] == 1 and not (CAPITAL_NEW.search(q) or raised)) or \
                (k == "other" and v["score"] == 1) or \
                (k == "other" and ASSUMPTION.search(q)) or \
                (k == "other" and v["score"] == -1 and not NEGATIVE_EVENT.search(q)) or \
                (k == "deals" and reit):
            # ipotesi della previsione (HUBB: "ranges are based on an adjusted tax rate of 22%") non sono fatti;
            # per un REIT affittare e comprare/vendere immobili e' l'attivita' ordinaria (BXP "executed 74
            # leases", ESS "disposed of three apartment communities", ARE una vendita): 'deals' non conta
            info.setdefault("routine", []).append(f"{k}: {q[:120]}")
            continue
        asp[k] = int(v["score"])
        info.setdefault("quotes", {})[k] = (v.get("quote") or "")[:200]
    return asp, info


_yahoo_lock = threading.Lock()


def _surprise(tk: str, date: str):
    """Sorpresa sugli utili per azione (%) da Yahoo (vedi _yahoo_eps)."""
    return (_yahoo_eps(tk, date) or {}).get("surprise")


def _yahoo_eps(tk: str, date: str) -> dict | None:
    """{estimate, reported, surprise} da Yahoo per il report del giorno del deposito (o il seguente: un
    comunicato serale e' a volte datato il giorno dopo). Una richiesta alla volta anche con i thread del
    modello in parallelo, e un secondo tentativo: il 28/10 SHW era rimasto senza sorpresa (Yahoo la dava,
    la richiesta concorrente era fallita in silenzio)."""
    import yfinance as yf
    nxt = (pd.Timestamp(date) + pd.Timedelta(days=1)).strftime("%Y-%m-%d")
    for k in range(2):
        try:
            with _yahoo_lock:
                ed = yf.Ticker(tk).earnings_dates
            days = ed.index.strftime("%Y-%m-%d")
            x = ed[(days >= date) & (days <= nxt)].dropna(subset=["Surprise(%)"])
            if not len(x):
                return None
            row = x.iloc[0]
            clean = lambda v: None if pd.isna(v) else float(v)
            return {"estimate": clean(row.get("EPS Estimate")), "reported": clean(row.get("Reported EPS")),
                    "surprise": clean(row.get("Surprise(%)"))}
        except Exception:
            time.sleep(2 * (k + 1))
    return None


def window_start(day: str, pages: list = None) -> str:
    """Primo giorno (data di New York) degli 8-K della pagina `day`: l'ultima giornata di borsa prima di `day`, ma
    non prima della pagina PRECEDENTE pubblicata. Dal 21/12 il giro del lunedi' fa una pagina sua (stessa seduta del
    venerdi', brief nuovo) e lascia com'e' quella del sabato: gli 8-K del venerdi' li ha gia' votati il sabato, il
    lunedi' prende solo quelli del weekend (senza il limite li avrebbe rivotati: segnali doppi nei portafogli AI)."""
    since = cc.prev_session_start(day).strftime("%Y-%m-%d")
    if pages is None:
        pages = [os.path.basename(p)[:10] for p in glob.glob(os.path.join(DAILY_DIR, "2*.json"))]
    prima = [p for p in pages if p < day]
    return max(since, max(prima)) if prima else since


def window(day: str, pages: list = None) -> pd.DataFrame:
    """8-K rilevanti del giorno: depositati dall'ultima giornata di borsa prima di `day` (data di New York)
    fino al giorno prima, come le notizie della pagina NEWS (window_start: non quelli della pagina precedente)."""
    f = fl.load()
    since = window_start(day, pages)
    f = f[(f["form"] == "8-K") & (f["date"] >= since) & (f["date"] < day)]
    rel = f["items"].astype(str).map(lambda s: bool(set(s.split(",")) & cc.FILING_ITEMS)).astype(bool)
    return f[rel].sort_values("accepted") if len(f) else f


def _cache(path: str = CACHE) -> dict:
    try:
        return json.load(open(path, encoding="utf-8"))
    except (OSError, ValueError):
        return {}


_raw_lock = threading.Lock()


def _save_raw(accession: str, day: str, res: dict):
    """Risposta COMPLETA del modello per un 8-K (numeri e fatti, anche quelli che il codice poi scarta, col
    loro voto): se si cambia una regola del codice (filtri, confronti) lo storico si ricalcola SENZA modello
    da qui (rescore_offline). Prima del 30/10 le frasi scartate non avevano il voto: AXP non si ricalcolava."""
    with _raw_lock:
        raw = _cache(RAW)
        raw[accession] = {"day": day, "res": res}
        with open(RAW, "w", encoding="utf-8") as f:
            json.dump(raw, f, ensure_ascii=False, separators=(",", ":"))


PRIOR_PROMPT = """Below are the OUTLOOK sections of an earlier earnings release of {name} ({tk}), filed {date}.
Copy the numbers as written (plain numbers, no % or $; null if not stated). Do not compute anything.
Guidance tables often have several columns (outlooks given in earlier quarters): take ONLY the most recent one.

  guided_fiscal_year            the FULL fiscal year the outlook refers to (e.g. 2026), null if none
  guided_rev_growth_low_pct, guided_rev_growth_high_pct   guided revenue growth for that fiscal year
  guided_eps_low, guided_eps_high   guided ADJUSTED / non-GAAP diluted EPS in DOLLARS for that fiscal year, as
                                reported (including every charge the company includes, e.g. acquired IPR&D)
  guided_eps_underlying_low, guided_eps_underlying_high   ONLY if the company ALSO gives an "underlying" range that
                                EXCLUDES acquired IPR&D / milestone charges / acquisition dilution; else null
  guided_gaap_eps_low, guided_gaap_eps_high   guided GAAP diluted EPS range for that fiscal year
  guided_ffo_low, guided_ffo_high   REITs only: guided Core / Normalized / adjusted FFO (or AFFO) per share
                                range for that fiscal year (null for non-REITs)

Reply ONLY with JSON: {{"numbers": {{"guided_fiscal_year": null, ...}}}}

TEXT:
{text}
"""


def _outlook(text: str, size: int = 5000) -> str:
    """Solo i passaggi sulla previsione (outlook / guidance / projected) del comunicato: per il comunicato
    PRECEDENTE serve solo la previsione da confrontare, il resto costerebbe token per niente."""
    spans = []
    for m in re.finditer(r"(?i)\b(outlook|guidance|projected|full[- ]year 20\d\d|fiscal (year )?20\d\d)\b", text):
        a, b = max(0, m.start() - 200), m.start() + 2500
        if spans and a <= spans[-1][1]:
            spans[-1][1] = max(spans[-1][1], b)
        else:
            spans.append([a, b])
    # prima i passaggi con numeri PER AZIONE (la previsione vera: EPS, FFO): in un fascicolo lungo i primi
    # passaggi possono essere altro (ARE: la "guidance" sulle vendite di immobili riempiva lo spazio e la
    # tabella con l'FFO per azione previsto, al carattere 34.000, restava fuori); poi in ordine di documento
    per_share = re.compile(r"(?i)per (diluted )?share|\bEPS\b|\bFFO\b")
    ranked = sorted(range(len(spans)), key=lambda i: (-len(per_share.findall(text[spans[i][0]:spans[i][1]])), i))
    keep, used = [], 0
    for i in ranked:
        if used >= size:
            break
        keep.append(i)
        used += spans[i][1] - spans[i][0]
    return " ... ".join(text[spans[i][0]:spans[i][1]] for i in sorted(keep))[:size]


FAIL_REASON = {}      # thread -> motivo dell'ultimo fallimento di _call (prima i titoli saltavano senza dire perche')


def _call(prompt: str, order: list, dead: set, max_tokens: int = 5000) -> tuple:
    """(risposta, modello, token). Si usa la PRIMA chiave viva dell'ordine (in parallelo ogni thread ha la
    sua): al limite del MINUTO chat_json aspetta e si riprova la stessa (passare a un'altra ruberebbe il
    minuto al thread che la usa); una chiave senza quota del GIORNO non si riprova piu' (dead) e si passa
    alla successiva."""
    for _ in range(8):
        live = [m for m in order if m not in dead]
        if not live:
            FAIL_REASON[threading.get_ident()] = "quota del giorno finita su tutte le chiavi"
            return None, None, 0
        # chiave propria (order[0]) finche' ha quota; senza, una delle vive scelta dalla posizione del thread:
        # se ripiegassero tutti sulla prima viva (il 30/10: i thread 1-4 tutti sulla chiave 5) la
        # manderebbero al limite del minuto mentre le altre restano ferme
        k = len(order) - order.index(sorted(order)[0])          # posizione del thread nella rotazione
        m, meta = (live[0] if order[0] not in dead else live[k % len(live)]), {}
        # medium: a "low" il modello saltava l'outlook di Hilton (numeri tutti nulli) e metteva la nomina
        # del CTO tra gli accordi; medium li legge giusti (~5k token invece di ~4k)
        res = llm.chat_json([{"role": "user", "content": prompt}], tier="large", effort="medium",
                            max_tokens=max_tokens, tries=1, log=False, model=m, meta=meta, min_wait=0)
        if isinstance(res, dict):
            return res, m, (meta.get("usage") or {}).get("total_tokens") or 0
        FAIL_REASON[threading.get_ident()] = f"{m}: {str(meta.get('error'))[:160]}"
        err = str(meta.get("error"))
        # MODELLO NON PIU' DISPONIBILE (ritirato o rinominato dal fornitore): vale per tutte le chiavi, inutile
        # riprovare. Si ferma tutto e il motivo va nella mail con un messaggio chiaro: serve scegliere un altro
        # modello, e cambiarlo cambia i voti (04/11).
        if re.search(r"decommission|model_not_found|does not exist|no longer (?:available|supported)|deprecated", err, re.I):
            dead.update(order)
            _alert(f"MODELLO NON DISPONIBILE: {llm.PROVIDERS[0]['models']['large']} non risponde piu' su Groq "
                   f"({err[:120]}). Gli score 8-K sono fermi: va scelto un altro modello (cambia i voti).")
            return None, None, 0
        if re.search(r"HTTP 5\d\d|URLError|timed out|Connection", err):
            _alert(f"Groq non raggiungibile o in errore ({err[:120]}): se capita su tutte le chiavi e' un guasto "
                   "del fornitore, il giro dopo rifa' i titoli mancanti.")
        # CHIAVE BLOCCATA da Groq ("organization_restricted", HTTP 400) o non valida (401/403): inutile riprovarla.
        # Il 7/11 6 chiavi su 12 erano bloccate e i thread ci riprovavano 8 volte: 4 comunicati senza voto.
        if re.search(r"restricted|HTTP 40[13]", err):
            dead.add(m)
            continue
        if re.search(r"per day|TPD|RPD", err):
            dead.add(m)
        elif not re.search(r"HTTP (413|429)", str(meta.get("error"))):
            time.sleep(3)                                # rete / JSON non valido: breve pausa e si riprova
    return None, None, 0


def _previous(tk: str, filed: str):
    """Ultimo 8-K di risultati (2.02) del titolo depositato almeno 30 giorni prima: il trimestre prima."""
    f = fl.load()
    f = f[(f["ticker"] == tk) & (f["form"] == "8-K") & (f["date"] < (pd.Timestamp(filed) - pd.Timedelta(days=30)).strftime("%Y-%m-%d"))
          & f["items"].astype(str).str.contains(r"\b2\.02\b")]
    return next(f.sort_values("accepted", ascending=False).itertuples(), None)


def _prior_numbers(tk: str, name: str, filed: str, order: list, dead: set, cache: dict, reit: bool = False) -> tuple:
    """(numeri della previsione del comunicato di risultati precedente, token). Dalla cache se gia' letto."""
    p = _previous(tk, filed)
    if p is None:
        return None, 0
    # in cache senza i campi FFO (letto prima del 30/10) e il titolo e' un REIT: si rilegge
    if p.accession in cache and not (reit and "guided_ffo_low" not in cache[p.accession]):
        return cache[p.accession], 0
    try:
        text = _outlook(filing_text(p.cik, p.accession))
    except Exception:
        return None, 0
    if not text:
        cache[p.accession] = {}
        return {}, 0
    res, _, tok = _call(PRIOR_PROMPT.format(name=name, tk=tk, date=p.date, text=text), order, dead, 3000)
    if isinstance(res, dict):
        cache[p.accession] = res.get("numbers") or {}
    return cache.get(p.accession), tok


def score_ticker(tk: str, name: str, rows: pd.DataFrame, order: list, dead: set, cache: dict,
                 reit: bool = False) -> tuple:
    """(aspetti, dettagli, modello, token) per un titolo: una chiamata per 8-K (+ la previsione del
    comunicato di risultati precedente, se non e' gia' in cache). Piu' 8-K: segno della media per aspetto.
    (None, ...) se il modello non ha risposto su un 8-K: il titolo si rifa' al run successivo."""
    grid, details, used, tokens = [], [], None, 0
    for r in rows.itertuples():
        try:
            text = filing_text(r.cik, r.accession)
        except Exception as e:
            details.append({"accession": r.accession, "error": f"EDGAR: {str(e)[:100]}"})
            continue
        res, used_r, tok = _call(PROMPT.format(name=name, tk=tk, date=r.date, items=r.items, text=text), order, dead)
        tokens += tok
        if not isinstance(res, dict):
            return None, details, None, tokens
        used = used_r
        cache[r.accession] = res.get("numbers") or {}
        _save_raw(r.accession, r.date, res)
        yh, prev = None, None
        if "2.02" in str(r.items).split(","):
            yh = None if reit else _yahoo_eps(tk, r.date)
            if _fy(cache[r.accession]):
                prev, ptok = _prior_numbers(tk, name, r.date, order, dead, cache, reit)
                tokens += ptok
        asp, info = aspects_from(res, r.date, None, prev, reit, yahoo=yh)
        if yh:
            info["yahoo"] = yh                       # stima e risultato di Yahoo: il ricalcolo senza LLM li riusa
        if prev:
            info["prior_outlook"] = {k: v for k, v in prev.items() if k.startswith("guided") and v is not None}
        grid.append(asp)
        details.append({"accession": r.accession, "items": r.items, "aspects": asp, **info,
                        "numbers": {k: v for k, v in (res.get("numbers") or {}).items() if v is not None}})
    agg = {}
    for a in ASPECTS:
        vals = [g[a] for g in grid if a in g]
        if vals:
            m = sum(vals) / len(vals)
            agg[a] = 0 if m == 0 else (1 if m > 0 else -1)
    return agg, details, used, tokens


def _key_event(asp: dict, details: list) -> str | None:
    """Riga leggibile per la pagina: aspetti col voto e, accanto, il dato che li giustifica."""
    why = {}
    for d in details:
        if "eps_surprise_pct" in d:
            why["earnings"] = f"EPS {d['eps_surprise_pct']:+.1f}% vs estimates"
        if d.get("guidance_change"):
            why["guidance"] = d["guidance_change"]
        elif d.get("guided_eps_vs_prior"):
            why["guidance"] = f"FY EPS guide {d['guided_eps_vs_prior']}"
        elif d.get("guided_ffo_vs_prior"):
            why["guidance"] = f"FY FFO/share guide {d['guided_ffo_vs_prior']}"
        elif d.get("guided_rev_vs_prior"):
            why["guidance"] = f"FY revenue guide {d['guided_rev_vs_prior']}"
        elif (d.get("numbers") or {}).get("guidance_vs_prior") in ("raised", "lowered", "reaffirmed"):
            # il comunicato dice "alzata/abbassata/confermata" senza cifre confrontabili (18/12: prima restava vuoto)
            why["guidance"] = f"outlook {d['numbers']['guidance_vs_prior']}, as stated in the release"
        if "guided_eps_growth" in d:
            why["margins"] = f"guided EPS {d['guided_eps_growth']:+.1f}% vs revenue {d['guided_rev_growth']:+.1f}%"
        for k, q in (d.get("quotes") or {}).items():
            why.setdefault(k, q if len(q) <= 140 else q[:140].rsplit(" ", 1)[0] + "…")
    return " | ".join(f"{k.replace('_', ' ')} {v:+d}" + (f" ({why[k]})" if k in why else "")
                      for k, v in sorted(asp.items(), key=lambda kv: -kv[1])) or None


def _history() -> pd.DataFrame:
    return pd.read_csv(HISTORY) if os.path.exists(HISTORY) else pd.DataFrame()


def save(day: str, scores: dict):
    """Storico data/release_scores.csv (le righe del giorno si sostituiscono) + file della pagina NEWS
    (news_scores: stesso posto e stessa forma di prima, la pagina non cambia)."""
    rows = pd.DataFrame([{"day": day, "ticker": tk, **s} for tk, s in sorted(scores.items())])
    old = _history()
    if len(old):
        rows = pd.concat([old[old["day"] != day], rows], ignore_index=True)
    rows.sort_values(["day", "ticker"]).to_csv(HISTORY, index=False)
    path = os.path.join(DAILY_DIR, f"{day}.json")
    if os.path.exists(path):
        snap = json.load(open(path, encoding="utf-8"))
        snap["news_scores"] = {tk: _page_row(s) for tk, s in scores.items()}
        # GRANDI MOVIMENTI (18/12): il brief li calcola PRIMA di questo passo (4d prima di 4e), quindi la tabella "per
        # notizie proprie" non vedeva i voti degli 8-K appena fatti (JBL +21% il 16/12 con 'n/a'): si ricalcolano qui
        b = (snap.get("brief") or {}).get("brief")
        if isinstance(b, dict) and "big_moves" in b:
            try:
                from src.brief import brief_facts as bf
                from src.brief.daily_brief import _plain
                b["big_moves"] = json.loads(json.dumps(bf.big_moves(snap), default=_plain))
            except Exception as e:
                print(f"  grandi movimenti non ricalcolati ({type(e).__name__}: {e})")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(snap, f, ensure_ascii=False, separators=(",", ":"))


def _page_row(s: dict) -> dict:
    clean = lambda v: None if v is None or (isinstance(v, float) and pd.isna(v)) else v
    sc = clean(s.get("score"))
    return {"score": None if sc is None else int(sc), "passes": str(s.get("passes")).lower() == "true",
            "method": METHOD, "aspects": json.loads(s["aspects"]) if isinstance(s.get("aspects"), str) else None,
            "key_event": clean(s.get("key_event")), "reason": clean(s.get("reason")),
            "n_headlines": int(clean(s.get("n_filings")) or 0), "items": filing_items(s.get("details"))}


def filing_items(details) -> list:
    """Item degli 8-K letti per il titolo (senza 9.01, gli allegati): la pagina li mostra come tipo di filing."""
    try:
        det = json.loads(details) if isinstance(details, str) else (details or [])
    except ValueError:
        return []
    return sorted({i for d in det for i in str(d.get("items") or "").split(",") if i and i != "9.01"})


def build(day: str = None, tickers: list = None, scored_at: str = None, rescore: bool = False,
          dry: bool = False, redo: list = None) -> dict | None:
    """Valuta gli 8-K rilevanti del giorno. Rerun dello stesso giorno: restano le righe gia' fatte sugli
    stessi depositi (rifarle cambierebbe i voti per la sola variabilita' del modello), si valutano solo
    i titoli nuovi o con 8-K nuovi. scored_at: quando il voto e' NOTO (si compra all'open successivo);
    di default adesso, per lo storico l'orario del run originale di quel giorno.
    redo: rifa' SOLO questi titoli (es. quelli toccati da una correzione) e salva; gli altri restano, e
    l'orario del voto resta quello del run originale del giorno."""
    day = day or _latest_day()
    if not day or not llm.available():
        print("  release score: nessun giorno o nessuna chiave LLM")
        return None
    w = window(day)
    if tickers:
        w = w[w["ticker"].isin(tickers)]
    h = _history()
    old = {r["ticker"]: r for r in h[h["day"] == day].to_dict("records")} if len(h) else {}
    acc_of = w.groupby("ticker")["accession"].apply(lambda x: ",".join(sorted(x))).to_dict()
    # un voto GIA' PUBBLICATO non si rifa' se nel frattempo e' comparso un 8-K in piu' per quel giorno (depositato
    # dopo il giro): resta quello noto allora. Prima si rifaceva con l'orario di oggi e cambiava il passato dei
    # portafogli (EIX del 30/10, rifatto il 5/11 con un secondo 8-K: sparito da AI MOVERS). --rescore resta.
    sub = lambda o, tk: set(str(o.get("accessions") or "").split(",")) <= set(str(acc_of.get(tk) or "").split(","))
    kept = {} if rescore or dry else {tk: {k: v for k, v in o.items() if k not in ("day", "ticker")}
                                      for tk, o in old.items() if tk in acc_of and sub(o, tk)}
    late = sorted(tk for tk in kept if kept[tk].get("accessions") != acc_of.get(tk))
    if late:
        print(f"  release score {day}: 8-K arrivati dopo il voto, ignorati (resta il voto di allora): {late}")
    # score gia' fatti di un giorno INCOMPLETO (file di appoggio): non si rifanno, ma non sono ancora pubblicati
    staged = {} if rescore or dry else {tk: v for tk, v in _staged(day).items()
                                        if v.get("accessions") == acc_of.get(tk) and tk not in kept}
    if redo:
        kept = {tk: v for tk, v in kept.items() if tk not in redo}
        staged = {tk: v for tk, v in staged.items() if tk not in redo}
        scored_at = scored_at or min((str(o.get("scored_at")) for o in old.values()), default=None)
    cons = cc._constituents()
    names = dict(zip(cons["ticker"], cons["Security"]))
    reits = set(cons.loc[cons["GICS Sector"] == "Real Estate", "ticker"])   # FFO al posto degli utili
    rot, dead, cache, scores, failed = _rotation(), set(), _cache(), {}, []
    scored_at = scored_at or dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    todo = queue.Queue()
    groups = {tk: rows for tk, rows in w.groupby("ticker", sort=False)}
    for item in groups.items():
        if item[0] not in kept and item[0] not in staged:
            todo.put(item)
    why = {}                 # titolo -> motivo del fallimento
    n_todo, lock, total = todo.qsize(), threading.Lock(), [0]

    def worker(k: int):
        """Un thread per chiave Groq (quota al minuto separata): prende i titoli dalla coda comune. Se la
        sua chiave finisce la quota del giorno passa alle altre ancora vive (ordine da k in poi)."""
        k = k % len(rot)
        order = rot[k:] + rot[:k]
        while len(dead) < len(set(rot)):
            try:
                tk, rows = todo.get_nowait()
            except queue.Empty:
                return
            asp, det, used, tok = score_ticker(tk, names.get(tk, tk), rows, order, dead, cache, tk in reits)
            with lock:
                total[0] += tok
                if asp is None:
                    failed.append(tk)
                    why[tk] = FAIL_REASON.get(threading.get_ident(), "?")
                    continue
                sc, ok = verdict(asp)
                scores[tk] = {"score": sc, "passes": ok, "method": METHOD, "aspects": json.dumps(asp),
                              "key_event": _key_event(asp, det), "reason": None if asp else "no rated fact in the filing",
                              "model_1": used, "n_filings": len(rows), "accessions": acc_of[tk], "tokens": tok,
                              "scored_at": scored_at, "details": json.dumps(det, ensure_ascii=False)[:4000]}
                if dry:
                    print(f"\n{tk} ({names.get(tk, tk)}) | {len(rows)} 8-K | {tok} token | {used}")
                    for d in det:
                        print("  ", json.dumps(d, ensure_ascii=False)[:900])
                    print(f"   ASPETTI {asp} -> {'PASSA' if ok else 'non passa'}", flush=True)
                elif len(scores) % 10 == 0:              # salvataggio periodico: un run interrotto non perde tutto
                    print(f"  release score {day}: {len(scores)}/{n_todo} titoli, {total[0]} token", flush=True)
                    _stage(day, {**staged, **scores})     # nel file di appoggio: pubblicato solo a giorno completo
                    json.dump(cache, open(CACHE, "w", encoding="utf-8"), indent=0)

    # una chiave sola (la Groq a pagamento, 250k token al minuto): piu' thread sulla stessa, un 8-K ~5.5k token
    # Claude sul PC (01/01/2027): 4 processi claude -p in parallelo (~20 s l'uno), niente quote al minuto
    n_threads = len(rot) if len(rot) > 1 else 4 if llm.claude_on() else SINGLE_KEY_THREADS
    threads = [threading.Thread(target=worker, args=(k,)) for k in range(n_threads)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    while not todo.empty():                              # quota finita su tutte le chiavi: restano da fare
        failed.append(todo.get_nowait()[0])
    # SECONDO GIRO, UNO ALLA VOLTA (04/11): in parallelo, con alcune chiavi gia' senza quota del giorno, piu' thread
    # finivano sulla stessa chiave oltre il limite del minuto e il titolo restava senza voto (18 su 44 il 4/11);
    # da soli passavano tutti. Ora i falliti si riprovano in fila, ognuno con tutte le chiavi vive.
    if failed and len(dead) < len(rot):
        retry, failed[:] = list(dict.fromkeys(failed)), []
        print(f"  release score: riprovo uno alla volta {len(retry)} titoli", flush=True)
        for tk in retry:
            rows = groups[tk]
            asp, det, used, tok = score_ticker(tk, names.get(tk, tk), rows, rot, dead, cache, tk in reits)
            total[0] += tok
            if asp is None:
                failed.append(tk)
                why[tk] = FAIL_REASON.get(threading.get_ident(), "?")
                continue
            why.pop(tk, None)
            sc, ok = verdict(asp)
            scores[tk] = {"score": sc, "passes": ok, "method": METHOD, "aspects": json.dumps(asp),
                          "key_event": _key_event(asp, det), "reason": None if asp else "no rated fact in the filing",
                          "model_1": used, "n_filings": len(rows), "accessions": acc_of[tk], "tokens": tok,
                          "scored_at": scored_at, "details": json.dumps(det, ensure_ascii=False)[:4000]}
    if len(dead) == len(rot):
        print(f"  release score: quota del giorno finita su tutte le chiavi")
    total = total[0]
    json.dump(cache, open(CACHE, "w", encoding="utf-8"), indent=0)   # solo numeri estratti: serve ai prossimi
    if failed:
        print(f"  release score: {len(failed)} titoli non valutati: {failed[:12]}")
        for tk in failed[:12]:
            print(f"    {tk}: {why.get(tk, 'quota finita prima di arrivarci')}")
    if dry:
        print(f"\ntoken totali {total} su {n_todo} titoli")
        return scores
    # un titolo che fallisce per GIVE_UP_RUNS giri di fila non blocca piu' il giorno: si pubblica "non valutato"
    # (passes False: i portafogli AI non lo comprano) e l'avviso resta. Senza, un solo 8-K su cui il modello
    # sbaglia sempre fermava per sempre la pubblicazione di 40-60 titoli.
    counts = {tk: _pending_counts(day).get(tk, 0) + 1 for tk in failed}
    give_up = sorted(tk for tk, n in counts.items() if n >= GIVE_UP_RUNS)
    for tk in give_up:
        scores[tk] = {"score": None, "passes": False, "method": METHOD, "aspects": json.dumps({}), "key_event": None,
                      "reason": f"not scored: the model failed on this filing in {counts[tk]} runs",
                      "model_1": None, "n_filings": len(groups[tk]), "accessions": acc_of[tk], "tokens": 0,
                      "scored_at": scored_at, "details": json.dumps([{"error": why.get(tk)}], ensure_ascii=False)}
        print(f"  release score {day}: {tk} pubblicato come NON valutato dopo {counts[tk]} giri falliti ({why.get(tk)})")
    if give_up:
        _skipped(day, give_up)
    failed = [tk for tk in failed if tk not in give_up]
    _pending(day, failed, counts)
    if failed:
        # BLOCCANTE (04/11, deciso con l'utente): un giorno con comunicati senza voto NON si pubblica. Gli score
        # fatti restano nel file di appoggio (il giro dopo rifa' solo i mancanti), l'uscita e' un errore: run_daily
        # lo mette in llm_errors.json, il giro su GitHub diventa rosso e arriva la mail. Cosi' i portafogli AI non
        # vedono mai un giorno a meta' (un titolo mancante sembrerebbe "non qualificato").
        _stage(day, {**staged, **scores})
        print(f"  release score {day}: INCOMPLETO, {len(failed)} titoli senza voto -> non pubblicato "
              f"({len(staged) + len(scores)} pronti nel file di appoggio), {total} token")
        return None
    if staged:
        # giorno completato ora: tutti i voti del giorno diventano noti ADESSO (si comprano all'open dopo),
        # niente ingressi retroattivi per quelli fatti prima
        for v in list(staged.values()) + list(scores.values()):
            v["scored_at"] = scored_at
    if not scores and not kept and not staged:
        # nessun comunicato da votare (festivo, giorno senza 8-K): non e' un errore (26/12: il giro di Natale
        # diventava rosso per questo). Niente da salvare.
        print(f"  release score {day}: nessun comunicato da votare")
        return {}
    scores = {**kept, **staged, **scores}
    save(day, scores)
    _unstage(day)
    n_pass = sum(1 for s in scores.values() if str(s.get("passes")).lower() == "true")
    print(f"  release score {day}: {len(scores)} titoli ({len(scores) - len(kept)} nuovi, {len(kept)} gia' fatti), "
          f"passano {n_pass}, {total} token")
    return scores


def incomplete_days(days: list, history: pd.DataFrame = None, window_fn=None) -> list:
    """Giornate (tra `days`) con titoli che hanno 8-K rilevanti nella finestra ma nessun voto salvato.
    10/12: prima il giro rifaceva solo i giorni in release_pending.json e il giorno prima; una giornata saltata
    per intero (giri falliti del 21-24/11) o con l'elenco EDGAR incompleto al momento del giro (indici SEC
    mancanti del 7-9/12) restava con buchi per sempre: 24 titoli mai votati. run_daily rifa' queste giornate."""
    h = _history() if history is None else history
    window_fn = window_fn or window
    out = []
    for d in days:
        try:
            need = set(window_fn(d)["ticker"])
        except Exception as e:
            print(f"  release score {d}: finestra non leggibile ({e})")
            continue
        done = set(h.loc[h["day"] == d, "ticker"]) if len(h) else set()
        if need - done:
            out.append(d)
    return out


PENDING = data("release_pending.json")
STAGING =data("release_staging.json")     # {giorno: {ticker: riga}}: score di giorni non ancora completi


def _staged(day: str) -> dict:
    st = json.load(open(STAGING, encoding="utf-8")) if os.path.exists(STAGING) else {}
    return st.get(day, {})


def _stage(day: str, rows: dict):
    st = json.load(open(STAGING, encoding="utf-8")) if os.path.exists(STAGING) else {}
    st[day] = rows
    with open(STAGING, "w", encoding="utf-8") as f:
        json.dump(st, f, ensure_ascii=False, indent=0, default=str)


def _unstage(day: str):
    if not os.path.exists(STAGING):
        return
    st = json.load(open(STAGING, encoding="utf-8"))
    if st.pop(day, None) is not None:
        with open(STAGING, "w", encoding="utf-8") as f:
            json.dump(st, f, ensure_ascii=False, indent=0, default=str)


ALERT = data("release_alert.json")      # avviso da mettere nella mail (modello ritirato, fornitore giu')


def _alert(msg: str):
    """Un avviso per giro (l'ultimo vince): run_daily lo copia in llm_errors.json e cancella il file."""
    try:
        with open(ALERT, "w", encoding="utf-8") as f:
            json.dump({"error": msg, "at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}, f)
    except Exception:
        pass


GIVE_UP_RUNS = 2       # giri falliti di fila dopo cui un titolo si pubblica come "non valutato" (04/11)
SKIPPED = data("release_skipped.json")


def _pending_counts(day: str) -> dict:
    """{ticker: giri falliti} del giorno (il vecchio formato era una lista: 1 giro ciascuno)."""
    cur = json.load(open(PENDING, encoding="utf-8")) if os.path.exists(PENDING) else {}
    v = cur.get(day) or {}
    return {tk: 1 for tk in v} if isinstance(v, list) else dict(v)


def _pending(day: str, failed, counts: dict = None):
    """Titoli rimasti senza voto per giorno, con quanti giri sono falliti: il giro successivo (run_daily) rifa'
    quel giorno e prende solo loro. Prima restavano senza voto per sempre: il giro dopo valutava solo il giorno nuovo."""
    cur = json.load(open(PENDING, encoding="utf-8")) if os.path.exists(PENDING) else {}
    if failed:
        cur[day] = {tk: (counts or {}).get(tk, 1) for tk in sorted(set(failed))}
    else:
        cur.pop(day, None)
    with open(PENDING, "w", encoding="utf-8") as f:
        json.dump(cur, f, indent=1)


def _skipped(day: str, tickers: list):
    """Titoli pubblicati come NON valutati: run_daily li mette in llm_errors (giro rosso, mail) e svuota il file."""
    cur = json.load(open(SKIPPED, encoding="utf-8")) if os.path.exists(SKIPPED) else {}
    cur[day] = sorted(set(cur.get(day, [])) | set(tickers))
    with open(SKIPPED, "w", encoding="utf-8") as f:
        json.dump(cur, f, indent=1)


def rescore_offline(day: str, only: set = None, stamp: str = None) -> dict | None:
    """Ricalcola gli aspetti del giorno con le regole ATTUALI del codice (confronti, filtri) dalle risposte
    del modello salvate (RAW) e dai dati non-LLM gia' nei dettagli (sorpresa Yahoo, previsione precedente):
    nessuna chiamata al modello. I titoli senza risposta salvata (valutati prima del 30/10) restano come sono.
    only: ricalcola solo questi titoli (gli altri restano); stamp: orario del voto per i titoli il cui voto CAMBIA
    (un voto completato dopo non deve far entrare i portafogli nel passato)."""
    h = _history()
    rows = h[h["day"] == day].to_dict("records") if len(h) else []
    if not rows:
        return None
    raw = _cache(RAW)
    cons = cc._constituents()
    reits = set(cons.loc[cons["GICS Sector"] == "Real Estate", "ticker"])
    scores, redone, missing = {}, 0, []
    for o in rows:
        tk, det = o["ticker"], json.loads(o["details"]) if isinstance(o.get("details"), str) else []
        keep = {k: v for k, v in o.items() if k not in ("day", "ticker")}
        if only is not None and tk not in only:
            scores[tk] = keep
            continue
        if not det or any(d.get("accession") not in raw for d in det if "error" not in d):
            missing.append(tk)
            scores[tk] = keep
            continue
        grid, new_det = [], []
        for d in det:
            if "error" in d:
                new_det.append(d)
                continue
            res, filed = raw[d["accession"]]["res"], raw[d["accession"]]["day"]
            yh = d.get("yahoo")
            sur = None if yh else d.get("eps_surprise_pct")
            if yh is None and sur is None and "2.02" in str(d.get("items")).split(",") and tk not in reits:
                yh = _yahoo_eps(tk, filed)          # mancata nel giro col modello (SHW 28/10): dato Yahoo, no LLM
            asp, info = aspects_from(res, filed, sur, d.get("prior_outlook"), tk in reits, yahoo=yh)
            if yh:
                info["yahoo"] = yh
            if d.get("prior_outlook"):
                info["prior_outlook"] = d["prior_outlook"]
            grid.append(asp)
            new_det.append({"accession": d["accession"], "items": d.get("items"), "aspects": asp, **info,
                            "numbers": {k: v for k, v in (res.get("numbers") or {}).items() if v is not None}})
        agg = {}
        for a in ASPECTS:
            vals = [g[a] for g in grid if a in g]
            if vals:
                m = sum(vals) / len(vals)
                agg[a] = 0 if m == 0 else (1 if m > 0 else -1)
        sc, ok = verdict(agg)
        if stamp and json.dumps(agg) != json.dumps(json.loads(keep.get("aspects") or "{}")):
            keep["scored_at"] = stamp
        scores[tk] = {**keep, "score": sc, "passes": ok, "aspects": json.dumps(agg),
                      "key_event": _key_event(agg, new_det), "reason": None if agg else "no rated fact in the filing",
                      "details": json.dumps(new_det, ensure_ascii=False)[:4000]}
        redone += 1
    save(day, scores)
    print(f"  release score {day} offline: {redone} ricalcolati, {len(missing)} senza risposta salvata {missing[:10]}")
    return scores


LATE_DAYS = 5          # giorni indietro in cui si riprovano gli utili mancanti al voto


def late_eps(day: str) -> list:
    """UTILI ARRIVATI DOPO IL VOTO (18/12): un comunicato di risultati serale (LEN il 16/12 alle 21:34 UTC) si vota
    alle 05 UTC quando Yahoo non ha ancora l'EPS effettivo -> aspetto 'earnings' vuoto, spesso 'no rated fact'.
    Al giro successivo (che rifa' il giorno prima) si riprova Yahoo per quei titoli e si ricalcola SENZA modello,
    con l'orario di adesso per i voti che cambiano. -> titoli ricalcolati."""
    h = _history()
    rows = h[h["day"] == day].to_dict("records") if len(h) else []
    cons = cc._constituents()
    reits = set(cons.loc[cons["GICS Sector"] == "Real Estate", "ticker"])
    need = set()
    for o in rows:
        if o["ticker"] in reits or not isinstance(o.get("details"), str):
            continue
        for d in json.loads(o["details"]):
            if "error" not in d and "2.02" in str(d.get("items")).split(",") and not d.get("yahoo") \
                    and d.get("eps_surprise_pct") is None:
                need.add(o["ticker"])
    if not need:
        return []
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    before = {o["ticker"]: o.get("aspects") for o in rows}
    out = rescore_offline(day, only=need, stamp=stamp) or {}
    changed = sorted(tk for tk in need if tk in out and out[tk].get("aspects") != before.get(tk))
    print(f"  release score {day}: utili mancanti al voto {sorted(need)}, completati da Yahoo: {changed}")
    return changed


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--day")
    ap.add_argument("--tickers", help="solo questi titoli: prova, stampa e non salva")
    ap.add_argument("--scored-at", help="orario in cui il voto e' noto (storico: quello del run originale)")
    ap.add_argument("--rescore", action="store_true", help="rifa' anche i titoli gia' valutati nel giorno")
    ap.add_argument("--redo", help="rifa' e salva solo questi titoli del giorno (gli altri restano)")
    ap.add_argument("--offline", action="store_true",
                    help="ricalcola il giorno con le regole attuali dalle risposte salvate, SENZA modello")
    a = ap.parse_args()
    if a.offline:
        raise SystemExit(0 if rescore_offline(a.day) is not None else 1)
    tks = a.tickers.split(",") if a.tickers else None
    redo = a.redo.split(",") if a.redo else None
    res = build(a.day, tks, a.scored_at, a.rescore, dry=bool(tks), redo=redo)
    # utili arrivati su Yahoo dopo il voto: il giorno rifatto, o (giro normale) i LATE_DAYS giorni prima dell'ultimo,
    # perche' Yahoo a volte tarda piu' di un giorno
    if res is not None and not tks:
        if a.day:
            days = [a.day]
        else:
            ds = sorted(os.path.basename(p)[:10] for p in glob.glob(os.path.join(DAILY_DIR, "2*.json")))
            days = ds[-LATE_DAYS - 1:-1]
        for d in days:
            try:
                late_eps(d)
            except Exception as e:
                print(f"  release score {d}: completamento degli utili non riuscito ({e})")
    raise SystemExit(0 if res is not None else 1)


if __name__ == "__main__":
    main()
