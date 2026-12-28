"""
data_status.py — I segnali per l'apertura sono calcolati sulla seduta GIUSTA? (17/11/2026, prima di operare davvero)

Il 17/11 Yahoo ha risposto vuoto per SPY e la pagina NEWS del giorno non e' uscita; un guasto simile sul price
cache lascerebbe portafogli e ordini dell'apertura calcolati sulla seduta PRIMA, e nulla lo direbbe: festivo e
guasto di Yahoo hanno lo stesso aspetto (il cache resta fermo). Qui si confronta il cache con il calendario
NYSE (src/rank/nyse_calendar.py) e si scrive web/data_status.json, che il sito mostra come banner:

  stale     manca almeno una seduta che doveva esserci: ordini e portafogli NON validi per l'apertura
  warning   la seduta c'e', ma un titolo DETENUTO o in un ORDINE non ha il prezzo dell'ultima seduta
  ok        tutto allineato (i buchi di titoli non detenuti e non in ordine sono solo elencati: ranking)

Uso:  python -m src.orchestrate.data_status                 # scrive web/data_status.json
      python -m src.orchestrate.data_status --need-recovery # stampa run=true|false (GitHub Actions): il
                                                            # giro di recupero riparte solo se serve
"""
import argparse
import datetime as dt
import glob
import html
import json
import os

import pandas as pd

from src.paths import data, ROOT_DIR
from src.rank import nyse_calendar as nc
from src.rank import price_cache

OUT = os.path.join(ROOT_DIR, "web", "data_status.json")

# SERIE MACRO FERME (27/12): dal 10/12 il CSV pubblico di FRED non rispondeva, i giri tenevano i file salvati e nessuno
# se n'e' accorto per due settimane. Giornaliere: escono il giorno lavorativo dopo, 7 giorni coprono i ponti festivi.
# Mensili: il mese M esce a meta' del mese M+1 (CPI ~10-15, disoccupazione il primo venerdi'), quindi il mese atteso
# e' quello di 50 giorni fa (il 27/12 novembre, il 20/01 dicembre).
MACRO_DAILY = {"DFF": "Fed funds (daily)", "DGS10": "Treasury 10Y", "VIXCLS": "VIX"}
MACRO_MONTHLY = {"CPIAUCSL": "CPI", "UNRATE": "unemployment"}
MACRO_DAILY_DAYS = 7
MACRO_MONTHLY_DAYS = 50


def _holders() -> dict:
    """{ticker: [pid]} delle posizioni aperte dei portafogli pubblicati."""
    from src.export.export_portfolio import HIDDEN
    out = {}
    for p in glob.glob(data("portfolio_state_*.json")):
        pid = os.path.basename(p)[len("portfolio_state_"):-5]
        if pid in HIDDEN:
            continue
        try:
            pos = json.load(open(p, encoding="utf-8")).get("positions", {})
        except Exception:
            continue
        for t in pos:
            out.setdefault(t, []).append(pid)
    return out


def _orders() -> dict:
    """{ticker: [(pid, 'buy'|'sell')]} dalle operazioni della prossima apertura."""
    try:
        no = json.load(open(data("next_open.json"), encoding="utf-8"))
    except Exception:
        return {}
    out = {}
    for pid, o in no.items():
        for side in ("buy", "sell"):
            for x in o.get(side, []):
                out.setdefault(x["ticker"], []).append([pid, side])
    return out


def _names() -> dict:
    """{pid: nome breve} da web/portfolios.json (prima del trattino: 'SMART LIVE')."""
    try:
        pf = json.load(open(os.path.join(ROOT_DIR, "web", "portfolios.json"), encoding="utf-8"))["portfolios"]
        return {p["id"]: p["name"].split(" — ")[0] for p in pf}
    except Exception:
        return {}


def _universe(cache: pd.DataFrame, held: set) -> list:
    from src.portfolio.sector_etf_portfolio import ALL_ETFS
    u = {"SPY", "SOXX"} | set(ALL_ETFS) | held
    try:
        con = pd.read_csv(data("sp500_constituents.csv"))
        u |= set(con["Symbol"].astype(str).str.replace(".", "-", regex=False))
    except Exception:
        u |= set(cache.columns)
    return sorted(t for t in u if t in cache.columns)


METRIC = {"revenue_ttm": "Revenue (TTM)", "netincome_ttm": "Net income (TTM)", "eps_ttm": "EPS (TTM)",
          "equity": "Equity", "assets": "Assets", "liabilities": "Liabilities", "roe": "ROE",
          "debt_to_equity": "Debt/equity", "rev_hist": "Revenue history", "ni_hist": "Earnings history"}
TG_MAX = 4000   # limite di Telegram 4096 caratteri


def macro_stale(now_utc) -> list:
    """Serie FRED ferme (data/macro_fred.csv: raccolta del contesto, data/macro/monthly.csv: fase macro), una riga per
    serie: {"series", "label", "file", "last", "expected"}. File mancante o illeggibile = serie ferma."""
    today = pd.Timestamp(now_utc).tz_localize(None).normalize() if pd.Timestamp(now_utc).tzinfo is None \
        else pd.Timestamp(now_utc).tz_convert(None).normalize()
    out = []
    try:
        d = pd.read_csv(data("macro_fred.csv"), usecols=["date", "series"])
        last = d.groupby("series")["date"].max()
    except Exception:
        last = pd.Series(dtype=object)
    lim_d = (today - pd.Timedelta(days=MACRO_DAILY_DAYS)).strftime("%Y-%m-%d")
    for s, lab in MACRO_DAILY.items():
        v = last.get(s)
        if not isinstance(v, str) or v < lim_d:
            out.append({"series": s, "label": lab, "file": "macro_fred.csv", "last": v if isinstance(v, str) else None,
                        "expected": lim_d})
    try:
        m = pd.read_csv(os.path.join(data("macro"), "monthly.csv"), index_col=0, parse_dates=True)
    except Exception:
        m = pd.DataFrame()
    lim_m = (today - pd.Timedelta(days=MACRO_MONTHLY_DAYS)).strftime("%Y-%m")
    for s, lab in MACRO_MONTHLY.items():
        v = m[s].dropna().index.max().strftime("%Y-%m") if s in m.columns and m[s].notna().any() else None
        if v is None or v < lim_m:
            out.append({"series": s, "label": lab, "file": "macro/monthly.csv", "last": v, "expected": lim_m})
    return out


def _macro_lines(macro: list) -> list:
    esc = html.escape
    if not macro:
        return []
    return ([f"\n<b>MACRO DATA (FRED) NOT UPDATED</b> · {len(macro)}"]
            + [f"  {esc(x['label'])} ({esc(x['series'])}): last {esc(x['last'] or 'none')}, expected {esc(x['expected'])}"
               for x in macro])


def gaps_alert(gaps: list, day: str, hist: list | None = None, macro: list | None = None):
    """Avviso notturno (/gapsalert, 04/12 utente: "solo sui buchi effettivi"): i soli buchi APERTI e i problemi dello
    storico degli ingressi (input_history.issues), None se non ce ne sono (niente messaggio). Le sostituzioni
    automatiche restano in /gaps."""
    open_ = [g for g in gaps if not g.get("fixed")]
    return gaps_message(open_, [], day, hist, macro) if (open_ or hist or macro) else None


def gaps_message(gaps: list, lag: list, day: str, hist: list | None = None, macro: list | None = None) -> str:
    """Messaggio Telegram (HTML) degli indicatori di bilancio: prima i buchi APERTI (incidono sul ranking), poi le
    sostituzioni automatiche (P/E da capitalizzazione / utile), poi i bilanci non ancora caricati da EDGAR, poi lo
    storico degli ingressi (data/history/: sedute non salvate, errori). Tagliato per righe intere: un taglio a meta'
    di un <b> rompe il messaggio."""
    esc = html.escape
    hist_lines = ([f"\n<b>INPUT HISTORY NOT SAVED</b> · {len(hist)}"] + [f"  {esc(h)}" for h in hist]) if hist \
        else ["\nInput history: every session saved."]
    if not gaps and not lag:
        return "\n".join([f"<b>Financial indicators</b> · run of {esc(day)}\nAll computed (S&amp;P 500)."]
                         + _macro_lines(macro) + hist_lines)
    lines = [f"<b>Financial indicators</b> · run of {esc(day)}"] + _macro_lines(macro)

    def section(title, lst):
        lines.append(f"\n<b>{title}</b> · {len(lst)}")
        by = {}
        for g in lst:
            by.setdefault(g["metric"], []).append(g)
        for m, gg in by.items():
            lines.append(f"<i>{esc(METRIC.get(m, m))}</i>")
            lines.extend(f"  {esc(g['ticker'])}: {esc(g['en'])}" for g in gg)

    open_, fixed = [g for g in gaps if not g.get("fixed")], [g for g in gaps if g.get("fixed")]
    if open_:
        section("NOT COMPUTED", open_)
    else:
        lines.append("\nNo open gaps: every indicator is computed.")
    if fixed:
        section("REPLACED AUTOMATICALLY", fixed)
    if lag:
        lines.append(f"\n<b>NEW REPORT NOT LOADED BY EDGAR YET</b> · {len(lag)}")
        lines.extend(f"  {esc(x['ticker'])}: filed {esc(x['filed'])}, data until {esc(x['data_until'])}" for x in lag)
    # lo storico va PRIMA delle liste lunghe nel taglio: se il messaggio e' troppo lungo si perde la coda dei titoli,
    # non l'avviso che una seduta non e' stata salvata
    if hist:
        lines[1:1] = hist_lines
    else:
        lines.extend(hist_lines)
    out = ""
    for ln in lines:
        if len(out) + len(ln) + 50 > TG_MAX:
            return out + "\n... (list cut: too long for one message)"
        out += ("\n" if out else "") + ln
    return out


def build(now=None, cache: pd.DataFrame | None = None) -> dict:
    cache = price_cache.load() if cache is None else cache
    now_utc = pd.Timestamp.now(tz="UTC") if now is None else pd.Timestamp(now)
    exp = nc.expected_session(now_utc)
    last = cache.index.max() if len(cache) else None
    missing = nc.sessions_between(last, exp) if last is not None else [exp]
    hold, orders = _holders(), _orders()
    holes = []
    if last is not None:
        row = cache.loc[last]
        for t in _universe(cache, set(hold)):
            if pd.isna(row.get(t)) and not cache[t].iloc[:-1].dropna().empty:
                where = "order" if t in orders else ("held" if t in hold else "other")
                holes.append({"ticker": t, "where": where, "held_by": hold.get(t, []),
                              "orders": orders.get(t, []),
                              "last_price": cache[t].dropna().index.max().strftime("%Y-%m-%d")})
    holes.sort(key=lambda h: (["order", "held", "other"].index(h["where"]), h["ticker"]))
    etf_asof = None
    try:
        e = pd.read_csv(data("etf_prices.csv"), index_col=0, parse_dates=True)
        etf_asof = e["SPY"].dropna().index.max().strftime("%Y-%m-%d")
    except Exception:
        pass
    last_s = last.strftime("%Y-%m-%d") if last is not None else None
    msgs = []
    if missing:
        status = "stale"
        msgs.append(f"Prices stop at the close of {last_s}, but the session of {exp:%Y-%m-%d} is missing "
                    f"({len(missing)} session{'s' if len(missing) > 1 else ''} behind): portfolios and next-open "
                    f"orders are NOT valid for the next open. A recovery run retries before the open.")
    elif any(h["where"] != "other" for h in holes):
        status = "warning"
        names = _names()

        def desc(h):
            o = [f"{s.upper()} in {names.get(p, p)}" for p, s in h["orders"]]
            hb = [names.get(p, p) for p in h["held_by"]]
            if hb:
                o.append("held by " + ", ".join(hb))
            return f"{h['ticker']} ({'; '.join(o)})"
        k = [desc(h) for h in holes if h["where"] != "other"]
        many = len(k) > 1
        msgs.append(f"The {last_s} session is in for the rest of the market, but no price for {', '.join(k)}: "
                    f"{'their' if many else 'its'} signals use the previous close. "
                    f"Check {'them' if many else 'it'} before trading.")
    else:
        status = "ok"
    if etf_asof and last_s and etf_asof < last_s:
        msgs.append(f"ETF data (DAILY NEWS page) stops at {etf_asof}.")
    # EDGAR (02/12): l'indice dei depositi del giorno esce alle ~22:02 di New York (in rari giorni ore dopo). Se il giro
    # l'ha mancato, il checkpoint resta prima della seduta attesa: smart money e voti degli 8-K senza quel giorno.
    try:
        edgar_cp = json.load(open(data("edgar_checkpoint.json"), encoding="utf-8")).get("last_processed_date")
    except Exception:
        edgar_cp = None
    edgar_behind = bool(edgar_cp) and edgar_cp < exp.strftime("%Y-%m-%d")
    # BILANCI IN RITARDO (04/12): trimestrale depositata ma non ancora nei dati strutturati di EDGAR. Solo un avviso,
    # lo stato non cambia (non e' un motivo per un giro di recupero: i fondamentali si riprovano a ogni giro).
    try:
        from src.collect.refresh_fundamentals import lagging
        lag = lagging(now_utc.date())
    except Exception:
        lag = []
    # INDICATORI DI BILANCIO NON CALCOLATI (04/12, refresh_fundamentals.diagnose): niente banner, li manda il bot
    # Telegram col comando /gaps. Solo i titoli dell'indice; i buchi legittimi (patrimonio negativo) non ci sono.
    # fixed=True: il ranking l'ha gia' sostituito (P/E da capitalizzazione / utile, factor_ranking pe_note)
    try:
        notes = dict(pd.read_csv(data("sp500_factor_ranking.csv"), usecols=["ticker", "pe_note"]).dropna()
                     .itertuples(index=False))
    except Exception:
        notes = {}
    try:
        from src.collect.refresh_fundamentals import gaps as _gaps
        con = pd.read_csv(data("sp500_constituents.csv"))
        fgaps = [{"ticker": g["ticker"], "metric": g["metric"], "en": g["en"],
                  "fixed": g["metric"] == "eps_ttm" and g["ticker"] in notes}
                 for g in _gaps(tickers=set(con["Symbol"].astype(str).str.replace(".", "-", regex=False)))]
    except Exception:
        fgaps = []
    # EPS DICHIARATO INCOERENTE con l'utile (pe_note "eps_off:<rapporto>"): P/E sostituito
    for t, n in sorted(notes.items()):
        if str(n).startswith("eps_off:"):
            x = str(n)[8:]
            why = ("reported EPS and earnings have opposite signs" if x.startswith("-") else
                   f"reported EPS gives a P/E {x}x market cap / earnings (split not reflected in the EPS?)")
            fgaps.append({"ticker": t, "metric": "eps_ttm", "fixed": True,
                          "en": f"{why}: P/E from market cap / earnings"})
    if lag:
        msgs.append(f"Financial data of {len(lag)} compan{'ies' if len(lag) > 1 else 'y'} still from the previous report "
                    f"(EDGAR has not loaded the new one yet): "
                    + ", ".join(f"{x['ticker']} (filed {x['filed']})" for x in lag)
                    + ". Their value, quality and growth may be out of date.")
    # STORICO DEGLI INGRESSI (04/12, data/history/): sedute senza fotografia, sedute perse, errori dei registri. Niente
    # banner: va nel messaggio /gaps e nell'avviso /gapsalert
    try:
        from src.collect import input_history
        hist = input_history.issues(last_s)
    except Exception as e:
        hist = [f"input history unreadable ({e})"]
    macro = macro_stale(now_utc)
    if macro:
        msgs.append("Macro data (FRED) not updated: " + ", ".join(
            f"{x['label']} stops at {x['last'] or 'none'}" for x in macro) + ". The MACRO page uses the last reading.")
    gen = now_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
    return {"macro_stale": macro,"generated": gen, "status": status,
            "edgar_checkpoint": edgar_cp, "edgar_behind": edgar_behind, "fundamentals_lag": lag,
            "fundamentals_gaps": fgaps, "history_issues": hist,
            # testo pronto per il bot Telegram (/gaps e avviso notturno): scritto qui una volta sola
            "gaps_message": gaps_message(fgaps, lag, gen[:10], hist, macro),
            "gaps_alert": gaps_alert(fgaps, gen[:10], hist, macro),
            "expected_session": exp.strftime("%Y-%m-%d"), "last_session": last_s,
            "missing_sessions": [d.strftime("%Y-%m-%d") for d in missing],
            "next_open": nc.next_session(exp).strftime("%Y-%m-%d"),
            # sedute da quella attesa in avanti: il sito (data_status.js) ricalcola da solo la seduta attesa,
            # cosi' se i giri si fermano il banner diventa rosso anche senza un nuovo data_status.json
            "calendar": nc.upcoming(exp, 15),
            "holes": holes, "etf_asof": etf_asof, "messages": msgs}


def need_recovery(st: dict) -> bool:
    """Il giro di recupero serve se manca una seduta, un titolo detenuto / in ordine non ha prezzo, o l'indice EDGAR
    della seduta attesa non e' ancora stato letto (uscito dopo il giro principale)."""
    return st["status"] in ("stale", "warning") or bool(st.get("edgar_behind"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--need-recovery", action="store_true")
    a = ap.parse_args()
    st = build()
    if a.need_recovery:
        need = need_recovery(st)
        print(f"run={'true' if need else 'false'}")          # per $GITHUB_OUTPUT
        print(f"  stato dati {st['status']}: ultima seduta {st['last_session']}, attesa {st['expected_session']}, "
              f"EDGAR letto fino al {st.get('edgar_checkpoint')}"
              f"{' -> giro di recupero' if need else ' -> niente da recuperare'}", flush=True)
        return
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(st, f, ensure_ascii=False, indent=1)
    other = sum(1 for h in st["holes"] if h["where"] == "other")
    print(f"  stato dati {st['status'].upper()}: ultima seduta {st['last_session']}, attesa {st['expected_session']}, "
          f"prossima apertura {st['next_open']}; titoli senza prezzo: "
          f"{[h['ticker'] for h in st['holes'] if h['where'] != 'other']} in ordine/detenuti, {other} altri")
    for m in st["messages"]:
        print(f"  ! {m}")


if __name__ == "__main__":
    main()
