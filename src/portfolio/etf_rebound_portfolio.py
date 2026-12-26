"""
etf_rebound_portfolio.py — Portafoglio ETF REBOUND (event-driven, forward test).

Compra un ETF SPDR di settore quando e' in IPERVENDUTO forte e lo vende al rimbalzo. Sta in cash per buona parte del
tempo: entra dopo le vendite forti, esce quando la pressione si esaurisce.

  UNIVERSO: gli 11 ETF SPDR di settore + dal 13/11 EFA, EEM, FXI (esteri) e USO (petrolio): la verifica fuori campione
            sulle altre famiglie di ETF ha confermato il rimbalzo su azioni estere (+2.3% oltre il normale per
            operazione, 6 anni su 6) e materie prime (+2.0%, USO +4.5%), non su obbligazioni (+0.2%) e dollaro (~0).
            Gli indici USA (+1.2%) restano fuori: quando SPY e' ipervenduto lo sono quasi sempre anche i settori.
            Backtest con i 15 ETF: 212 operazioni, +2.54% per operazione, 87% positive, +6.35% l'anno sui 30k
            riservati con max DD -3.75% (11 settori: 157 operazioni, +2.31%, +5.86% sui 22k, DD -3.28%).
  ENTRATA:  alla chiusura della seduta d l'ETF (non gia' detenuto) ha RSI14 < 30 OPPURE prezzo < media a 20 sedute
            - 2.5 deviazioni standard -> si compra all'open della seduta dopo.
  PESO (dal 13/11, VOLUMI): EUR3000 se nelle 5 sedute fino a d c'e' stato un volume almeno doppio della media delle 50
            sedute precedenti (vendita con volume = capitolazione), altrimenti EUR1500. Backtest 6 anni sui 15 ETF: i
            segnali col picco di volume rendono +3.0% oltre il normale a 10 sedute (81% positivi) contro +0.7% (64%)
            senza; col peso 3000/1500 (stesso capitale medio investito di 2000 fissi) +6.65% l'anno sui 30k invece di
            +6.29%, max DD -2.85% invece di -3.75% (rendimento/DD 2.33 contro 1.68), capitale di picco 37.5k invece di
            28k. Il volume come FILTRO (solo i segnali col picco) o come ingresso in piu' (capitolazione) rendeva meno
            in totale. Sui SINGOLI titoli il volume anomalo non aiuta (e' una notizia vera, non panico).
            I volumi si aggiornano da Yahoo in data/etf_volume.csv (update_volumes); se mancano, peso base EUR1500.
  USCITA:   alla chiusura della seduta d l'RSI14 e' tornato > 50, OPPURE sono passate MAX_HOLD=21 sedute
            dall'acquisto -> si vende all'open della seduta dopo.
  CASH:     le vendite parcheggiano il ricavato in un cuscinetto che paga i nuovi ingressi (come SMART LIVE).

Backtest 6 anni (12/2021-11/2026, 11 ETF, chiusure adjusted, costo 0.1% a operazione): 31 operazioni l'anno, 87%
positive, +2.3% medio per operazione (+0.4% su SPY nello stesso periodo: il rimbalzo e' soprattutto di MERCATO),
10 sedute medie, investito il 48% del tempo. Sui 22k riservati (11 x 2000, cash a 0) +5.9% l'anno con max DD -3.3%;
sul capitale investito +19.8% l'anno, vol 13.7%, DD -10.3% (SPY +11.9%, DD -24.5%). Positivo ogni anno; il 2022
(mercato orso) e' il piu' debole. Uscita a RSI > 50 meglio del tempo fisso (positive 72% -> 87%). Le entrate
arrivano a ondate nei crolli (9-10 ETF insieme: 09/2022, 04/2025, 03/2026).

Forward test dal 2026-09-01, formato stato identico agli altri, idempotente.

Uso:  python -m src.portfolio.etf_rebound_portfolio
"""
import json
import os

import pandas as pd

from src.paths import data
from src.rank import price_cache
from src.portfolio.perf import real_pct
from src.portfolio.sector_etf_portfolio import SECTOR_ETFS

# 19/12 + GLD (deciso con l'utente): regola attuale 2008-2026, +1.3% per operazione (+0.8 oltre il normale), 73% positive,
# positivo 14 anni su 17; SLV no (-0.1%, sotto il normale). Nota: USO dal 2008 fa -1.1% per operazione (il +7% e' del
# 2021-26), per ora resta.
UNIVERSE = SECTOR_ETFS + ["EFA", "EEM", "FXI", "USO", "GLD"]

PID = "etfrebound"
BENCHMARK = "SPY"
START = "2026-09-01"
POSITION_EUR = 2000.0      # non piu' usato per il peso (vedi SIZE_SPIKE / SIZE_BASE)
CAPITAL0 = 10000.0

RSI_IN = 30          # entrata: RSI14 < 30 ...
Z_IN = -2.5          # ... oppure prezzo < media 20 - 2.5 deviazioni standard
RSI_OUT = 50         # uscita: RSI14 tornato sopra 50 ...
MAX_HOLD = 21        # ... o dopo 21 sedute
SIZE_SPIKE = 3000.0  # peso con picco di volume nelle ultime 5 sedute
SIZE_BASE = 1500.0   # peso senza picco (o volumi mancanti)
SPIKE_X = 2.0        # picco = volume >= 2 volte la media delle 50 sedute precedenti
SPIKE_DAYS = 5
VOLUME_FILE = data("etf_volume.csv")


def update_volumes(tickers: list = None) -> pd.DataFrame:
    """Aggiorna data/etf_volume.csv (volumi giornalieri degli ETF di UNIVERSE) da Yahoo: storia completa la prima
    volta, poi solo le ultime sedute. Se il download fallisce restano i volumi gia' salvati."""
    tickers = tickers or UNIVERSE
    old = load_volumes()
    try:
        import yfinance as yf
        kw = dict(interval="1d", auto_adjust=True, progress=False, threads=True)
        if len(old) and all(t in old.columns for t in tickers):
            kw["start"] = (old.index[-1] - pd.Timedelta(days=10)).strftime("%Y-%m-%d")
        else:
            kw["period"] = "6y"
        df = yf.download(list(tickers), **kw)
        v = df["Volume"] if isinstance(df.columns, pd.MultiIndex) else df[["Volume"]].rename(columns={"Volume": tickers[0]})
        v.index = pd.to_datetime(v.index).tz_localize(None)
        v = v.dropna(how="all")
        new = v if not len(old) else pd.concat([old[~old.index.isin(v.index)], v]).sort_index()
        new = new[[t for t in tickers if t in new.columns]]
        new.to_csv(VOLUME_FILE)
        return new
    except Exception as e:                       # non bloccante: si tiene quello che c'e'
        print(f"  [WARN] volumi ETF non aggiornati: {e}")
        return old


def load_volumes() -> pd.DataFrame:
    if not os.path.exists(VOLUME_FILE):
        return pd.DataFrame()
    v = pd.read_csv(VOLUME_FILE, index_col=0, parse_dates=True)
    return v.astype(float)


def volume_spike(cache: pd.DataFrame) -> pd.DataFrame:
    """True dove nelle SPIKE_DAYS sedute fino a quella data c'e' un volume >= SPIKE_X volte la media delle 50 sedute
    precedenti (allineato alle date del price cache; False dove i volumi mancano)."""
    v = load_volumes()
    if not len(v):
        return pd.DataFrame(False, index=cache.index, columns=UNIVERSE)
    v = v.reindex(columns=UNIVERSE)
    rel = v / v.rolling(50).mean().shift(1)
    sp = (rel >= SPIKE_X).rolling(SPIKE_DAYS, min_periods=1).max().fillna(0).astype(bool)
    return sp.reindex(cache.index).fillna(False).astype(bool)


def _rsi(p: pd.Series, n: int = 14) -> pd.Series:
    d = p.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    return 100 - 100 / (1 + up / dn)


def indicators(cache: pd.DataFrame, tickers: list = None) -> tuple:
    """(RSI14, z-score a 20 sedute) per gli ETF di UNIVERSE (o `tickers`), calcolati sulle chiusure (nessun look-ahead)."""
    px = cache[tickers or UNIVERSE].astype(float)
    rsi = px.apply(_rsi)
    z = (px - px.rolling(20).mean()) / px.rolling(20).std()
    return rsi, z


def build_state() -> dict:
    cache = price_cache.load()
    missing = [t for t in UNIVERSE if t not in cache.columns]
    if missing:
        raise RuntimeError(f"ETF di settore mancanti nel price cache: {missing} (vedi factor_ranking BENCHMARKS)")
    sedute = list(cache.index)
    date_idx = {d.strftime("%Y-%m-%d"): i for i, d in enumerate(sedute)}
    bser = price_cache.series(cache, BENCHMARK)
    rsi, z = indicators(cache)
    spike = volume_spike(cache)
    date = [d.strftime("%Y-%m-%d") for d in sedute if d.strftime("%Y-%m-%d") >= START]

    def px(tk, i):
        v = cache[tk].iat[i]
        return float(v) if pd.notna(v) else None

    def signal_in(tk, i):
        r, zz = rsi[tk].iat[i], z[tk].iat[i]
        return (pd.notna(r) and r < RSI_IN) or (pd.notna(zz) and zz < Z_IN)

    # open necessari: la seduta dopo ogni segnale d'entrata e ogni possibile uscita (tutti gli ETF, tutte le sedute
    # dal forward test: sono 11 colonne, pochi dati)
    need = [(tk, date[k + 1]) for k in range(len(date) - 1) for tk in UNIVERSE
            if signal_in(tk, date_idx[date[k]]) or rsi[tk].iat[date_idx[date[k]]] > RSI_OUT]
    opens = price_cache.ensure_opens(sorted(set(need))) if need else price_cache.load_opens()

    def open_at(tk, i):
        o = price_cache.open_price(opens, tk, sedute[i].strftime("%Y-%m-%d"))
        return o if o is not None else px(tk, i)

    positions, history = {}, []
    realized_cum, cash = 0.0, 0.0
    pend_entry, pend_exit = {}, set()          # pend_entry: {ticker: euro da investire}
    for k, d in enumerate(date):
        i = date_idx[d]
        flow = 0.0
        # 1. ESEGUO all'open di oggi le decisioni di ieri: prima le uscite (riempiono il cuscinetto), poi gli ingressi
        for tk in sorted(pend_exit):
            if tk in positions:
                p = open_at(tk, i)
                if p:
                    val = positions[tk]["shares"] * p
                    cash += val
                    realized_cum += val - positions[tk]["cost"]
                del positions[tk]
        for tk, eur in sorted(pend_entry.items()):
            if tk not in positions:
                p = open_at(tk, i)
                if p:
                    positions[tk] = {"shares": eur / p, "buy_price": p, "buy_date": d, "entry_i": i, "cost": eur}
                    coperto = min(cash, eur)
                    cash -= coperto
                    flow += eur - coperto
        # 2. DECIDO a chiusura cosa eseguire domani
        pend_exit = {tk for tk, pos in positions.items()
                     if (pd.notna(rsi[tk].iat[i]) and rsi[tk].iat[i] > RSI_OUT) or i - pos["entry_i"] >= MAX_HOLD}
        pend_entry = {tk: (SIZE_SPIKE if bool(spike[tk].iat[i]) else SIZE_BASE)
                      for tk in UNIVERSE if tk not in positions and signal_in(tk, i)}

        holds, val = [], cash
        for tk, pos in positions.items():
            p = px(tk, i) or pos["buy_price"]
            val += pos["shares"] * p
            holds.append({"ticker": tk, "shares": round(pos["shares"], 6), "price": round(p, 4),
                          "buy_price": round(pos["buy_price"], 4)})
        bp = bser[bser.index <= sedute[i]]
        bp = float(bp.iloc[-1]) if len(bp) else None
        point = {"date": d, "value": round(val, 2), "invested": round(sum(p["cost"] for p in positions.values()), 2),
                 "realized": round(realized_cum, 2), "cash": round(cash, 2),
                 "holdings": sorted(holds, key=lambda x: -x["shares"] * x["price"]),
                 "bench": round(bp, 4) if bp else None, "bench_ticker": BENCHMARK}
        if flow:
            point["flow"] = round(flow, 2)
        history.append(point)

    last = len(sedute) - 1
    pos_out = {tk: {"shares": p["shares"], "buy_price": p["buy_price"], "buy_date": p["buy_date"],
                    "last_price": px(tk, last) or p["buy_price"]} for tk, p in positions.items()}
    oggi = {tk: {"rsi14": round(float(rsi[tk].iat[last]), 1), "z20": round(float(z[tk].iat[last]), 2),
                 "volume_spike": bool(spike[tk].iat[last])}
            for tk in UNIVERSE if pd.notna(rsi[tk].iat[last])}
    return {"capital0": CAPITAL0, "cash": round(cash, 2), "positions": pos_out, "history": history,
            "_last_val": history[-1]["value"] if history else 0.0, "last_rebalance": None, "indicators": oggi}


def main():
    update_volumes()
    st = build_state()
    with open(data(f"portfolio_state_{PID}.json"), "w") as f:
        json.dump(st, f, indent=2)
    low = sorted(st["indicators"].items(), key=lambda kv: kv[1]["rsi14"])[:3]
    print(f"[{PID}] ricostruito: {len(st['history'])} sedute, posizioni {sorted(st['positions'])}, "
          f"rendimento {real_pct(st) or 0.0:+.2f}% (REAL); RSI14 piu' bassi oggi: {low}")


if __name__ == "__main__":
    main()
