"""
sector_rebound_portfolio.py — Portafoglio SECTOR REBOUND UPSIDE (event-driven, forward test).

Usa il segnale di ETF REBOUND (ETF di settore in ipervenduto) per scegliere QUANDO, e i titoli del settore con piu'
spazio al target degli analisti per scegliere COSA: i PER_SECTOR titoli con l'UPSIDE piu' alto.

  SEGNALE:  alla chiusura della seduta d l'ETF di settore ha RSI14 < 30 oppure prezzo < media 20 - 2.5 dev.st.
            (stesse regole di etf_rebound_portfolio) e quel settore non ha gia' un giro aperto.
  SCELTA:   fra i titoli di quel settore nel ranking del giorno del segnale (ranking_history), i PER_SECTOR=3 con
            upside_p piu' alto (12/11, scelto dall'utente; l'alternativa era il beta verso l'ETF). Al massimo
            MAX_POS=15 posizioni in tutto: se un crollo accende molti settori insieme, entrano prima quelli con
            l'RSI14 piu' basso.
  ESECUZIONE: acquisto all'open della seduta dopo il segnale, EUR2000 per titolo.
  USCITA:   tutti i titoli del giro escono insieme, all'open della seduta dopo che l'RSI14 dell'ETF e' tornato > 50
            oppure dopo 21 sedute dall'ingresso.
  CASH:     le vendite parcheggiano il ricavato in un cuscinetto che paga i nuovi ingressi.

Prove (12/11): forward test 2/9-11/11 coi fattori veri, 8 finestre di ETF REBOUND: i 5 con UPSIDE piu' alto +4.8% per
operazione sulla media del settore (meglio in 7 casi su 8), value +1.9%, score +1.0%, lowrisk -1.6%. Come portafoglio
dal 1/9: upside REAL +16.2%, beta +7.3%. CAVEAT: l'upside non ha storico (il ranking parte a settembre) -> nessuna
verifica sui 6 anni. Sui 6 anni (prezzi) era verificato il BETA verso l'ETF: +4.03% per operazione contro +2.42%
dell'ETF, ma con bias di sopravvivenza a favore. Upside e beta si sovrappongono: i titoli con molto spazio al target
sono spesso quelli scesi di piu'.

Forward test dal 2026-09-01, formato stato identico agli altri, idempotente.

Uso:  python -m src.portfolio.sector_rebound_portfolio
"""
import json

import pandas as pd

from src.paths import data
from src.rank import price_cache
from src.portfolio.perf import real_pct, cand_hist
from src.portfolio.sector_etf_portfolio import ETF_SECTOR, SECTOR_ETFS
from src.portfolio.etf_rebound_portfolio import indicators, RSI_IN, Z_IN, RSI_OUT, MAX_HOLD

PID = "sectorrebound"
BENCHMARK = "SPY"
START = "2026-09-01"
POSITION_EUR = 2000.0
CAPITAL0 = 10000.0
PER_SECTOR = 3
MAX_POS = 15
CAND_PER_SECTOR = 5     # CANDIDATI AD ENTRARE (29/12, pagina STOCKS ?pf=sectorrebound): per ogni settore i 5 titoli con
                        # l'upside piu' alto, settori dal piu' vicino all'ipervenduto (RSI14 piu' basso). IN = i 3 che
                        # si comprerebbero all'open di domani (settore gia' in ipervenduto e senza un giro aperto).
NEAR_RSI, NEAR_Z = 40, -2.0   # "vicino" alla soglia: RSI14 < 40 o z < -2 (soglia vera: RSI14 < 30 o z < -2.5)


def _sector_members(cache) -> dict:
    """{settore: [ticker attuali dell'S&P con prezzo nel cache]}."""
    con = pd.read_csv(data("sp500_constituents.csv"))
    out = {}
    for sym, sec in zip(con["Symbol"], con["GICS Sector"]):
        t = sym.replace(".", "-")
        if t in cache.columns:
            out.setdefault(sec, []).append(t)
    return out


def build_state(pick_col: str = "upside_p", allow=None, start: str = START) -> dict:
    """pick_col: fattore del ranking che sceglie i titoli del settore (il piu' alto vince). upside_p = SECTOR REBOUND
    UPSIDE (questo modulo); lowrisk_p = SECTOR REBOUND DEF (sector_rebound_defensive_portfolio).
    allow(signal_date, ticker) -> bool (24/12, SECTOR REBOUND CLAUDE): i giri restano quelli del motore (stessi
    candidati, stessa uscita), ma si comprano solo i titoli ammessi; i non ammessi tengono il loro posto nel giro.
    Il limite di MAX_POS conta solo le posizioni comprate: con un filtro i giri possono divergere solo se il motore
    pieno arrivasse a 15 posizioni. start: prima seduta simulata."""
    cache = price_cache.load()
    missing = [t for t in SECTOR_ETFS if t not in cache.columns]
    if missing:
        raise RuntimeError(f"ETF di settore mancanti nel price cache: {missing} (vedi factor_ranking BENCHMARKS)")
    sedute = list(cache.index)
    date_idx = {d.strftime("%Y-%m-%d"): i for i, d in enumerate(sedute)}
    bser = price_cache.series(cache, BENCHMARK)
    rsi, z = indicators(cache)
    members = _sector_members(cache)
    rh = pd.read_csv(data("ranking_history.csv"))
    rh["date"] = pd.to_datetime(rh["date"]).dt.strftime("%Y-%m-%d")
    UP = {d: dict(zip(g["ticker"], g[pick_col])) for d, g in rh.groupby("date")}
    rank_dates = sorted(UP)
    date = [d.strftime("%Y-%m-%d") for d in sedute if d.strftime("%Y-%m-%d") >= start]

    def px(tk, i):
        v = cache[tk].iat[i]
        return float(v) if pd.notna(v) else None

    def signal_in(etf, i):
        r, zz = rsi[etf].iat[i], z[etf].iat[i]
        return (pd.notna(r) and r < RSI_IN) or (pd.notna(zz) and zz < Z_IN)

    def pick(etf, i, n=PER_SECTOR):
        """gli n (PER_SECTOR) titoli del settore con pick_col piu' alto nel ranking piu' recente <= alla seduta i."""
        d = sedute[i].strftime("%Y-%m-%d")
        rd = [x for x in rank_dates if x <= d]
        if not rd:
            return []
        u = UP[rd[-1]]
        tks = [t for t in members.get(ETF_SECTOR[etf], []) if pd.notna(u.get(t)) and pd.notna(cache[t].iat[i])]
        return sorted(tks, key=lambda t: -u[t])[:n]

    # prima passata: decisioni (giri per settore) -> so quali open servono
    def simulate(opens):
        positions, episodes, history = {}, {}, []      # episodes: {etf: {"entry_i": i, "tickers": [...]}}
        rounds = []                                    # giri: segnale, ingresso, candidati, comprati, uscita
        realized_cum, cash = 0.0, 0.0
        pend_entry, pend_exit = {}, set()              # pend_entry: {etf: [ticker]} ; pend_exit: {etf}
        need = set()
        for k, d in enumerate(date):
            i = date_idx[d]
            flow = 0.0
            for etf in sorted(pend_exit):
                if etf in episodes and episodes[etf].get("round") is not None:
                    rounds[episodes[etf]["round"]]["exit"] = d
                for tk in episodes.get(etf, {}).get("tickers", []):
                    if tk in positions:
                        p = opens(tk, i) if opens else None
                        need.add((tk, d))
                        p = p or px(tk, i)
                        if p:
                            val = positions[tk]["shares"] * p
                            cash += val
                            realized_cum += val - POSITION_EUR
                        del positions[tk]
                episodes.pop(etf, None)
            sig_d = date[k - 1] if k else None
            for etf, tks in sorted(pend_entry.items()):
                bought, skipped = [], []
                for tk in tks:
                    if tk in positions or len(positions) >= MAX_POS:
                        continue
                    if allow is not None and not allow(sig_d, tk):
                        skipped.append(tk)
                        continue
                    need.add((tk, d))
                    p = (opens(tk, i) if opens else None) or px(tk, i)
                    if p:
                        positions[tk] = {"shares": POSITION_EUR / p, "buy_price": p, "buy_date": d, "via": etf}
                        coperto = min(cash, POSITION_EUR)
                        cash -= coperto
                        flow += POSITION_EUR - coperto
                        bought.append(tk)
                if bought or skipped:
                    rounds.append({"etf": etf, "signal": sig_d, "entry": d, "candidates": bought + skipped,
                                   "bought": bought, "exit": None})
                    episodes[etf] = {"entry_i": i, "tickers": bought + skipped, "round": len(rounds) - 1}
            # decisioni a chiusura
            pend_exit = {etf for etf, ep in episodes.items()
                         if (pd.notna(rsi[etf].iat[i]) and rsi[etf].iat[i] > RSI_OUT) or i - ep["entry_i"] >= MAX_HOLD}
            free = MAX_POS - (len(positions) - sum(len(episodes[e]["tickers"]) for e in pend_exit))
            cand = sorted([etf for etf in SECTOR_ETFS if etf not in episodes and signal_in(etf, i)],
                          key=lambda e: rsi[e].iat[i])   # prima i piu' ipervenduti
            pend_entry = {}
            for etf in cand:
                if free <= 0:
                    break
                tks = [t for t in pick(etf, i) if t not in positions][:free]
                if tks:
                    pend_entry[etf] = tks
                    free -= len(tks)
            holds, val = [], cash
            for tk, pos in positions.items():
                p = px(tk, i) or pos["buy_price"]
                val += pos["shares"] * p
                holds.append({"ticker": tk, "shares": round(pos["shares"], 6), "price": round(p, 4),
                              "buy_price": round(pos["buy_price"], 4)})
            bp = bser[bser.index <= sedute[i]]
            bp = float(bp.iloc[-1]) if len(bp) else None
            point = {"date": d, "value": round(val, 2), "invested": round(POSITION_EUR * len(positions), 2),
                     "realized": round(realized_cum, 2), "cash": round(cash, 2),
                     "holdings": sorted(holds, key=lambda x: -x["shares"] * x["price"]),
                     "bench": round(bp, 4) if bp else None, "bench_ticker": BENCHMARK}
            if flow:
                point["flow"] = round(flow, 2)
            history.append(point)
        return positions, episodes, history, cash, need, rounds

    _, _, _, _, need, _ = simulate(None)
    ops = price_cache.ensure_opens(sorted(need)) if need else price_cache.load_opens()
    positions, episodes, history, cash, _, rounds = simulate(
        lambda tk, i: price_cache.open_price(ops, tk, sedute[i].strftime("%Y-%m-%d")))

    last = len(sedute) - 1
    cand = {}
    if pick_col == "upside_p" and allow is None:
        def cands(i, open_eps):
            d = sedute[i].strftime("%Y-%m-%d")
            items, notes = [], {}
            for etf in sorted(SECTOR_ETFS, key=lambda e: (rsi[e].iat[i] if pd.notna(rsi[e].iat[i]) else 999)):
                sec, r, zz = ETF_SECTOR[etf], rsi[etf].iat[i], z[etf].iat[i]
                sig = signal_in(etf, i)
                near = (pd.notna(r) and r < NEAR_RSI) or (pd.notna(zz) and zz < NEAR_Z)
                held = etf in open_eps
                notes[sec] = {"etf": etf, "rsi": round(float(r), 1) if pd.notna(r) else None,
                              "z": round(float(zz), 2) if pd.notna(zz) else None,
                              "state": "held" if held else "oversold" if sig else "near" if near else ""}
                for k, tk in enumerate(pick(etf, i, CAND_PER_SECTOR)):
                    items.append({"t": tk, "zone": "in" if sig and not held and k < PER_SECTOR else "", "grp": sec})
            return {"date": d, "entry": PER_SECTOR, "keep": None, "event": True, "items": items, "notes": notes}
        for k, d in enumerate(date):
            i = date_idx[d]
            # settori con un giro aperto quel giorno (comprati e non ancora usciti): non danno un nuovo segnale
            open_eps = {r["etf"] for r in rounds if r["entry"] <= d and (r["exit"] is None or r["exit"] > d)}
            cand[d] = cands(i, open_eps)
    pos_out = {tk: {"shares": p["shares"], "buy_price": p["buy_price"], "buy_date": p["buy_date"], "via": p["via"],
                    "last_price": px(tk, last) or p["buy_price"]} for tk, p in positions.items()}
    return {"capital0": CAPITAL0, "cash": round(cash, 2), "positions": pos_out, "history": history,
            "_last_val": history[-1]["value"] if history else 0.0, "last_rebalance": None, "rounds": rounds,
            "candidates": cand[date[-1]] if cand else None, "cand_hist": cand_hist(cand) if cand else None,
            "episodes": {e: {"since": sedute[ep["entry_i"]].strftime("%Y-%m-%d"), "tickers": ep["tickers"]}
                         for e, ep in episodes.items()}}


def main():
    st = build_state()
    with open(data(f"portfolio_state_{PID}.json"), "w") as f:
        json.dump(st, f, indent=2)
    print(f"[{PID}] ricostruito: {len(st['history'])} sedute, posizioni {sorted(st['positions'])}, "
          f"giri aperti {st['episodes']}, rendimento {real_pct(st) or 0.0:+.2f}% (REAL)")


if __name__ == "__main__":
    main()
