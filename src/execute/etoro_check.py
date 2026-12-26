"""
etoro_check.py — Controllo del conto DEMO eToro contro i portafogli del sito (24/12/2026). SOLO LETTURA: nessun
ordine, nessuna scrittura nei dati (le aperture ufficiali vengono dal cache, senza scaricare quelle mancanti).

Due controlli:
  1. ALLINEAMENTO: posizioni aperte su eToro = registro (data/etoro_ledger.json) = titoli tenuti dal sito
     (portfolio_state_<pid>.json) per ogni portafoglio di data/etoro_config.json.
  2. OPERAZIONI: ogni operazione eToro (chiusa dallo storico /trade/history, aperta da /pnl) contro l'operazione del
     sito sullo stesso titolo, ricostruita dalla storia giornaliera del portafoglio (spezzoni continui di detenzione):
       - slip_in / slip_out: prezzo eToro contro l'APERTURA ufficiale dello stesso giorno (eToro compra 10-15 minuti
         dopo l'apertura, il sito all'apertura);
       - classe:  ALLINEATA  stesso giorno d'ingresso del sito
                  AVVIO      il sito era gia' dentro prima del primo giorno del demo (01/12): eToro compra dopo
                  RITARDO    eToro entra dopo il sito per un giro mancato (es. 16/12: giro notturno fallito)
                  FUORI      il sito oggi non ha mai tenuto il titolo in quel periodo (storico ricalcolato dopo
                             l'acquisto, es. CONTRARIAN O e TROW dopo la correzione dei fondamentali del 04/12)
     e la sintesi per portafoglio e per classe (rendimento eToro, sito, differenza).

Il portafoglio di una posizione CHIUSA si ricava dalle versioni passate del registro nel git (eToro non lo sa: lo
stesso titolo puo' stare in due portafogli, es. OKE in CONTRARIAN e SECTOR REBOUND DEF).

Uso:  python -m src.execute.etoro_check            # allineamento + operazioni + sintesi
      python -m src.execute.etoro_check --since 2026-12-10
"""
import argparse
import json
import subprocess

import pandas as pd

from src.execute import etoro_demo as E
from src.paths import data, ROOT_DIR
from src.rank import price_cache

START = "2026-12-01"          # primo giorno del conto demo


def ledger_history() -> dict:
    """{positionId o 'o'+orderId: (pid, ticker)} da tutte le versioni del registro nel git + quella su disco."""
    out = {}

    def add(led):
        for pid, book in led.items():
            for tk, e in book.items():
                if e.get("positionId"):
                    out[str(e["positionId"])] = (pid, tk)
                if e.get("orderId"):
                    out["o" + str(e["orderId"])] = (pid, tk)
    try:
        revs = subprocess.run(["git", "log", "--format=%h", "--", "data/etoro_ledger.json"], cwd=ROOT_DIR,
                              capture_output=True, text=True, check=True).stdout.split()
    except Exception:
        revs = []
    for r in reversed(revs):
        try:
            add(json.loads(subprocess.run(["git", "show", f"{r}:data/etoro_ledger.json"], cwd=ROOT_DIR,
                                          capture_output=True, text=True, check=True).stdout))
        except Exception:
            pass
    try:
        add(json.load(open(E.LEDGER, encoding="utf-8")))
    except FileNotFoundError:
        pass
    return out


def site_spans(history: list) -> dict:
    """{ticker: [{'in': data, 'buy': prezzo, 'out': data o None}]} dalla storia giornaliera di un portafoglio:
    'in' = prima seduta con il titolo tra le holdings, 'out' = prima seduta senza (vendita all'apertura)."""
    spans, prev = {}, {}
    for pt in history:
        cur = {h["ticker"]: h for h in pt.get("holdings", [])}
        for tk in cur:
            if tk not in prev:
                spans.setdefault(tk, []).append({"in": pt["date"], "buy": cur[tk].get("buy_price"), "out": None})
        for tk in prev:
            if tk not in cur:
                spans[tk][-1]["out"] = pt["date"]
        prev = cur
    return spans


def match_span(spans: list, d_in: str):
    """Lo spezzone del sito che copre l'ingresso eToro del giorno d_in (aperto prima o quel giorno, chiuso dopo)."""
    ok = [s for s in spans if s["in"] <= d_in and (s["out"] is None or s["out"] > d_in)]
    return ok[-1] if ok else None


def classify(d_in: str, span, start: str = START) -> str:
    if span is None:
        return "FUORI"
    if span["in"] == d_in:
        return "ALLINEATA"
    if span["in"] < start:
        return "AVVIO"
    return "RITARDO"


def _open(opens, tk, d):
    return price_cache._open_lookup(opens, tk, d) if d else None


def etoro_trades(since: str) -> list:
    """Operazioni del demo: chiuse (storico) + aperte (pnl), con portafoglio e ticker."""
    inst = json.load(open(E.INSTR, encoding="utf-8"))
    tk_of = {v: k for k, v in inst.items()}
    who = ledger_history()
    st, hist = E._call("GET", "/api/v1/trading/info/demo/trade/history", query={"minDate": since})
    if st != 200:
        raise RuntimeError(f"storico demo non letto (HTTP {st})")
    st, pnl = E._call("GET", "/api/v1/trading/info/demo/pnl")
    if st != 200:
        raise RuntimeError(f"portafoglio demo non letto (HTTP {st})")
    out = []
    for h in hist:
        pid, tk = who.get(str(h["positionId"]), who.get("o" + str(h.get("orderId")), (None, tk_of.get(h["instrumentId"]))))
        out.append({"pid": pid, "tk": tk, "positionId": h["positionId"], "d_in": h["openTimestamp"][:10],
                    "d_out": h["closeTimestamp"][:10], "open_rate": h["openRate"], "close_rate": h["closeRate"],
                    "amount": h.get("investment") or h.get("initialInvestment"), "net": h.get("netProfit"),
                    "fees": h.get("fees") or 0.0})
    for p in (pnl.get("clientPortfolio") or {}).get("positions") or []:
        pid, tk = who.get(str(p["positionID"]), who.get("o" + str(p.get("orderID")), (None, tk_of.get(p["instrumentID"]))))
        u = p.get("unrealizedPnL") or {}
        out.append({"pid": pid, "tk": tk, "positionId": p["positionID"], "d_in": p["openDateTime"][:10], "d_out": None,
                    "open_rate": p["openRate"], "close_rate": u.get("closeRate"), "amount": p.get("amount"),
                    "net": (u.get("pnL") or 0.0) - (p.get("totalExternalFees") or 0.0),
                    "fees": p.get("totalExternalFees") or 0.0})
    return out


def compare(trades: list, pids: list) -> pd.DataFrame:
    """Ogni operazione eToro accanto a quella del sito sullo stesso titolo e periodo."""
    opens, cache = price_cache.load_opens(), price_cache.load()
    spans = {pid: site_spans(json.load(open(data(f"portfolio_state_{pid}.json"), encoding="utf-8"))["history"])
             for pid in pids}
    rows = []
    for t in trades:
        sp = match_span(spans.get(t["pid"], {}).get(t["tk"], []), t["d_in"])
        cls = classify(t["d_in"], sp)
        o_in, o_out = _open(opens, t["tk"], t["d_in"]), _open(opens, t["tk"], t["d_out"])
        site_ret = None
        if sp and sp.get("buy"):
            if sp["out"]:
                sx = _open(opens, t["tk"], sp["out"])
            else:
                s = cache[t["tk"]].dropna() if t["tk"] in cache.columns else pd.Series(dtype=float)
                sx = float(s.iloc[-1]) if len(s) else None
            site_ret = (sx / sp["buy"] - 1) * 100 if sx else None
        rows.append({
            "pid": t["pid"], "tk": t["tk"], "classe": cls, "stato": "aperta" if t["d_out"] is None else "chiusa",
            "eT_in": t["d_in"], "eT_out": t["d_out"] or "-",
            "site_in": sp["in"] if sp else "-", "site_out": (sp["out"] or "aperta") if sp else "-",
            "slip_in": (t["open_rate"] / o_in - 1) * 100 if o_in else None,
            "slip_out": (t["close_rate"] / o_out - 1) * 100 if o_out and t["d_out"] else None,
            "eToro": (t["close_rate"] / t["open_rate"] - 1) * 100 if t["close_rate"] else None,
            "sito": site_ret, "net_usd": t["net"], "fees": t["fees"]})
    df = pd.DataFrame(rows)
    df["diff"] = df["eToro"] - df["sito"]
    return df.sort_values(["pid", "eT_in", "tk"]).reset_index(drop=True)


def alignment(pids: list) -> list:
    """Differenze fra posizioni aperte su eToro, registro e titoli del sito. Lista vuota = allineato."""
    led = json.load(open(E.LEDGER, encoding="utf-8"))
    live = {str(E._g(p, "positionId", "positionID")) for p in E.demo_positions()}
    probs = []
    for pid in pids:
        site = set(json.load(open(data(f"portfolio_state_{pid}.json"), encoding="utf-8")).get("positions", {}))
        book = led.get(pid, {})
        for tk in sorted(site - set(book)):
            probs.append(f"{E._name(pid)} {tk}: nel sito, non nel registro eToro")
        for tk in sorted(set(book) - site):
            probs.append(f"{E._name(pid)} {tk}: nel registro eToro, non piu' nel sito")
        for tk, e in sorted(book.items()):
            if str(e.get("positionId")) not in live:
                probs.append(f"{E._name(pid)} {tk}: nel registro ma la posizione {e.get('positionId')} non e' aperta su eToro")
    mine = {str(e.get("positionId")) for b in led.values() for e in b.values()}
    for p in sorted(live - mine):
        probs.append(f"posizione {p} aperta su eToro ma fuori dal registro")
    return probs


def summary(df: pd.DataFrame, by: list) -> pd.DataFrame:
    return df.groupby(by).agg(n=("tk", "size"), netto_usd=("net_usd", "sum"), eToro=("eToro", "mean"),
                              sito=("sito", "mean"), diff=("diff", "mean"), slip_in=("slip_in", "mean"),
                              slip_out=("slip_out", "mean"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--since", default=START, help="operazioni aperte o chiuse da questa data")
    a = ap.parse_args()
    pids = E.config()["portfolios"]
    pd.set_option("display.width", 250)
    f = lambda v: f"{v:+.2f}"

    probs = alignment(pids)
    print("ALLINEAMENTO:", "ok (eToro = registro = sito)" if not probs else f"{len(probs)} differenze")
    for p in probs:
        print("  !", p)

    df = compare(etoro_trades(a.since), pids)
    df["port"] = df["pid"].map(lambda p: E._name(p) if p else "?")
    print("\nOPERAZIONI (rendimenti in %, slip = prezzo eToro contro l'apertura ufficiale dello stesso giorno)")
    print(df.drop(columns=["pid", "fees"]).to_string(index=False, float_format=f))
    print("\nPER PORTAFOGLIO")
    print(summary(df, ["port"]).to_string(float_format=f))
    print("\nPER CLASSE (ALLINEATA = stesso giorno del sito)")
    print(summary(df, ["classe"]).to_string(float_format=f))
    print(f"\nTOTALE netto ${df['net_usd'].sum():+.2f} su {len(df)} operazioni "
          f"({(df['stato'] == 'aperta').sum()} aperte)")


if __name__ == "__main__":
    main()
