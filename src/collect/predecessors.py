"""
predecessors.py — BILANCI DEL CODICE EDGAR PRECEDENTE (17/12/2026).

Perche': quando una societa' si riorganizza sotto una nuova capogruppo (cambio di sede legale, holding sopra la
vecchia societa') EDGAR le da' un CIK NUOVO e il suo companyfacts parte da li': BLK dal 2024 (holding dopo GIP),
XOM nel 2026, BG nel 2023. Coi soli bilanci del codice nuovo i criteri del business vedono 1-4 anni e restano senza
giudizio. I bilanci di prima sono sotto il codice vecchio.

Come:
  1. storico dei codici per ticker (data/history/cik_history.csv): seme dalle versioni passate della lista S&P 500 di
     Wikipedia (2015-2024), poi a ogni giro la composizione attuale; un ticker con due codici e' un candidato.
  2. lo stesso ticker non basta (SNDK = la vecchia SanDisk, IR = l'attuale Trane, KHC = Kraft Foods Group): si
     uniscono i codici solo se gli utili dei periodi in comune (anni o trimestri) COINCIDONO (entro il 2%) fra i bilanci del
     codice vecchio e i confronti del nuovo. Esito in data/fundamentals_pit/predecessors.csv (non si riscarica).
  3. del codice vecchio si tengono i depositi fatti PRIMA del primo deposito del nuovo (dopo, la vecchia societa'
     a volte continua a depositare come controllata con numeri suoi): data/fundamentals_pit/pred/<TICKER>.csv.gz,
     letto da fundamentals_pit.load() insieme al file del titolo (a parita' di periodo vince il deposito piu' recente).

  python -m src.collect.predecessors            # solo i candidati nuovi
  python -m src.collect.predecessors --recheck  # anche quelli gia' esaminati
"""
import argparse
import datetime as dt
import json
import os
import time

import pandas as pd

from src.paths import data
from src.collect import fundamentals_pit as FP

HIST = data("history/cik_history.csv")
DONE = os.path.join(FP.OUT, "predecessors.csv")
TOL = 0.02          # scarto massimo sugli utili dei periodi in comune
NI = ["NetIncomeLoss", "ProfitLoss", "NetIncomeLossAvailableToCommonStockholdersBasic"]


def _tk(s) -> str:
    return str(s).strip().replace(".", "-")


def update_history(today: str = None) -> pd.DataFrame:
    """Aggiunge allo storico le coppie (ticker, codice) nuove della composizione attuale. Il file si riscrive solo
    se c'e' una coppia nuova (last_seen non si aggiorna ogni giorno: cambierebbe il file a ogni giro)."""
    from src.collect import refresh_fundamentals as rf
    today = today or dt.date.today().isoformat()
    h = pd.read_csv(HIST, dtype={"cik": int}) if os.path.exists(HIST) else \
        pd.DataFrame(columns=["ticker", "cik", "first_seen", "last_seen", "source"])
    cur = pd.read_csv(rf.CONSTITUENTS)[["Symbol", "CIK"]].dropna()
    have, n0 = set(zip(h["ticker"], h["cik"].astype(int))), len(h)
    for sym, cik in zip(cur["Symbol"], cur["CIK"].astype(int)):
        if (_tk(sym), cik) not in have:
            h.loc[len(h)] = [_tk(sym), cik, today, today, "constituents"]
    if len(h) > n0:
        h = h.sort_values(["ticker", "first_seen", "cik"]).reset_index(drop=True)
        h.to_csv(HIST, index=False)
    return h


def _period_ni(d: pd.DataFrame) -> pd.Series:
    """Utile per periodo (inizio, fine) di almeno un trimestre, primo tag di NI che c'e': anche i trimestri, perche'
    il codice nuovo a volte ha solo 10-Q (XOM: due trimestrali del 2026 coi confronti del 2025)."""
    a = d[d["tag"].isin(NI) & d["start"].notna() & (d["unit"] == "USD")].copy()
    if not len(a):
        return pd.Series(dtype=float)
    dur = (pd.to_datetime(a["end"]) - pd.to_datetime(a["start"])).dt.days
    a = a[dur >= 80].sort_values("filed")
    a["p"] = list(zip(a["start"].astype(str), a["end"].astype(str)))
    out = pd.Series(dtype=float)
    for t in NI:                                   # stesso ordine di preferenza per i due codici
        out = out.combine_first(a[a["tag"] == t].groupby("p")["val"].last())
    return out


def check(tk: str, old: int, new: int) -> dict:
    """Scarica il codice vecchio, confronta gli utili dei periodi in comune, salva i depositi validi."""
    from src.collect import refresh_fundamentals as rf
    p = FP._path(tk)                               # solo il codice nuovo (load() unirebbe il predecessore gia' salvato)
    cur = pd.read_csv(p, dtype=FP.DTYPES) if os.path.exists(p) else pd.DataFrame(columns=FP.COLS)
    res = {"ticker": tk, "old_cik": old, "new_cik": new, "first_new_filed": None, "common": 0, "max_gap": None,
           "ok": False, "rows": 0, "checked": dt.date.today().isoformat(), "note": ""}
    if not len(cur):
        res["note"] = "archivio del titolo vuoto"
        return res
    first = str(cur["filed"].min())
    res["first_new_filed"] = first
    try:
        facts = json.loads(rf._get(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{old:010d}.json"))
    except Exception as e:
        res["note"] = f"codice vecchio non scaricato: {str(e)[:60]}"
        return res
    od = FP.extract(tk, facts)
    od = od[od["filed"].astype(str) < first] if len(od) else od
    if not len(od):
        res["note"] = "nessun deposito del codice vecchio prima del nuovo"
        return res
    a, b = _period_ni(od), _period_ni(cur)
    common = a.index.intersection(b.index)
    res["common"] = len(common)
    if not len(common):
        res["note"] = "nessun periodo in comune: non si puo' verificare che sia la stessa societa'"
        return res
    gap = max(abs(a[f] - b[f]) / max(abs(b[f]), 1.0) for f in common)
    res["max_gap"] = round(float(gap), 4)
    if gap > TOL:
        res["note"] = "utili dei periodi in comune diversi: societa' diversa o perimetro diverso"
        return res
    os.makedirs(os.path.join(FP.OUT, "pred"), exist_ok=True)
    od = od[FP.COLS].sort_values(["tag", "unit", "end", "start", "filed", "accn"], na_position="first")
    od.to_csv(FP.pred_path(tk), index=False, compression={"method": "gzip", "mtime": 0})
    res.update(ok=True, rows=len(od), note=f"esercizi dal {od['end'].min()[:4]}")
    return res


def run(recheck: bool = False) -> pd.DataFrame:
    h = update_history()
    from src.collect import refresh_fundamentals as rf
    cur = pd.read_csv(rf.CONSTITUENTS)[["Symbol", "CIK"]].dropna()
    now = {_tk(s): int(c) for s, c in zip(cur["Symbol"], cur["CIK"])}
    done = pd.read_csv(DONE) if os.path.exists(DONE) else pd.DataFrame()
    seen = set() if recheck or not len(done) else set(zip(done["ticker"], done["old_cik"], done["new_cik"]))
    out = []
    for tk, new in sorted(now.items()):
        for old in sorted(set(h.loc[h["ticker"] == tk, "cik"].astype(int)) - {new}):
            if (tk, old, new) in seen:
                continue
            r = check(tk, old, new)
            print(f"  {tk}: {old} -> {new} {'UNITI' if r['ok'] else 'no'} (periodi in comune {r['common']}, "
                  f"scarto {r['max_gap']}) {r['note']}", flush=True)
            out.append(r)
            time.sleep(0.15)
    if out:
        new_rows = pd.DataFrame(out)
        if len(done):
            key = set(zip(new_rows["ticker"], new_rows["old_cik"], new_rows["new_cik"]))
            done = done[[k not in key for k in zip(done["ticker"], done["old_cik"], done["new_cik"])]]
        done = pd.concat([done, new_rows], ignore_index=True).sort_values(["ticker", "old_cik"])
        done.to_csv(DONE, index=False)
    print(f"predecessori: {len(out)} candidati esaminati, uniti in totale "
          f"{int(done['ok'].sum()) if len(done) else 0}")
    return done


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--recheck", action="store_true")
    run(ap.parse_args().recheck)
