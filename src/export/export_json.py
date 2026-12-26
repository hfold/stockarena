"""
export_json.py — Converte il ranking CSV in JSON per il frontend statico.

Genera web/ranking.json con i campi che servono al frontend: score complessivo 1-100,
i 7 profili 1-100 (per i filtri), settore, e i dati grezzi per la vista di dettaglio.
Lanciato dal cron dopo refresh_orchestrator, prima del git push -> Netlify auto-deploya.
"""
import json
import os

import numpy as np
import pandas as pd

from src.paths import data, web, WEB_DIR
RANKING = data("sp500_factor_ranking.csv")
OUT = web("ranking.json")

# profili 1-100 (per i filtri/tabella). smart money NON e' un percentile: esce come 'smart_bonus'
# (impatto diretto sullo score: +6..+10 / 0 / -5..-1), non su scala 0-100.
PROFILES = ["value_p", "quality_p", "momentum_p", "lowrisk_p", "growth_p", "upside_p"]
EXTRA = ["smart_bonus", "smart_money"]   # smart money grezzo + bonus (per frontend/filtri)
# dati grezzi per il dettaglio. 'upside' del CSV e' il rendimento potenziale grezzo (%):
# lo salvo come 'upside_raw' per non collidere col profilo 1-100 'upside'.
DETAIL = ["momentum_12m", "momentum_6m", "volatility", "max_drawdown", "growth_raw",
          "trailingPE", "returnOnEquity", "pe_compression",
          "priceToBook", "priceToSalesTrailing12Months",   # 16/12: ripiego al P/E per le aziende in perdita (pagina titolo)
          "insider_net_musd", "buyback_announce_musd", "congress_net_musd",
          "value_multiples_z", "compression_z", "price", "target_price",
          "marketCap", "coverage", "confidence",
          # 18/12: valori del titolo nei tooltip dei fattori (pagina titolo)
          "growth_wmean", "growth_consistency", "ey_current", "ey_hist_median", "n_analysts"]
# QUALITY nei tooltip (18/12): le altre 3 misure del fattore (il ROE e' gia' nel ranking) dai fondamentali EDGAR
QUALITY_FUND = {"roa": "returnOnAssets", "profit_margin": "profitMargins", "debt_to_equity": "debtToEquity"}

# dettagli smart money (chi/quando/tipo) — uniti per ticker.
# Produce, per ticker: i flag di TIPOLOGIA (sm_congress/sm_insider/sm_buyback, per i filtri),
# una NOTA leggibile (chi/cosa ha causato il segnale + durata), e i dettagli grezzi.
# IMPORTANTE: i flag usano gli STESSI segnali del FATTORE (insider_sign/buyback_sign/cong_weight
# dal ranking, gia' filtrati per soglia: insider>=$5M, buyback>=3% mktcap, politico ammesso).
# Cosi' il filtro frontend e' COERENTE con lo score: se filtri INSIDER, escono solo titoli che
# hanno DAVVERO smart_money>0, non quelli con un acquisto sotto soglia (che avevano smartmoney_p 49).
def smart_money_detail(ranking: pd.DataFrame):
    detail = {}
    signed = ranking.set_index("ticker")   # per leggere insider_sign/buyback_sign/cong_weight
    # pesi/orizzonti dei politici ammessi (per la durata del segnale politico)
    try:
        from src.collect import congress_stats
        pol_w = congress_stats.filer_weights()   # {filer: {weight, best_tf, best_alpha}}
    except Exception:
        pol_w = {}

    def _sign(tk, col):
        try:
            return float(signed.at[tk, col]) if col in signed.columns else 0.0
        except Exception:
            return 0.0

    _cut = pd.Timestamp.today() - pd.Timedelta(days=91)   # finestra segnale 3 mesi (come il fattore)

    # BUYBACK: flag se buyback_sign>0 nel fattore. Data = annuncio piu' recente (storico, 91gg).
    try:
        b = pd.read_csv(data("buyback_history.csv"))
        b["filed_date"] = pd.to_datetime(b["filed_date"], errors="coerce")
        b = b[b["filed_date"] >= _cut]
        latest = b.sort_values("filed_date").drop_duplicates("ticker", keep="last")
        for _, r in latest.iterrows():
            if _sign(r["ticker"], "buyback_sign") > 0:
                d = detail.setdefault(r["ticker"], {})
                d["sm_buyback"] = True
                d["buyback_date"] = r["filed_date"].strftime("%Y-%m-%d")
    except Exception:
        pass

    # CONGRESS: politici ammessi ancora ATTIVI (acquisto entro il LORO best_tf), dallo storico
    # congress_trades.csv. Stessa logica del fattore (durata per-politico). Nota = nome + orizzonte.
    try:
        TF_DAYS = {"1m": 30, "2m": 61, "3m": 91, "6m": 182}
        tr = pd.read_csv(data("congress_trades.csv"))
        tr = tr[tr["type"] == "P"].copy()
        tr["filed_date"] = pd.to_datetime(tr["filed_date"], errors="coerce")
        today = pd.Timestamp.today()
        by_tk = {}   # ticker -> {filer: {weight..., filed_date}} dei politici ammessi ancora attivi
        for _, r in tr.iterrows():
            f = r["filer"]
            if f not in pol_w or pd.isna(r["filed_date"]):
                continue
            if (today - r["filed_date"]).days <= TF_DAYS.get(pol_w[f]["best_tf"], 30):
                cur = by_tk.setdefault(r["ticker"], {})
                # tieni per ogni politico la sua data di deposito PIU' RECENTE
                if f not in cur or r["filed_date"] > cur[f]["filed_date"]:
                    cur[f] = {**pol_w[f], "filed_date": r["filed_date"]}
        for tk, filers in by_tk.items():
            top_f = max(filers, key=lambda f: filers[f]["weight"])
            d = detail.setdefault(tk, {})
            d["sm_congress"] = True
            d["congress_filers"] = "; ".join(sorted(filers, key=lambda f: -filers[f]["weight"]))
            d["congress_best_tf"] = filers[top_f]["best_tf"]
            d["congress_weight"] = filers[top_f]["weight"]
            d["congress_alpha"] = filers[top_f]["best_alpha"]
            d["congress_date"] = filers[top_f]["filed_date"].strftime("%Y-%m-%d")   # data del top politico
    except Exception as e:
        pass

    # INSIDER: flag se insider_sign>0 nel fattore. n. acquisti + data piu' recente (storico 91gg).
    try:
        it = pd.read_csv(data("insider_trades.csv"))
        it["filed_date"] = pd.to_datetime(it["filed_date"], errors="coerce")
        buys = it[(it["filed_date"] >= _cut) & (it["code"] == "P")]
        nbuy = buys.groupby("ticker").size()
        last = buys.groupby("ticker")["filed_date"].max()
        for tk in nbuy.index:
            if _sign(tk, "insider_sign") > 0:
                d = detail.setdefault(tk, {})
                d["sm_insider"] = True
                d["insider_n_buy"] = int(nbuy[tk])
                d["insider_date"] = last[tk].strftime("%Y-%m-%d")   # acquisto piu' recente
    except Exception:
        pass

    # SHORT WARNING (bearish): flag se short_sign<0 nel ranking (short esploso, payoff sfavorevole).
    # NB: niente numero "penalty" qui: il grezzo (-1) confonderebbe con l'impatto sullo score,
    # che dipende dal NETTO dei segnali (smart_bonus, gia' mostrato nel dettaglio).
    # Data dello spike (inizio segnale) dallo stesso modulo del fattore -> coerenza garantita.
    try:
        from src.collect import short_signal
        _sig = short_signal.current_signal().set_index("ticker")
    except Exception:
        _sig = pd.DataFrame()
    for _, r in ranking.iterrows():
        if r.get("short_sign", 0) < 0:
            d = detail.setdefault(r["ticker"], {})
            d["sm_short"] = True
            if r["ticker"] in _sig.index:
                d["short_date"] = _sig.at[r["ticker"], "date"].strftime("%Y-%m-%d")

    # NOTA leggibile per titolo (sintesi di cosa ha causato lo smart money)
    MONTHS = {"1m": "1 month", "2m": "2 months", "3m": "3 months", "6m": "6 months"}
    for tk, d in detail.items():
        parts = []
        if d.get("sm_congress"):
            who = d.get("congress_filers", "politician")
            m = MONTHS.get(d.get("congress_best_tf", ""), d.get("congress_best_tf", ""))
            parts.append(f"Politician buy ({who}) — signal lasts {m}" if m else f"Politician buy ({who})")
        if d.get("sm_insider"):
            n = d.get("insider_n_buy", 0)
            parts.append(f"Insider buy ({n} filing{'s' if n != 1 else ''}) — signal lasts 3 months")
        if d.get("sm_buyback"):
            parts.append("Buyback announced — signal lasts 3 months")
        if d.get("sm_short"):
            parts.append("⚠ Short interest spiked — unfavorable payoff — signal lasts 3 months")
        d["sm_note"] = " · ".join(parts) if parts else None
    return detail


def _clean(v):
    if pd.isna(v):
        return None
    if isinstance(v, (int, float)):
        return round(float(v), 4) if np.isfinite(v) else None   # mc/0 (es. patrimonio nullo) -> niente Infinity nel JSON
    return v


def big_movers_map(reported_dates: dict = None) -> dict:
    """{ticker: {delta, window, driver, mv_earning_driven?}} per i movimenti dell'ULTIMA seduta.
    reported_dates = {ticker: Timestamp} degli earning recenti (da past_dates()).
    Serve al badge nella tabella del ranking: un salto di score senza segnalazione passa
    inosservato, e invece e' proprio quello che si vuole vedere a colpo d'occhio."""
    try:
        from src.rank import big_movers, price_cache
        mv = big_movers.compute()
    except Exception:
        return {}
    if not len(mv):
        return {}
    # sedute per calcolare la finestra del balzo in date (non in righe fisse)
    try:
        sedute = list(price_cache.load().index)
    except Exception:
        sedute = []
    try:
        from src.collect import filings
        filed = filings.filed_dates()
    except Exception:
        filed = {}
    out = {}
    for _, r in mv.iterrows():
        entry = {"mv_delta": int(r["delta"]), "mv_window": r["window"],
                 "mv_driver": r["driver"]}
        # EARNING DRIVEN: stessa logica di export_movers.
        # 1d -> 2 sedute, 5d -> WINDOW sedute.
        if reported_dates and sedute:
            tk_earn = reported_dates.get(r["ticker"])
            if tk_earn is not None:
                day_ts = pd.Timestamp(r["date"])
                day_idx = next((i for i, d in enumerate(sedute) if d >= day_ts), None)
                lag = 2 if r["window"] == "1d" else big_movers.WINDOW
                if day_idx is not None and day_idx >= lag:
                    from_ts = sedute[day_idx - lag]
                    if from_ts <= tk_earn <= day_ts:
                        entry["mv_earning_driven"] = True
        # FILED: bilancio (10-Q / 10-K) depositato nella finestra del balzo (fondamentali aggiornati)
        if filed and sedute:
            day_ts = pd.Timestamp(r["date"])
            day_idx = next((i for i, d in enumerate(sedute) if d >= day_ts), None)
            lag = 2 if r["window"] == "1d" else big_movers.WINDOW
            if day_idx is not None and day_idx >= lag:
                from_ts = sedute[day_idx - lag]
                if any(from_ts <= pd.Timestamp(x) <= day_ts for x in filed.get(r["ticker"], [])):
                    entry["mv_filed"] = True
        # se un titolo compare in piu' finestre tengo il salto piu' grande
        cur = out.get(r["ticker"])
        if cur is None or abs(r["delta"]) > abs(cur["mv_delta"]):
            out[r["ticker"]] = entry
    return out


def main():
    d = pd.read_csv(RANKING)
    sm_detail = smart_money_detail(d)
    # PROSSIMA TRIMESTRALE: un titolo che riporta fra due giorni puo' cambiare profilo da un
    # giorno all'altro (i fondamentali si ricalcolano sul bilancio nuovo). Saperlo PRIMA di
    # guardarne il ranking evita di fidarsi di numeri che stanno per essere rifatti.
    try:
        from src.collect import earnings
        next_earn = earnings.next_dates()
    except Exception:
        next_earn = {}
    # TRIMESTRALE APPENA USCITA: il rovescio del badge sopra. Un titolo che ha riportato nelle
    # ultime 3 SEDUTE ha i fondamentali gia' rifatti, e un eventuale salto di score in quei
    # giorni e' quasi sempre l'earning, non il mercato. La finestra e' in SEDUTE (il calendario
    # di borsa dal price cache), non giorni: 3 sedute sul weekend sarebbero 5 giorni solari.
    EARN_RECENT_SESSIONS = 3
    reported = set()          # per il badge REP nella tabella
    reported_dates = {}       # {ticker: Timestamp} per big_movers_map (earning_driven)
    try:
        from src.collect import earnings
        from src.rank import price_cache
        sedute = price_cache.load().index
        if len(sedute) > EARN_RECENT_SESSIONS:
            soglia = sedute[-EARN_RECENT_SESSIONS - 1]     # trimestrali DOPO questa = recenti
            for tk, dates in earnings.past_dates().items():
                if dates:
                    last_ts = pd.Timestamp(max(dates))
                    if last_ts > soglia:
                        reported.add(tk)
                        reported_dates[tk] = last_ts
    except Exception:
        pass
    # BILANCIO APPENA DEPOSITATO (10-Q / 10-K) nelle ultime 3 sedute: i fondamentali dei fattori si sono
    # aggiornati sui numeri nuovi. Arriva giorni o settimane DOPO i risultati (CPRT: 18 giorni): spiega
    # i balzi di value/quality/growth che non coincidono con la trimestrale.
    filed = {}                # {ticker: data del deposito} per il badge FILED
    try:
        from src.collect import filings
        if len(sedute) > EARN_RECENT_SESSIONS:
            for tk, dates in filings.filed_dates().items():
                if dates and pd.Timestamp(max(dates)) > soglia:
                    filed[tk] = max(dates)
    except Exception:
        pass
    movers = big_movers_map(reported_dates)
    try:
        fq = pd.read_csv(data("fundamentals_edgar.csv"), usecols=["ticker", *QUALITY_FUND]).drop_duplicates("ticker", keep="last")
        fund_q = fq.set_index("ticker").rename(columns=QUALITY_FUND).to_dict("index")
    except Exception:
        fund_q = {}
    rows = []
    for _, r in d.iterrows():
        row = {
            "rank": int(r["rank"]),
            "ticker": r["ticker"],
            "name": r["Security"],
            "sector": r["GICS Sector"],
            "score": int(r["score_100"]) if pd.notna(r.get("score_100")) else None,
        }
        for c in PROFILES:
            row[c.replace("_p", "")] = int(r[c]) if pd.notna(r.get(c)) else None
        # smart money: bonus diretto INTERO (per la colonna colorata) + grezzo (per i filtri)
        row["smartmoney"] = int(round(r["smart_bonus"])) if pd.notna(r.get("smart_bonus")) else None
        row["smart_raw"] = _clean(r["smart_money"]) if pd.notna(r.get("smart_money")) else None
        for c in DETAIL:
            if c in r:
                row[c] = _clean(r[c])
        for c, v in (fund_q.get(r["ticker"]) or {}).items():
            row[c] = _clean(v)
        # upside grezzo (rendimento potenziale % dagli analisti) separato dal profilo 1-100
        if "upside" in r:
            row["upside_raw"] = _clean(r["upside"])
        # dettagli smart money (chi/quando)
        if r["ticker"] in sm_detail:
            row.update(sm_detail[r["ticker"]])
        # badge BIG MOVER: salto di score notevole nell'ultima seduta (o 5 sedute)
        if r["ticker"] in movers:
            row.update(movers[r["ticker"]])
        if r["ticker"] in next_earn:
            row["next_earnings"] = next_earn[r["ticker"]]
        if r["ticker"] in reported:
            row["reported_recently"] = True
        if r["ticker"] in filed:
            row["filed_recently"] = filed[r["ticker"]]
        rows.append(row)

    os.makedirs(WEB_DIR, exist_ok=True)
    meta = {"updated": pd.Timestamp.today().strftime("%Y-%m-%d"), "count": len(rows)}
    # soglie dei big movers nel meta: la pagina le mostra accanto al filtro TREND senza
    # doverle riscrivere a mano (e senza un fetch in piu' solo per una scritta)
    try:
        from src.rank import big_movers
        meta["mv_thresholds"] = {"1d": big_movers.MIN_1D, "5d": big_movers.MIN_5D}
    except Exception:
        pass
    with open(OUT, "w") as f:
        json.dump({"meta": meta, "stocks": rows}, f, separators=(",", ":"))
    print(f"Salvato {OUT}: {len(rows)} titoli.")


if __name__ == "__main__":
    main()
