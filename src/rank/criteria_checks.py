"""
criteria_checks.py — CONTROLLI SUI DATI DEI CRITERI DEL BUSINESS (17/12/2026, chiesto dall'utente).

Nascono da due buchi trovati a mano il 17/12, che senza controllo tornerebbero in silenzio:
  - DEBITO NON LETTO: YUM, ORCL, KO e altri 80 dichiaravano il debito con voci che non leggevamo -> debito zero,
    fair value gonfiato, criterio 9 "cassa netta". Allarme: titolo non finanziario con interessi > $50M e debito zero
    negli ULTIMI DUE esercizi (un anno solo puo' essere un debito ripagato davvero: SNDK 2026).
  - STORIA MANCANTE: BLK e XOM si erano riorganizzati sotto un nuovo codice EDGAR e l'archivio vedeva 1-4 anni ->
    senza giudizio. Allarme: nell'S&P 500 da almeno 6 anni ma meno di 5 esercizi nell'archivio.
Banche e assicurazioni non contano per il debito (il loro debito e' raccolta, non entra nei criteri).

Scrive data/criteria_checks.json (letto da src/checks.py come WARN e dal bot Telegram: messaggio a chi ha /gapsalert,
anche quando va tutto bene). Lo chiama stock_criteria.main() con le diagnosi di ogni titolo.
"""
import html
import json
import os

import pandas as pd

from src.paths import data

OUT = data("criteria_checks.json")
INT_MIN = 50e6          # interessi annui oltre i quali un debito zero non e' credibile
MEMBER_YEARS = 6        # anni nell'indice oltre i quali ci si aspettano 5 esercizi in archivio
MIN_YEARS = 5           # esercizi che servono ai criteri (come stock_criteria)


def debt_unread(diag: dict) -> list:
    """[{t, int}] titoli non finanziari con interessi > INT_MIN e debito zero negli ultimi due esercizi."""
    out = []
    for tk, x in sorted(diag.items()):
        if x.get("fin") or not (x.get("int") or 0) > INT_MIN:
            continue
        if (x.get("debt") or 0) <= 0 and (x.get("debt_prev") or 0) <= 0:
            out.append({"t": tk, "int": round(float(x["int"]) / 1e6)})
    return out


CASH_YEARS = 2          # anni con la cassa operativa finita fra gli investimenti oltre i quali si segnala


def cash_misplaced(diag: dict) -> list:
    """[{t, years}] titoli non finanziari con almeno CASH_YEARS anni di cassa operativa negativa, utile positivo e
    investimenti in entrata (ADM e BG prima del 17/12, FLEX 2017-2020: crediti ceduti incassati fra gli investimenti).
    Chi spende davvero la cassa (NFLX con le serie, SMCI col magazzino) ha gli investimenti in uscita: non esce."""
    return [{"t": tk, "years": x["cash_inv"]} for tk, x in sorted(diag.items())
            if not x.get("fin") and len(x.get("cash_inv") or []) >= CASH_YEARS]


def short_history(years: dict, added: dict, today: pd.Timestamp) -> list:
    """[{t, added, years}] titoli nell'indice da almeno MEMBER_YEARS anni con meno di MIN_YEARS esercizi (0 = senza
    dati). years: {ticker: esercizi in archivio}; added: {ticker: data d'ingresso nell'S&P 500}."""
    out = []
    lim = today - pd.DateOffset(years=MEMBER_YEARS)
    for tk, n in sorted(years.items()):
        a = pd.to_datetime(added.get(tk), errors="coerce")
        if pd.notna(a) and a <= lim and n < MIN_YEARS:
            out.append({"t": tk, "added": a.strftime("%Y-%m-%d"), "years": int(n)})
    return out


def _entered_as_ticker(added: dict) -> dict:
    """Data d'ingresso del TICKER: se lo storico della composizione lo vede entrare ("in") dopo la data di Wikipedia,
    vale quella. Chi cambia ticker eredita la data del predecessore (SKYD = Paramount Skydance, "dal 1994" come la
    vecchia Paramount, ma Skydance e' l'acquirente contabile: i bilanci di Paramount non sono i suoi)."""
    try:
        m = pd.read_csv(data("history/sp500_membership.csv"), usecols=["date", "event", "Symbol"])
    except Exception:
        return added
    ins = m[m["event"] == "in"].groupby(m["Symbol"].str.replace(".", "-", regex=False))["date"].max()
    out = dict(added)
    for tk, d in ins.items():
        a = pd.to_datetime(out.get(tk), errors="coerce")
        if pd.isna(a) or pd.Timestamp(d) > a:
            out[tk] = d
    return out


def message(res: dict) -> str:
    """Messaggio Telegram (HTML), anche quando non ci sono problemi."""
    esc = html.escape
    head = f"<b>Business check data</b> · run of {esc(res['day'])}"
    if res["ok"]:
        return (f"{head}\nNo problems: debt read for every non-financial company paying interest, "
                f"at least {MIN_YEARS} years of reports for every member of {MEMBER_YEARS}+ years, "
                f"no operating cash booked as investing.")
    lines = [head]
    if res["debt_unread"]:
        lines.append(f"\n<b>DEBT NOT READ</b> · {len(res['debt_unread'])}\n<i>interest paid but zero debt in the last "
                     f"two reports: fair value too high, criterion 9 wrong</i>")
        lines += [f"  {esc(x['t'])}: interest ${x['int']:,}M" for x in res["debt_unread"]]
    if res["short_history"]:
        lines.append(f"\n<b>HISTORY MISSING</b> · {len(res['short_history'])}\n<i>in the S&amp;P 500 for "
                     f"{MEMBER_YEARS}+ years but fewer than {MIN_YEARS} years of reports: no verdict</i>")
        lines += [f"  {esc(x['t'])}: in the index since {x['added']}, {x['years']} years of reports"
                  for x in res["short_history"]]
    if res.get("cash_misplaced"):
        lines.append(f"\n<b>OPERATING CASH IN INVESTING</b> · {len(res['cash_misplaced'])}\n<i>negative operating cash "
                     f"while profitable, with cash coming in from investing: fair value too low, criterion 4 wrong</i>")
        lines += [f"  {esc(x['t'])}: {', '.join(map(str, x['years']))}" for x in res["cash_misplaced"]]
    return "\n".join(lines)


def run(diag: dict, years: dict, day: str, today: pd.Timestamp = None, path: str = None) -> dict:
    """diag: {ticker: {int, debt, debt_prev, fin, cash_inv}}; years: {ticker: esercizi} (0 per chi non ha dati)."""
    today = today if today is not None else pd.Timestamp.today().normalize()
    try:
        cons = pd.read_csv(data("sp500_constituents.csv"))
        added = dict(zip(cons["Symbol"].str.replace(".", "-", regex=False), cons["Date added"]))
    except Exception:
        added = {}
    added = _entered_as_ticker(added)
    res = {"day": day, "debt_unread": debt_unread(diag), "short_history": short_history(years, added, today),
           "cash_misplaced": cash_misplaced(diag)}
    res["ok"] = not res["debt_unread"] and not res["short_history"] and not res["cash_misplaced"]
    res["text"] = message(res)
    with open(path or OUT, "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1, ensure_ascii=False)
    print(f"  controlli criteri: debito non letto {len(res['debt_unread'])}, storia mancante "
          f"{len(res['short_history'])}, cassa operativa fra gli investimenti {len(res['cash_misplaced'])}")
    return res


def load(path: str = None) -> dict | None:
    try:
        with open(path or OUT, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None
