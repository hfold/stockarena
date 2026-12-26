"""
input_history.py — Storico dei DATI IN INGRESSO del ranking, seduta per seduta (04/12/2026).

Perche': molti file di data/ vengono SOVRASCRITTI a ogni giro (composizione S&P 500, dati di mercato con prezzo
obiettivo e upside, fondamentali, date attese dei risultati) e i pesi dei politici non erano salvati da nessuna
parte. Per rifare un test o verificare una modifica sul passato bisognava ripescare le versioni da git, e alcune
cose (chi e' uscito dall'indice e quando, l'upside di ottobre) non c'erano proprio. Qui ogni giro salva cosa
ha usato, cosi' `inputs_on(giorno)` ridà gli ingressi di quella seduta.

Tutto in data/history/, CSV semplici (git li comprime bene perche' le righe cambiano poco da un giorno all'altro):
  sp500_membership.csv       eventi della composizione: start (inizio registro) / in / out / change (settore, nome...)
  market_<anno>.csv          dati di mercato di ogni seduta (prezzo, cap, prezzo obiettivo, analisti, upside, momentum...)
  price_by_year.csv          prezzi di fine anno usati dalla compression, solo quando cambiano (l'anno in corso = prezzo)
  fundamentals_changes.csv   fondamentali EDGAR: solo le righe CAMBIATE rispetto allo stato precedente
  politician_weights.csv     pesi dei politici ammessi di ogni seduta
  price_revisions.csv        prezzi PASSATI riscritti (split, dividendi, buchi riempiti): fattore e intervallo
  earnings_seen.csv          date dei risultati (attese e passate), con il giorno in cui sono comparse
La colonna `source` dice da dove viene la riga: live = registrata dal giro di quella seduta, git = ricostruita dalle
versioni in git (recupero del 04/12, prima che esistesse il registro).

Chi scrive: factor_ranking.main (record_day, dopo lo storico del ranking: stessa seduta), price_cache.update e
context_collector (log_revisions, prima di salvare), earnings.refresh (log_earnings). Mai a mano.

NOTA sui fondamentali: qui c'e' quello che il giro ha USATO quel giorno. Le sedute prima del 04/12 sono state
ricalcolate nello storico del ranking coi fondamentali CORRETTI dell'archivio data/fundamentals_pit/ (vedi
ranking_corrections.csv): per i bilanci "giusti" a una data si usa quell'archivio, non questo registro.

Uso:  python -m src.collect.input_history               # stato del registro
      python -m src.collect.input_history --backfill    # ricostruzione dalle versioni in git (una volta)
"""
import io
import json
import os
import subprocess

import pandas as pd

from src.paths import ROOT_DIR, data

DIR = data("history")
MEMBERSHIP = os.path.join(DIR, "sp500_membership.csv")
PRICE_BY_YEAR = os.path.join(DIR, "price_by_year.csv")
FUND_CHANGES = os.path.join(DIR, "fundamentals_changes.csv")
POL_WEIGHTS = os.path.join(DIR, "politician_weights.csv")
REVISIONS = os.path.join(DIR, "price_revisions.csv")
EARNINGS = os.path.join(DIR, "earnings_seen.csv")

# ultimo errore di ogni parte del registro (tolto al primo giro riuscito): lo legge data_status per /gaps e
# l'avviso notturno /gapsalert, perche' i [WARN] del log di GitHub non li vede nessuno
ERRORS = data("history_errors.json")
LOST = os.path.join(DIR, "lost_sessions.csv")    # sedute senza fotografia e senza versione in git (perse)

CONST_COLS = ["Symbol", "Security", "GICS Sector", "GICS Sub-Industry", "Headquarters Location", "Date added",
              "CIK", "Founded"]
MARKET_COLS = ["ticker", "marketCap", "price", "target_price", "n_analysts", "upside", "momentum_12m",
               "momentum_6m", "mom_ewma", "volatility", "max_drawdown", "fetched_at"]
FLOAT_FMT = "%.10g"
REV_TOL = 1e-4          # differenza relativa sotto cui un prezzo non e' "riscritto" (arrotondamenti)


def market_path(year) -> str:
    return os.path.join(DIR, f"market_{int(year)}.csv")


def _read(path, **kw) -> pd.DataFrame | None:
    return pd.read_csv(path, dtype=str, keep_default_na=False, **kw) if os.path.exists(path) else None


def _write(df: pd.DataFrame, path: str):
    os.makedirs(DIR, exist_ok=True)
    df.to_csv(path, index=False, float_format=FLOAT_FMT)


def _str(df: pd.DataFrame) -> pd.DataFrame:
    """Tutto a testo come verrebbe riletto (NaN -> ''), per confrontare stati senza falsi cambiamenti."""
    out = df.copy()
    for c in out.columns:
        if pd.api.types.is_float_dtype(out[c]):
            out[c] = out[c].map(lambda v: "" if pd.isna(v) else (FLOAT_FMT % v))
        else:
            out[c] = out[c].map(lambda v: "" if (v is None or (isinstance(v, float) and pd.isna(v))) else str(v))
    return out


def _errors() -> dict:
    if not os.path.exists(ERRORS):
        return {}
    with open(ERRORS, encoding="utf-8") as f:
        return json.load(f)


def note(kind: str, error=None, day: str | None = None):
    """Registra (error) o toglie (error=None) l'ultimo errore della parte `kind` del registro. Non solleva mai."""
    try:
        cur = _errors()
        if error is None:
            if kind not in cur:
                return
            cur.pop(kind)
        else:
            cur[kind] = {"day": day or pd.Timestamp.today().date().isoformat(), "error": str(error)[:200]}
        if cur:
            with open(ERRORS, "w", encoding="utf-8") as f:
                json.dump(cur, f, indent=1, sort_keys=True)
        elif os.path.exists(ERRORS):
            os.remove(ERRORS)
    except Exception:
        pass


def issues(session: str | None = None) -> list:
    """Problemi del registro in inglese (testo del bot Telegram): sedute senza fotografia (compresa `session`, la
    seduta del giro), sedute scoperte perse in questo giro, ultimi errori."""
    out = []
    try:
        err = _errors()
    except Exception:
        err = {}
    if session and os.path.exists(LOST):
        lost = pd.read_csv(LOST, dtype=str)
        lost = lost[lost["found_on"] == session]["date"].tolist()
        if lost:
            out.append(f"sessions LOST (no git version to rebuild them from): {', '.join(lost)}")
    miss = missing_days()
    if miss:
        e = err.get("snapshot")
        out.append(f"sessions without input snapshot: {', '.join(miss)}"
                   + (f" (last error {e['day']}: {e['error']})" if e else "")
                   + ". The next run retries them from git.")
    elif "snapshot" in err:
        e = err["snapshot"]
        out.append(f"input snapshot failed on {e['day']}: {e['error']}. The next run retries it from git.")
    if "recovery" in err:
        e = err["recovery"]
        out.append(f"recovery from git failed on {e['day']}: {e['error']}. Retried at the next run.")
    for k in sorted(err):
        e = err[k]
        if k.startswith("revisions:"):
            out.append(f"rewritten past prices of {k[10:]} not logged on {e['day']}: {e['error']} "
                       "(that rewrite is lost from the log)")
        elif k == "earnings":
            out.append(f"earnings dates not logged on {e['day']}: {e['error']} (logged again at the next refresh)")
    return out


def session_day() -> str:
    """La seduta valorizzata (ultima data del price cache), come ranking_history.append."""
    from src.rank import price_cache
    c = price_cache.load()
    return c.index.max().date().isoformat() if len(c) else pd.Timestamp.today().date().isoformat()


# ── composizione S&P 500 ───────────────────────────────────────────────────────

def members_on(day) -> pd.DataFrame | None:
    """Composizione dell'indice a fine `day` (formato di sp500_constituents.csv). None se prima del registro."""
    log = _read(MEMBERSHIP)
    day = pd.Timestamp(day).strftime("%Y-%m-%d")
    if log is None or not (log["date"] <= day).any():
        return None
    return members_on_log(log, day)


def _membership_events(prev: pd.DataFrame | None, cur: pd.DataFrame, day: str) -> pd.DataFrame:
    cur = _str(cur.reindex(columns=CONST_COLS)).drop_duplicates("Symbol").set_index("Symbol")
    if prev is None:
        ev = cur.reset_index().assign(event="start")
    else:
        prev = prev.set_index("Symbol")
        new = cur.index.difference(prev.index)
        gone = prev.index.difference(cur.index)
        both = cur.index.intersection(prev.index)
        changed = [s for s in both if (cur.loc[s] != prev.loc[s, cur.columns]).any()]
        ev = pd.concat([cur.loc[new].reset_index().assign(event="in"),
                        prev.loc[gone].reset_index().assign(event="out"),
                        cur.loc[changed].reset_index().assign(event="change")], ignore_index=True)
    ev.insert(0, "date", day)
    return ev[["date", "event"] + CONST_COLS]


def record_membership(const: pd.DataFrame, day: str, source: str = "live") -> int:
    log = _read(MEMBERSHIP)
    if log is not None:
        log = log[log["date"] < day]           # rilanciare la stessa seduta sostituisce
    prev = members_on_log(log, day) if log is not None and len(log) else None
    ev = _membership_events(prev, const, day).assign(source=source)
    _write(pd.concat([log, ev], ignore_index=True) if log is not None else ev, MEMBERSHIP)
    return len(ev)


def members_on_log(log: pd.DataFrame, day: str) -> pd.DataFrame:
    """Ripercorre gli eventi fino a `day` compreso."""
    state = {}
    for _, r in log[log["date"] <= day].iterrows():
        if r["event"] == "out":
            state.pop(r["Symbol"], None)
        else:
            state[r["Symbol"]] = {c: r.get(c, "") for c in CONST_COLS}
    return pd.DataFrame(list(state.values()), columns=CONST_COLS)


# ── dati di mercato ────────────────────────────────────────────────────────────

def _pby_strip(js, year: int) -> str:
    """price_by_year senza l'anno in corso (che e' il prezzo del giorno): cambia solo a fine anno o se il
    price cache riscrive un prezzo passato."""
    try:
        d = json.loads(js) if isinstance(js, str) and js else {}
    except Exception:
        return ""
    d = {str(k): round(float(v), 6) for k, v in d.items() if str(k) != str(year) and v is not None}
    return json.dumps(dict(sorted(d.items())))


def record_market(raw: pd.DataFrame, day: str, source: str = "live") -> int:
    year = int(day[:4])
    snap = raw.reindex(columns=MARKET_COLS).copy()
    snap.insert(0, "date", day)
    snap["source"] = source
    path = market_path(year)
    old = pd.read_csv(path, dtype={"date": str}) if os.path.exists(path) else None
    out = pd.concat([old[old["date"] != day], snap], ignore_index=True) if old is not None else snap
    _write(out.sort_values(["date", "ticker"]), path)
    # prezzi di fine anno: solo quando cambiano
    pby = pd.DataFrame({"ticker": raw["ticker"].astype(str),
                        "price_by_year": [_pby_strip(v, year) for v in raw.get("price_by_year", [""] * len(raw))]})
    log = _read(PRICE_BY_YEAR)
    if log is not None:
        log = log[log["date"] < day]
        last = log.drop_duplicates("ticker", keep="last").set_index("ticker")["price_by_year"]
        pby = pby[pby["ticker"].map(last).fillna("\0") != pby["price_by_year"]]
    if len(pby):
        pby.insert(0, "date", day)
        pby["source"] = source
        log = pd.concat([log, pby], ignore_index=True) if log is not None else pby
    if log is not None:
        _write(log, PRICE_BY_YEAR)
    return len(snap)


def market_on(day) -> pd.DataFrame | None:
    """Dati di mercato della seduta `day` nel formato di sp500_factor_raw.csv (price_by_year ricomposto)."""
    day = pd.Timestamp(day).strftime("%Y-%m-%d")
    path = market_path(day[:4])
    if not os.path.exists(path):
        return None
    m = pd.read_csv(path, dtype={"date": str, "ticker": str, "fetched_at": str})
    m = m[m["date"] == day].drop(columns=["date", "source"], errors="ignore")
    if not len(m):
        return None
    log = _read(PRICE_BY_YEAR)
    last = {}
    if log is not None:
        last = log[log["date"] <= day].drop_duplicates("ticker", keep="last").set_index("ticker")["price_by_year"]
    year = day[:4]

    def pby(r):
        d = json.loads(last.get(r["ticker"]) or "{}") if len(last) else {}
        if pd.notna(r["price"]):
            d[year] = float(r["price"])
        return json.dumps({int(k): v for k, v in sorted(d.items())})
    m["price_by_year"] = m.apply(pby, axis=1)
    cols = [c for c in MARKET_COLS if c != "fetched_at"] + ["price_by_year", "fetched_at"]
    return m[cols].reset_index(drop=True)


# ── fondamentali ───────────────────────────────────────────────────────────────

def record_fundamentals(fund: pd.DataFrame, day: str, source: str = "live") -> int:
    cur = _str(fund).drop_duplicates("ticker", keep="last")
    log = _read(FUND_CHANGES)
    if log is not None:
        log = log[log["date"] < day]
        prev = log.drop_duplicates("ticker", keep="last").set_index("ticker")
        cmp = [c for c in cur.columns if c not in ("ticker", "fetched_at")]
        def changed(r):
            if r["ticker"] not in prev.index:
                return True
            p = prev.loc[r["ticker"]]
            return any(str(r[c]) != str(p.get(c, "")) for c in cmp)
        cur = cur[cur.apply(changed, axis=1)]
    new = cur.copy()
    new.insert(0, "date", day)
    new["source"] = source
    out = pd.concat([log, new], ignore_index=True) if log is not None else new
    _write(out, FUND_CHANGES)
    return len(new)


def fundamentals_on(day) -> pd.DataFrame | None:
    """Fondamentali come li ha usati il giro della seduta `day` (formato di fundamentals_edgar.csv)."""
    log = _read(FUND_CHANGES)
    if log is None:
        return None
    day = pd.Timestamp(day).strftime("%Y-%m-%d")
    f = log[log["date"] <= day].drop_duplicates("ticker", keep="last")
    if not len(f):
        return None
    f = f.drop(columns=["date", "source"]).replace("", pd.NA)
    for c in f.columns:
        if c not in ("ticker", "fetched_at", "last_filed", "last_period", "eps_last_end", "rev_hist", "ni_hist"):
            f[c] = pd.to_numeric(f[c], errors="coerce")
    return f.reset_index(drop=True)


# ── pesi dei politici ──────────────────────────────────────────────────────────

def record_weights(day: str, weights: dict | None = None, source: str = "live") -> int:
    if weights is None:
        from src.collect import congress_stats
        weights = congress_stats.filer_weights(asof=day)
    rows = [{"date": day, "filer": f, **v, "source": source} for f, v in sorted(weights.items())]
    old = pd.read_csv(POL_WEIGHTS, dtype={"date": str}) if os.path.exists(POL_WEIGHTS) else None
    new = pd.DataFrame(rows, columns=["date", "filer", "weight", "best_tf", "best_alpha", "source"]) if rows \
        else pd.DataFrame([{"date": day, "filer": "", "source": source}])     # seduta senza ammessi: resta segnata
    out = pd.concat([old[old["date"] != day], new], ignore_index=True) if old is not None else new
    _write(out.sort_values(["date", "filer"]), POL_WEIGHTS)
    return len(rows)


def weights_on(day) -> dict | None:
    if not os.path.exists(POL_WEIGHTS):
        return None
    w = pd.read_csv(POL_WEIGHTS, dtype={"date": str})
    w = w[w["date"] == pd.Timestamp(day).strftime("%Y-%m-%d")]
    if not len(w):
        return None
    w = w[w["filer"].notna() & (w["filer"] != "")]
    return {r["filer"]: {"weight": r["weight"], "best_tf": r["best_tf"], "best_alpha": r["best_alpha"]}
            for _, r in w.iterrows()}


# ── prezzi riscritti ───────────────────────────────────────────────────────────

def revisions(source: str, old: pd.DataFrame | None, new: pd.DataFrame, found_on: str | None = None) -> pd.DataFrame:
    """Valori PASSATI cambiati tra `old` e `new` (stessa forma: date x ticker), raggruppati in tratti consecutivi
    con lo stesso fattore new/old (uno split o un dividendo = una riga sola)."""
    cols = ["found_on", "source", "ticker", "kind", "date_from", "date_to", "n", "factor", "old", "new"]
    if old is None or not len(old) or not len(new):
        return pd.DataFrame(columns=cols)
    found_on = found_on or pd.Timestamp.today().date().isoformat()
    ix = old.index.intersection(new.index)
    cc = old.columns.intersection(new.columns)
    a = old.loc[ix, cc].apply(pd.to_numeric, errors="coerce")
    b = new.loc[ix, cc].apply(pd.to_numeric, errors="coerce")
    moved = a.notna() & b.notna() & ((a - b).abs() > REV_TOL * b.abs().clip(lower=1e-9))
    filled, removed = a.isna() & b.notna(), a.notna() & b.isna()
    rows = []
    for tk in cc[(moved | filled | removed).any().values]:
        for kind, mask in (("changed", moved[tk]), ("filled", filled[tk]), ("removed", removed[tk])):
            if not mask.any():
                continue
            pos = [i for i, m in enumerate(mask.values) if m]
            run = [pos[0]]

            def flush(run):
                d = ix[run]
                f = (b[tk].iloc[run[0]] / a[tk].iloc[run[0]]) if kind == "changed" else None
                rows.append({"found_on": found_on, "source": source, "ticker": tk, "kind": kind,
                             "date_from": d[0].date().isoformat(), "date_to": d[-1].date().isoformat(),
                             "n": len(run), "factor": f, "old": a[tk].iloc[run[0]], "new": b[tk].iloc[run[0]]})
            for p in pos[1:]:
                same = p == run[-1] + 1
                if same and kind == "changed":
                    f0 = b[tk].iloc[run[0]] / a[tk].iloc[run[0]]
                    f1 = b[tk].iloc[p] / a[tk].iloc[p]
                    same = abs(f1 / f0 - 1) < 1e-3
                if same:
                    run.append(p)
                else:
                    flush(run)
                    run = [p]
            flush(run)
    return pd.DataFrame(rows, columns=cols)


def log_revisions(source: str, old: pd.DataFrame | None, new: pd.DataFrame, found_on: str | None = None,
                  verbose: bool = True) -> int:
    """Chiamato da chi riscrive un file di prezzi, PRIMA di salvarlo. Non blocca mai il salvataggio."""
    try:
        r = revisions(source, old, new, found_on)
        if len(r):
            prev = _read(REVISIONS)
            _write(pd.concat([prev, r], ignore_index=True) if prev is not None else r, REVISIONS)
            if verbose:
                ch = r[r["kind"] == "changed"]
                print(f"  [STORICO] {source}: {len(r)} tratti di prezzi passati riscritti/riempiti"
                      + (f" (cambiati: {', '.join(sorted(set(ch['ticker']))[:8])})" if len(ch) else "")
                      + " -> data/history/price_revisions.csv", flush=True)
        note("revisions:" + source)
        return len(r)
    except Exception as e:
        print(f"  [WARN] registro prezzi riscritti non aggiornato ({e})")
        note("revisions:" + source, e, found_on)
        return 0


# ── date dei risultati ─────────────────────────────────────────────────────────

def log_earnings(df: pd.DataFrame, seen_on: str | None = None, source: str = "live") -> int:
    """Coppie (ticker, data, tipo) mai viste prima, con il giorno in cui sono comparse: la data ATTESA che poi
    cambia resta registrata, e le date passate che Yahoo smette di dare non si perdono."""
    try:
        seen_on = seen_on or pd.Timestamp.today().date().isoformat()
        cur = _str(df[["ticker", "date", "kind"]]).drop_duplicates()
        log = _read(EARNINGS)
        if log is not None:
            have = set(zip(log["ticker"], log["date"], log["kind"]))
            cur = cur[[k not in have for k in zip(cur["ticker"], cur["date"], cur["kind"])]]
        if len(cur):
            cur.insert(0, "seen_on", seen_on)
            cur["source"] = source
            _write(pd.concat([log, cur], ignore_index=True) if log is not None else cur, EARNINGS)
        note("earnings")
        return len(cur)
    except Exception as e:
        print(f"  [WARN] registro date dei risultati non aggiornato ({e})")
        note("earnings", e, seen_on)
        return 0


# ── giro giornaliero e lettura ─────────────────────────────────────────────────

def market_days() -> set:
    days = set()
    if os.path.isdir(DIR):
        for f in os.listdir(DIR):
            if f.startswith("market_") and f.endswith(".csv"):
                days |= set(pd.read_csv(os.path.join(DIR, f), dtype=str, usecols=["date"])["date"])
    return days


def missing_days(today: str | None = None) -> list:
    """Sedute con il ranking nello storico ma SENZA fotografia degli ingressi (dall'inizio del registro), escluse
    quelle rifatte dopo (ranking_rebuilt.csv: i loro dati di mercato non sono mai esistiti) e la seduta `today`."""
    from src.rank import ranking_history
    have = market_days()
    if not have:
        return []
    h = ranking_history.load()
    days = set(h["date"].dt.strftime("%Y-%m-%d")) if len(h) else set()
    reb = data("ranking_rebuilt.csv")
    rebuilt = set(pd.read_csv(reb, dtype=str)["date"]) if os.path.exists(reb) else set()
    lost = set(pd.read_csv(LOST, dtype=str)["date"]) if os.path.exists(LOST) else set()
    return sorted(d for d in days
                  if d > min(have) and d not in have and d not in rebuilt and d not in lost and d != today)


def _deepen(verbose=True) -> bool:
    """Su GitHub il repo e' clonato con il SOLO ultimo commit: per ripescare le versioni dei giorni prima serve
    scaricare un po' di storia. False se non e' riuscito (allora una seduta non trovata NON e' persa: si riprova)."""
    if _git("rev-parse", "--is-shallow-repository").strip() == b"true":
        r = subprocess.run(["git", "fetch", "--quiet", "--deepen=60", "origin"], capture_output=True, cwd=ROOT_DIR)
        _SESS.clear()
        if r.returncode:
            msg = r.stderr.decode(errors="ignore").strip()[:200]
            if verbose:
                print(f"  [WARN] storico git non scaricato ({msg})")
            note("recovery", f"git history not downloaded ({msg})")
            return False
    return True


def _insert_day(path: str, day: str, state: pd.DataFrame, record_fn, state_fn, later_days: set,
                source: str = "git") -> int:
    """Inserisce in un registro di CAMBIAMENTI una seduta saltata in mezzo: le sedute dopo vengono riscritte
    confrontandole col nuovo stato precedente (una modifica del giorno saltato annullata il giorno dopo deve
    comparire anche come ritorno indietro)."""
    log = _read(path)
    if log is None or not len(log):
        return record_fn(state, day, source=source)
    later = sorted(d for d in (set(log["date"]) | later_days) if d > day)
    src = log.drop_duplicates("date", keep="last").set_index("date")["source"]
    states = [(d, state_fn(log, d), src.get(d, "live")) for d in later]
    _write(log[log["date"] < day], path)
    n = record_fn(state, day, source=source)
    for d, s, sc in states:
        record_fn(s, d, source=sc)
    return n


def _fund_state(log: pd.DataFrame, day: str) -> pd.DataFrame:
    return log[log["date"] <= day].drop_duplicates("ticker", keep="last").drop(columns=["date", "source"])


def recover_missing(today: str | None = None, verbose: bool = True) -> list:
    """Sedute senza fotografia (il registro e' fallito quel giorno ma il giro ha salvato i dati in git): le
    ricostruisce dalla versione in git di quella seduta. Chiamato da record_day a ogni giro."""
    miss = missing_days(today)
    if not miss:
        return []
    from src.rank import factor_ranking as fr
    git_ok = _deepen(verbose)
    rel = lambda p: os.path.relpath(p, ROOT_DIR).replace("\\", "/")
    commit = dict(_by_session(rel(fr.RAW_CACHE)))
    done, lost = [], []
    for d in miss:
        h = commit.get(d)
        raw = _at(h, rel(fr.RAW_CACHE)) if h else None
        if raw is None or not len(raw):
            lost.append(d)
            continue
        later = market_days()
        record_market(raw, d, source="git")
        const = _at(h, rel(fr.CONSTITUENTS), dtype=str)
        if const is not None and len(const):
            _insert_day(MEMBERSHIP, d, const, record_membership, members_on_log, later)
        fund = _at(h, rel(fr.FUNDAMENTALS_CACHE))
        if fund is not None and len(fund):
            _insert_day(FUND_CHANGES, d, _str(fund), record_fundamentals, _fund_state, later)
        record_weights(d, source="git")
        done.append(d)
    if verbose and done:
        print(f"  [STORICO] sedute senza fotografia recuperate da git: {done}", flush=True)
    if lost and git_ok:
        # PERSE (nessuna versione in git di quella seduta): segnate una volta in lost_sessions.csv, cosi' l'avviso
        # arriva la sera in cui si scoprono e non tutte le sere (come ranking_gaps.csv)
        print(f"  [WARN] sedute senza fotografia NON recuperabili (nessuna versione in git): {lost}", flush=True)
        old = _read(LOST)
        new = pd.DataFrame({"date": lost, "found_on": today or session_day(),
                            "note": "no git version of that session: input snapshot lost"})
        _write(pd.concat([old, new], ignore_index=True) if old is not None else new, LOST)
    if git_ok:
        note("recovery")
    return done


def record_day(day: str | None = None, const: pd.DataFrame | None = None, raw: pd.DataFrame | None = None,
               fund: pd.DataFrame | None = None, verbose: bool = True) -> dict:
    """Fotografia degli ingressi della seduta `day` (rilanciare la stessa seduta sostituisce). Prima recupera
    da git le sedute rimaste senza fotografia."""
    from src.rank import factor_ranking as fr
    day = day or session_day()
    try:
        recover_missing(today=day, verbose=verbose)
    except Exception as e:
        print(f"  [WARN] recupero delle sedute senza fotografia non riuscito ({e})", flush=True)
        note("recovery", e, day)
    try:
        const = pd.read_csv(fr.CONSTITUENTS, dtype=str) if const is None else const
        raw = pd.read_csv(fr.RAW_CACHE) if raw is None else raw
        fund = (pd.read_csv(fr.FUNDAMENTALS_CACHE) if os.path.exists(fr.FUNDAMENTALS_CACHE) else None) \
            if fund is None else fund
        n = {"membership": record_membership(const, day), "market": record_market(raw, day),
             "fundamentals": record_fundamentals(fund, day) if fund is not None else 0,
             "politicians": record_weights(day)}
    except Exception as e:
        note("snapshot", e, day)
        raise
    note("snapshot")
    if verbose:
        print(f"  [STORICO] ingressi del {day} in data/history/: {n['market']} titoli di mercato, "
              f"{n['membership']} eventi di composizione, {n['fundamentals']} fondamentali cambiati, "
              f"{n['politicians']} politici ammessi", flush=True)
    return n


def inputs_on(day) -> dict:
    """Ingressi del ranking della seduta `day`: {const, raw, fund, weights} (None dove il registro non c'e').
    Per rifare il ranking: factor_ranking.rank(const + colonna ticker, raw, fund, asof=day)."""
    const = members_on(day)
    if const is not None:
        const["ticker"] = const["Symbol"].str.replace(".", "-", regex=False)
        for c in ("CIK",):
            const[c] = pd.to_numeric(const[c], errors="coerce")
    return {"const": const, "raw": market_on(day), "fund": fundamentals_on(day), "weights": weights_on(day)}


def recorded(day) -> dict:
    """Cosa c'e' nel registro per la seduta `day` (per i sanity check)."""
    day = pd.Timestamp(day).strftime("%Y-%m-%d")
    m, c = market_on(day), members_on(day)
    w = pd.read_csv(POL_WEIGHTS, dtype={"date": str}) if os.path.exists(POL_WEIGHTS) else None
    return {"market": 0 if m is None else len(m), "members": 0 if c is None else len(c),
            "weights": bool(w is not None and (w["date"] == day).any())}


# ── ricostruzione dalle versioni in git (04/12) ───────────────────────────────

def _git(*args) -> bytes:
    return subprocess.run(["git", *args], capture_output=True, cwd=ROOT_DIR).stdout


def _versions(rel: str) -> list:
    """[(commit, data commit)] dal piu' vecchio."""
    out = _git("log", "--reverse", "--format=%H %cs", "--", rel).decode().split("\n")
    return [tuple(x.split()) for x in out if x.strip()]


def _at(commit: str, rel: str, **kw) -> pd.DataFrame | None:
    b = _git("show", f"{commit}:{rel}")
    if not b:
        return None
    try:
        return pd.read_csv(io.BytesIO(b), low_memory=False, **kw)
    except Exception:
        return None


_SESS = {}


def _session_of(commit: str, fallback: str) -> str:
    """Seduta di un commit = ultima data dello storico del ranking in quel commit (le righe sono ordinate per
    data); senza storico, `fallback`."""
    if commit not in _SESS:
        b = _git("show", f"{commit}:data/ranking_history.csv")
        last = b.rstrip().rsplit(b"\n", 1)[-1].decode(errors="ignore").split(",")[0] if b else ""
        _SESS[commit] = last if len(last) == 10 and last[4] == "-" else fallback
    return _SESS[commit]


def _by_session(rel: str) -> list:
    """[(seduta, commit)] con l'ULTIMO commit di ogni seduta (lo stato finale di quel giorno)."""
    best = {}
    for h, d in _versions(rel):
        best[_session_of(h, d)] = h
    return sorted(best.items())


def backfill(verbose: bool = True) -> dict:
    """Riempie il registro con le versioni in git delle sedute PRIMA del registro dal vivo. Le sedute gia'
    registrate dal vivo non vengono toccate."""
    from src.rank import factor_ranking as fr
    from src.rank import ranking_history
    os.makedirs(DIR, exist_ok=True)
    live_market = set()
    for f in os.listdir(DIR):
        if f.startswith("market_"):
            m = pd.read_csv(os.path.join(DIR, f), dtype=str, usecols=["date", "source"])
            live_market |= set(m.loc[m["source"] == "live", "date"])
    rel = lambda p: os.path.relpath(p, ROOT_DIR).replace("\\", "/")
    stats = {}
    # composizione e fondamentali sono registri di CAMBIAMENTI: si ricostruiscono per intero in ordine
    # (git, poi lo stato attuale come seduta corrente); le righe live vengono riaccodate se piu' recenti
    for name, path, fn, src_file, read in (
            ("membership", MEMBERSHIP, record_membership, fr.CONSTITUENTS, lambda c, r: _at(c, r, dtype=str)),
            ("fundamentals", FUND_CHANGES, record_fundamentals, fr.FUNDAMENTALS_CACHE, lambda c, r: _at(c, r))):
        live = _read(path)
        live = live[live["source"] == "live"] if live is not None else None
        if os.path.exists(path):
            os.remove(path)
        n = 0
        for day, h in _by_session(rel(src_file)):
            if live is not None and len(live) and day >= live["date"].min():
                break
            df = read(h, rel(src_file))
            if df is not None and len(df):
                n += fn(df, day, source="git")
        if live is not None and len(live):
            cur = _read(path)
            _write(pd.concat([cur, live], ignore_index=True) if cur is not None else live, path)
        stats[name] = n
        if verbose:
            print(f"  {name}: {n} righe da git", flush=True)
    # mercato: una fotografia per seduta
    n = 0
    for day, h in _by_session(rel(fr.RAW_CACHE)):
        if day in live_market:
            continue
        df = _at(h, rel(fr.RAW_CACHE))
        if df is not None and len(df):
            n += record_market(df, day, source="git")
    stats["market"] = n
    if verbose:
        print(f"  market: {n} righe da git", flush=True)
    # pesi dei politici: ricalcolati A QUELLA DATA (solo depositi e prezzi fino a quel giorno)
    have = set(pd.read_csv(POL_WEIGHTS, dtype={"date": str})["date"]) if os.path.exists(POL_WEIGHTS) else set()
    days = sorted(ranking_history.load()["date"].dt.strftime("%Y-%m-%d").unique())
    n = 0
    for d in days:
        if d not in have:
            n += record_weights(d, source="git")
    stats["politicians"] = n
    if verbose:
        print(f"  politicians: {n} pesi su {len(days)} sedute", flush=True)
    # date dei risultati
    n = 0
    for day, h in _by_session("data/earnings_dates.csv"):
        df = _at(h, "data/earnings_dates.csv")
        if df is not None and len(df):
            n += log_earnings(df, seen_on=day, source="git")
    stats["earnings"] = n
    # prezzi riscritti tra una versione e la successiva
    for src_rel, name in (("data/prices_daily.csv", "prices_daily"), ("data/etf_prices.csv", "etf_prices")):
        prev, n = None, 0
        for h, d in _versions(src_rel):
            b = _git("show", f"{h}:{src_rel}")
            if not b:
                continue
            cur = pd.read_csv(io.BytesIO(b), index_col=0, parse_dates=True)
            if prev is not None:
                r = revisions(name, prev, cur, found_on=_session_of(h, d))
                if len(r):
                    old = _read(REVISIONS)
                    _write(pd.concat([old, r], ignore_index=True) if old is not None else r, REVISIONS)
                    n += len(r)
            prev = cur
        stats[name] = n
        if verbose:
            print(f"  {name}: {n} tratti riscritti", flush=True)
    return stats


def _stato():
    if not os.path.isdir(DIR):
        print("Registro vuoto (data/history/ non esiste).")
        return
    for f in sorted(os.listdir(DIR)):
        p = os.path.join(DIR, f)
        d = pd.read_csv(p, dtype=str)
        dc = "date" if "date" in d.columns else ("found_on" if "found_on" in d.columns else "seen_on")
        print(f"  {f:28} {len(d):>7} righe  {d[dc].min()} -> {d[dc].max()}  {os.path.getsize(p)/1024:,.0f} KB")


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--backfill", action="store_true")
    a = ap.parse_args()
    if a.backfill:
        print(backfill())
    _stato()
