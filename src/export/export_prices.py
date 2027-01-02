"""
export_prices.py — Serie di prezzi per il grafico nella pagina di dettaglio del titolo.

UN FILE PER TICKER (web/prices/<TK>.json, ~2 KB): la pagina carica solo il titolo che sta
mostrando. Un file unico con tutte le serie peserebbe ~2 MB e li scaricherebbe tutti per
mostrarne uno.

Oltre ai prezzi esporta i MARKER dei segnali smart money (insider, buyback, politici, short
spike) con la loro data: e' l'informazione che questo sito ha e che un grafico qualunque non
da' — vedere QUANDO e' arrivato il segnale rispetto al movimento del prezzo.

Finestra: 2 anni di chiusure giornaliere. Il frontend filtra per periodo (1m/3m/6m/1y/2y)
tagliando la coda, senza altri fetch.

CANDELE (01/01/2027): "hlo" = [apertura, massimo, minimo] di ogni seduta come scarto dalla chiusura in punti base
(interi: 35 = +0.35%), tre liste allineate a "close" (null dove manca). Da price_cache.HLO_CACHE; la pagina le
raggruppa per giorno / settimana / mese. Interi in punti base invece di prezzi: ~3 caratteri contro ~6.
"vol" = volume di ogni seduta in MIGLIAIA di azioni (interi, null dove manca), allineato a "close".
"""
import json
import os

import pandas as pd

from src.paths import data, web, WEB_DIR
from src.rank import price_cache

OUT_DIR = os.path.join(WEB_DIR, "prices")
YEARS = 2
SESSIONS = YEARS * 252


def _signals(cache) -> dict:
    """{ticker: [{date, type}]} — quando e' scattato ogni segnale smart money.
    Solo gli eventi degli ultimi 2 anni: oltre non sono nel grafico."""
    cut = (pd.Timestamp.today() - pd.DateOffset(years=YEARS)).strftime("%Y-%m-%d")
    out = {}

    def add(tk, date, typ, **extra):
        """extra: dettagli mostrati nel tooltip del marker (chi, quanto, con che alpha).
        Senza, un pallino colorato dice solo 'e' successo qualcosa'."""
        if date and str(date) >= cut:
            ev = {"date": str(date)[:10], "type": typ}
            ev.update({k: v for k, v in extra.items() if v is not None})
            out.setdefault(tk, []).append(ev)

    # INSIDER: i singoli acquisti sopra $50k. NB il FATTORE usa un criterio diverso — il
    # NETTO aggregato su 3 mesi >= $5M — quindi qui possono comparire acquisti che da soli
    # non fanno scattare il segnale. Non e' un disallineamento: il marker dice "c'e' stato
    # un acquisto in quel giorno", che e' informazione utile sul grafico anche quando il
    # netto non raggiunge la soglia. Le VENDITE restano fuori (non predittive: 10b5-1).
    try:
        d = pd.read_csv(data("insider_trades.csv"))
        d = d[(d["code"] == "P") & (pd.to_numeric(d["value"], errors="coerce") >= 50_000)]
        for _, r in d.iterrows():
            v = pd.to_numeric(r.get("value"), errors="coerce")
            add(r["ticker"], r["filed_date"], "insider",
                who=str(r.get("insider") or "")[:32] or None,
                amt=round(float(v) / 1e6, 2) if pd.notna(v) else None)
    except Exception:
        pass

    try:
        d = pd.read_csv(data("buyback_history.csv"))
        for _, r in d.iterrows():
            v = pd.to_numeric(r.get("amount_musd"), errors="coerce")
            add(r["ticker"], r["filed_date"], "buyback",
                amt=round(float(v), 0) if pd.notna(v) else None)
    except Exception:
        pass

    # POLITICI: solo quelli AMMESSI, cioe' con alpha positivo su una finestra breve. E' lo
    # stesso criterio del fattore (congress_stats.filer_weights): un acquisto di un politico
    # non qualificato NON e' un segnale, e segnarlo sul grafico con lo stesso simbolo di uno
    # vero farebbe sembrare che conti. Caso reale: UBER ha due acquisti, Pelosi (ammessa,
    # entra nello score) e Newhouse (non ammesso, ignorato dal ranking) — sul grafico
    # apparivano identici.
    try:
        from src.collect import congress_stats
        pesi = congress_stats.filer_weights()
        ammessi = set(pesi)
    except Exception:
        pesi, ammessi = None, None                       # senza i pesi non filtro, meglio mostrarli tutti
    try:
        d = pd.read_csv(data("congress_trades.csv"))
        for _, r in d[d["type"] == "P"].iterrows():
            if ammessi is not None and r["filer"] not in ammessi:
                continue
            # niente importo: il PTR dichiara solo una FASCIA (es. "$1k-$15k") e amount_mid
            # ne e' la mediana — un numero preciso su un dato che preciso non e'. Del
            # politico contano CHI e' e il suo track record, non quanto ha investito.
            w = (pesi or {}).get(r["filer"], {})
            add(r["ticker"], r["filed_date"], "politician",
                who=str(r["filer"])[:32], alpha=w.get("best_alpha"))
    except Exception:
        pass

    # TRIMESTRALI: sono l'evento che RICALCOLA i fondamentali (value, quality, growth), e
    # spesso spiegano un salto di score che altrimenti sembra inspiegabile — HPE e CSCO il
    # 2026-09-03 hanno cambiato profilo col prezzo praticamente fermo.
    try:
        from src.collect import earnings
        for tk, dates in earnings.past_dates().items():
            for dt in dates:
                add(tk, dt, "earnings")
    except Exception:
        pass

    try:
        from src.collect import short_signal
        d = pd.read_csv(data("short_interest_hist.csv"))
        d = d[(d["change_pct"] >= short_signal.SPIKE_MIN)
              & (d["change_pct"] <= short_signal.GLITCH_MAX)]
        for _, r in d.iterrows():
            add(r["ticker"], r["date"], "short")
    except Exception:
        pass

    # dedup (stesso segnale nello stesso giorno) e ordine cronologico
    for tk, ev in out.items():
        seen, uniq = set(), []
        for e in sorted(ev, key=lambda x: x["date"]):
            k = (e["date"], e["type"])
            if k not in seen:
                seen.add(k)
                uniq.append(e)
        out[tk] = uniq
    return out


def _scores() -> dict:
    """{ticker: {data: score}} dallo storico del ranking.

    Va sul grafico in un riquadro SEPARATO sotto il prezzo, con la sua scala 0-100: score e
    prezzo non hanno unita' confrontabili, e sovrapporli con due assi Y permetterebbe di
    scegliere le scale in modo da far sembrare che uno anticipi l'altro — proprio la domanda
    a cui il grafico deve rispondere onestamente.
    NB parte dal 2026-09-02: prima il ranking non veniva storicizzato."""
    try:
        from src.rank import ranking_history
        h = ranking_history.load()
    except Exception:
        return {}
    if not len(h):
        return {}
    h = h.copy()
    h["date"] = pd.to_datetime(h["date"]).dt.strftime("%Y-%m-%d")
    out = {}
    for tk, g in h.groupby("ticker"):
        out[tk] = {r["date"]: int(r["score_100"]) for _, r in g.iterrows()
                   if pd.notna(r["score_100"])}
    return out


HIST_COLS = ["value_p", "quality_p", "momentum_p", "lowrisk_p", "growth_p", "upside_p"]


def _factor_history() -> dict:
    """{ticker: [[data, score, rank, value, quality, momentum, lowrisk, growth, upside, smart_bonus], ...]}
    dallo storico del ranking: la pagina del titolo lo usa per scorrere i punteggi nel passato (una riga per
    seduta, ~2 KB per titolo). None dove il dato manca (smart bonus non assestato, fattore senza dati)."""
    try:
        from src.rank import ranking_history
        h = ranking_history.load()
    except Exception:
        return {}
    if not len(h):
        return {}
    h = h.copy()
    h["date"] = pd.to_datetime(h["date"]).dt.strftime("%Y-%m-%d")
    num = lambda v: None if pd.isna(v) else int(round(float(v)))
    out = {}
    for tk, g in h.sort_values("date").groupby("ticker"):
        out[tk] = [[r["date"], num(r["score_100"]), num(r["rank"])] + [num(r[c]) for c in HIST_COLS]
                   + [num(r.get("smart_bonus"))] for _, r in g.iterrows()]
    return out


def _smart_history() -> dict:
    """{ticker: {data: [componenti dello smart money]}} per le sedute con smart bonus (25/12): la pagina del titolo,
    scegliendo un giorno passato, mostra da dove veniva il bonus di allora. Archivio incrementale in data/history."""
    try:
        from src.rank import smart_history
        return smart_history.by_ticker(smart_history.update())
    except Exception as e:
        print(f"NOTA: storico smart money non esportato ({e}).")
        return {}


def _factor_raw() -> dict:
    """VALORI GREZZI dei fattori per seduta (18/12, src/rank/factor_raw_history.py): {ticker: {data: [valori in ordine
    COLS]}} per il file del titolo, e scrive web/factor_medians.json con le mediane di ogni seduta (S&P 500 e settore),
    cosi' i tooltip dei fattori di una seduta passata confrontano coi valori di allora. P/E, P/B, P/S: mediana dei
    soli positivi (come la pagina)."""
    try:
        from src.rank import factor_raw_history as frh
        h = frh.load()
    except Exception:
        return {}
    if not len(h):
        return {}
    cols = frh.COLS
    clean = lambda v: None if pd.isna(v) else round(float(v), 4)
    pos = {"trailingPE", "priceToBook", "priceToSalesTrailing12Months"}

    def med(g):
        return [clean(g[c][g[c] > 0].median() if c in pos else g[c].median()) for c in cols]
    meds = {}
    for day, g in h.groupby("date"):
        meds[day] = {"ALL": med(g), **{sec: med(gs) for sec, gs in g.groupby("sector")}}
    with open(web("factor_medians.json"), "w") as f:
        json.dump({"cols": cols, "days": meds}, f, separators=(",", ":"))
    out = {}
    for r in h.itertuples(index=False):
        out.setdefault(r.ticker, {})[r.date] = [clean(getattr(r, c)) for c in cols]
    return out


def sector_etfs() -> dict:
    """{titolo: ETF del suo settore} (16/12, grafico della pagina titolo: il titolo contro il suo settore). Settore
    GICS -> ETF SPDR (sector_etf_portfolio.ETF_SECTOR); i semiconduttori contro SMH, perche' XLK e' dominato da
    software e hardware dei giganti."""
    from src.portfolio.sector_etf_portfolio import ETF_SECTOR
    by_sector = {v: k for k, v in ETF_SECTOR.items()}
    try:
        rk = pd.read_csv(data("sp500_factor_ranking.csv"), usecols=["ticker", "GICS Sector"])
    except Exception:
        return {}
    try:
        cons = pd.read_csv(data("sp500_constituents.csv"), usecols=["Symbol", "GICS Sub-Industry"])
        sub = dict(zip(cons["Symbol"].str.replace(".", "-", regex=False), cons["GICS Sub-Industry"].astype(str)))
    except Exception:
        sub = {}
    out = {}
    for t, sec in zip(rk["ticker"], rk["GICS Sector"]):
        etf = "SMH" if "semiconductor" in sub.get(t, "").lower() else by_sector.get(sec)
        if etf:
            out[t] = etf
    return out


def etf_signals(cache) -> dict:
    """{ETF: {rsi14, z20, signal, days}} per gli ETF di settore (e SMH): RSI14 e scarto dalla media a 20 sedute in
    deviazioni standard, come ETF REBOUND (stesse soglie: RSI sotto RSI_IN o scarto sotto Z_IN = settore ipervenduto).
    days = date della finestra del grafico in cui il segnale era acceso."""
    from src.portfolio.sector_etf_portfolio import SECTOR_ETFS
    from src.portfolio import etf_rebound_portfolio as ER
    tks = [t for t in SECTOR_ETFS + ["SMH"] if t in cache.columns]
    rsi, z = ER.indicators(cache, tks)
    cut = cache.index[-SESSIONS]
    out = {}
    for t in tks:
        r, zz = rsi[t].dropna(), z[t].dropna()
        if not len(r) or not len(zz):
            continue
        on = ((rsi[t] < ER.RSI_IN) | (z[t] < ER.Z_IN)) & (cache.index >= cut)
        out[t] = {"rsi14": round(float(r.iloc[-1]), 1), "z20": round(float(zz.iloc[-1]), 2),
                  "signal": bool(on.iloc[-1]), "rsi_in": ER.RSI_IN, "z_in": ER.Z_IN,
                  "days": [d.strftime("%Y-%m-%d") for d in cache.index[on.fillna(False).values]]}
    return out


def _hlo_payload(hlo: pd.DataFrame, tk: str, idx) -> list | None:
    """[[apertura], [massimo], [minimo]] in punti base dalla chiusura, allineati a idx; None se il titolo non ce l'ha."""
    if not len(hlo) or f"{tk}.o" not in hlo.columns:
        return None
    part = hlo[[f"{tk}.o", f"{tk}.h", f"{tk}.l"]].reindex(idx)
    if part.notna().all(axis=1).sum() < 2:
        return None
    return [[int(round((v - 1) * 1e4)) if pd.notna(v) else None for v in part[c].values] for c in part.columns]


def _vol_payload(hlo: pd.DataFrame, tk: str, idx) -> list | None:
    """Volume in migliaia di azioni allineato a idx; None se il titolo non ce l'ha."""
    if not len(hlo) or f"{tk}.v" not in hlo.columns:
        return None
    v = hlo[f"{tk}.v"].reindex(idx)
    if v.notna().sum() < 2:
        return None
    return [int(round(x / 1000)) if pd.notna(x) else None for x in v.values]


def main():
    cache = price_cache.load()
    if not len(cache):
        print("price cache vuoto: niente da esportare.")
        return
    os.makedirs(OUT_DIR, exist_ok=True)
    sig = _signals(cache)
    scores = _scores()
    fhist = _factor_history()
    fraw = _factor_raw()
    smh = _smart_history()
    spy = price_cache.series(cache, "SPY").tail(SESSIONS)
    sec_etf, etf_sig = sector_etfs(), etf_signals(cache)
    hlo = price_cache.load_hlo()

    # calendario condiviso: le sedute sono le stesse per tutti i ticker, quindi le scrivo
    # una volta sola invece di ripeterle in 505 file
    all_dates = [d.strftime("%Y-%m-%d") for d in cache.index[-SESSIONS:]]
    idx_of = {d: i for i, d in enumerate(all_dates)}      # lookup O(1) invece di .index()
    with open(os.path.join(OUT_DIR, "_dates.json"), "w") as f:
        json.dump(all_dates, f, separators=(",", ":"))

    n, tot = 0, 0
    win_dates = cache.index[-SESSIONS:]                    # la finestra globale (= all_dates)
    for tk in cache.columns:
        # Restringo alla FINESTRA globale prima di dropna: un ticker con buchi RECENTI (es.
        # PFE senza prezzo per 3 sedute) avrebbe, con dropna().tail(SESSIONS), la sua 504a
        # non-null PRIMA dell'inizio di all_dates -> s.index[0] non in idx_of -> KeyError e
        # tutto l'export fallito (deploy bloccato per un solo ticker bucato).
        s = cache[tk].reindex(win_dates).dropna()
        if len(s) < 2:
            continue
        # Le DATE pesano piu' dei prezzi (10 caratteri contro 5-6), e sono le stesse per
        # tutti i ticker: le esporto una volta sola in prices/_dates.json e qui salvo solo
        # l'indice di partenza. 13 KB -> ~4 KB per file.
        payload = {
            "ticker": tk,
            "i0": idx_of[s.index[0].strftime("%Y-%m-%d")],
            "close": [round(float(v), 2) for v in s.values],
            "signals": sig.get(tk, []),
        }
        # benchmark sulle STESSE date, per il confronto vs S&P nel grafico
        b = spy.reindex(s.index)
        if b.notna().sum() > len(s) * 0.9:
            payload["spy"] = [round(float(v), 2) if pd.notna(v) else None for v in b.values]
        # SCORE allineato alle stesse sedute (None dove lo storico non arriva: e' partito il
        # 2026-09-02, quindi per quasi tutto il grafico non c'e' ancora)
        sc = scores.get(tk)
        if sc:
            win = all_dates[payload["i0"]:payload["i0"] + len(s)]
            val = [i for i, d in enumerate(win) if sc.get(d) is not None]
            if val:
                # solo la parte VALORIZZATA (lo storico e' partito da poco): salvare 500
                # posizioni per 3 valori sarebbe quasi tutto null. si0 = da dove parte.
                payload["si0"] = val[0]
                payload["score"] = [sc.get(win[i]) for i in range(val[0], val[-1] + 1)]
        cand = _hlo_payload(hlo, tk, s.index)
        if cand:
            payload["hlo"] = cand
        vol = _vol_payload(hlo, tk, s.index)
        if vol:
            payload["vol"] = vol
        if sec_etf.get(tk):
            payload["etf"] = sec_etf[tk]       # la serie e' nel file dell'ETF (prices/<ETF>.json), caricato dalla pagina
        if tk in etf_sig:
            payload["ind"] = etf_sig[tk]
        if fhist.get(tk):
            payload["fhist"] = fhist[tk]   # [data, score, rank, 6 fattori, smart bonus] per seduta
        if fraw.get(tk):
            payload["fraw"] = fraw[tk]
        if smh.get(tk):
            payload["smhist"] = smh[tk]    # {data: componenti dello smart money} (src/rank/smart_history.py)     # {data: valori grezzi dei fattori} (web/factor_medians.json ha l'ordine)
        p = os.path.join(OUT_DIR, f"{tk}.json")
        with open(p, "w") as f:
            json.dump(payload, f, separators=(",", ":"))
        n += 1
        tot += os.path.getsize(p)

    print(f"Salvati {n} file in {OUT_DIR} ({tot/1024/1024:.1f} MB, "
          f"~{tot/n/1024:.1f} KB per ticker).")


if __name__ == "__main__":
    main()
