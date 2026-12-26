"""
smart_history.py — DA DOVE VENIVA lo smart money in ogni seduta passata (25/12).

ranking_history.csv tiene solo il TOTALE (smart_bonus): la pagina del titolo, scegliendo un giorno passato, mostrava
"Nessun segnale attivo" anche quando quel giorno il titolo aveva +6 (CVX il 08/10, acquisto di Salazar). Qui, per ogni
seduta dello storico e per i titoli con smart_bonus diverso da 0, si ricostruiscono le componenti con le STESSE regole
di factor_ranking.rank() e i dati noti QUEL giorno (depositi fino a quella data, politici ammessi come erano allora):
  ["c", politici, data deposito del primo, best_tf, extra]   acquisto di politici ammessi ancora attivi
  ["i", netto $M, n. acquisti, ultimo acquisto]               acquisti degli insider >= soglia (91 giorni)
  ["b", importo $M, data annuncio]                             annuncio di buyback (91 giorni)
  ["s", data dello spike]                                      impennata delle vendite allo scoperto

I politici ammessi a una data costano ~1.5 s (congress_stats.compute): il risultato si tiene in
data/history/smart_detail.json e ogni giorno si ricalcolano solo le sedute nuove piu' l'ultima.

Uso:  python -m src.rank.smart_history            # aggiorna l'archivio
      python -m src.rank.smart_history --rebuild  # lo rifa' da zero
"""
import json
import os
import sys

import pandas as pd

from src.paths import data

OUT = data("history/smart_detail.json")
WINDOW = 91                                             # insider e buyback: come SIGNAL_WINDOW del ranking
TF_DAYS = {"1m": 30, "2m": 61, "3m": 91, "6m": 182}      # come factor_ranking.rank()


def _inputs():
    ins = pd.read_csv(data("insider_trades.csv"))
    ins["filed_date"] = pd.to_datetime(ins["filed_date"], errors="coerce")
    ins["value"] = pd.to_numeric(ins["value"], errors="coerce")
    bb = pd.read_csv(data("buyback_history.csv"))
    bb["filed_date"] = pd.to_datetime(bb["filed_date"], errors="coerce")
    cg = pd.read_csv(data("congress_trades.csv"))
    cg = cg[cg["type"] == "P"].copy()
    cg["filed_date"] = pd.to_datetime(cg["filed_date"], errors="coerce")
    return ins, bb, cg.dropna(subset=["filed_date"])


def day_detail(day, tickers, ins, bb, cg) -> dict:
    """{ticker: [componenti]} per i titoli dati, alla seduta 'day' (senza senno di poi)."""
    from src.collect import congress_stats, short_signal
    from src.rank.factor_ranking import INSIDER_BUY_MIN_MUSD
    now = pd.Timestamp(day).normalize()
    cut = now - pd.Timedelta(days=WINDOW)
    tks = set(tickers)
    out = {}

    # POLITICI: ammessi come erano quel giorno, acquisto depositato entro il loro best_tf
    w = congress_stats.filer_weights(asof=now)
    act = {}
    for r in cg[(cg["filed_date"] <= now) & cg["ticker"].isin(tks) & cg["filer"].isin(w)].itertuples():
        if (now - r.filed_date).days <= TF_DAYS.get(w[r.filer]["best_tf"], 30):
            cur = act.setdefault(r.ticker, {})
            if r.filer not in cur or r.filed_date > cur[r.filer]:
                cur[r.filer] = r.filed_date
    for tk, fl in act.items():
        names = sorted(fl, key=lambda f: -w[f]["weight"])
        top = names[0]
        out.setdefault(tk, []).append(["c", "; ".join(names), fl[top].strftime("%Y-%m-%d"), w[top]["best_tf"],
                                       w[top].get("best_alpha")])

    # INSIDER: netto acquisti - vendite degli ultimi 91 giorni >= soglia
    rec = ins[(ins["filed_date"] >= cut) & (ins["filed_date"] <= now) & ins["ticker"].isin(tks) & ins["value"].notna()]
    for tk, g in rec.groupby("ticker"):
        buys = g[g["code"] == "P"]
        net = (buys["value"].sum() - g.loc[g["code"] == "S", "value"].sum()) / 1e6
        if net >= INSIDER_BUY_MIN_MUSD and len(buys):
            out.setdefault(tk, []).append(["i", round(net, 1), int(len(buys)),
                                           buys["filed_date"].max().strftime("%Y-%m-%d")])

    # BUYBACK: l'annuncio piu' grande degli ultimi 91 giorni (come il ranking)
    b = bb[(bb["filed_date"] >= cut) & (bb["filed_date"] <= now) & bb["ticker"].isin(tks)]
    for r in b.sort_values("amount_musd", ascending=False).drop_duplicates("ticker").itertuples():
        out.setdefault(r.ticker, []).append(["b", round(float(r.amount_musd), 1), r.filed_date.strftime("%Y-%m-%d")])

    # SHORT: spike negli ultimi 3 mesi
    sh = short_signal.current_signal(asof=now)
    for r in sh[sh["ticker"].isin(tks)].itertuples():
        out.setdefault(r.ticker, []).append(["s", pd.Timestamp(r.date).strftime("%Y-%m-%d")])
    return out


def update(rebuild: bool = False) -> dict:
    """Aggiorna l'archivio {data: {ticker: [componenti]}} e lo ritorna."""
    from src.rank import ranking_history
    h = ranking_history.load()
    if not len(h):
        return {}
    h = h.copy()
    h["date"] = pd.to_datetime(h["date"]).dt.strftime("%Y-%m-%d")
    h = h[pd.to_numeric(h["smart_bonus"], errors="coerce").fillna(0) != 0]
    arch = {}
    if not rebuild and os.path.exists(OUT):
        with open(OUT) as f:
            arch = json.load(f)
    days = sorted(h["date"].unique())
    todo = [d for d in days if d not in arch] + ([days[-1]] if days and days[-1] in arch else [])
    if todo:
        ins, bb, cg = _inputs()
        for d in todo:
            arch[d] = day_detail(d, h.loc[h["date"] == d, "ticker"], ins, bb, cg)
        os.makedirs(os.path.dirname(OUT), exist_ok=True)
        with open(OUT, "w") as f:
            json.dump(dict(sorted(arch.items())), f, separators=(",", ":"))
    return arch


def by_ticker(arch: dict) -> dict:
    """{ticker: {data: [componenti]}} per i file dei titoli."""
    out = {}
    for d, m in arch.items():
        for tk, items in m.items():
            out.setdefault(tk, {})[d] = items
    return out


if __name__ == "__main__":
    a = update(rebuild="--rebuild" in sys.argv)
    print(f"smart_detail: {len(a)} sedute, {sum(len(m) for m in a.values())} titoli-seduta")
