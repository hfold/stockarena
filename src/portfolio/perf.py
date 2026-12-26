"""
perf.py — Rendimento REAL (money-weighted) di un portafoglio dal suo stato: l'unico rendimento del
sistema insieme all'EQUAL WEIGHT dei titoli (il TWR e' stato abolito: mostrava DAY 0 con CUM != 0).

    REAL = (valore posizioni aperte + capitale incassato dalle uscite - capitale versato) / versato

Versato = somma dei flow positivi (event-driven, EUR2000 a ogni ingresso scoperto) o il capitale
iniziale (ribilanciati, nessun flow).
"""


def candidates(date, tickers, entry, keep=None, groups=None, limit=40) -> dict:
    """CANDIDATI DI OGGI di un portafoglio a ribilancio, nell'ordine in cui il motore li usa (pagina STOCKS
    ?pf=<id>, link CURRENT RANKING). zone: 'in' = entrerebbe (primi `entry`), 'keep' = se gia' posseduto
    resta (fino a `keep`, banda d'isteresi), '' = oltre. groups: {ticker: settore} se la lista e' per
    settore (SECTOR MOMENTUM: entry e keep valgono dentro ogni settore)."""
    items, pos = [], {}
    for tk in tickers:
        g = groups.get(tk) if groups else None
        k = pos[g] = pos.get(g, 0) + 1
        if k > limit:
            continue
        zone = "in" if k <= entry else ("keep" if keep and k <= keep else "")
        items.append({"t": tk, "zone": zone, **({"grp": g} if groups else {})})
    return {"date": date, "entry": entry, "keep": keep, "items": items}


def cand_hist(by_date: dict) -> dict:
    """STORICO DEI CANDIDATI (08/11, pagina STOCKS ?pf=<id>: scegliere la data e vedere come si e' mossa la lista).
    by_date: {data: candidates(...)}. Forma compatta: {entry, keep, dates: {data: [[ticker, zona(, settore)]]}},
    zona 'i' = in, 'k' = keep, '' = oltre."""
    out = {"entry": None, "keep": None, "dates": {}}
    for d in sorted(by_date):
        c = by_date[d]
        if not c:
            continue
        out["entry"], out["keep"] = c.get("entry"), c.get("keep")
        out["dates"][d] = [[it["t"], {"in": "i", "keep": "k"}.get(it.get("zone"), "")] + ([it["grp"]] if it.get("grp") else [])
                           for it in c["items"]]
    return out


def eq_returns(hist: list, opens=None, lots: bool = False) -> list:
    """Rendimenti GIORNALIERI per titolo della curva EQUAL WEIGHT: [(data, {ticker: rendimento})].
    Un titolo detenuto ieri e oggi: chiusura -> chiusura. ENTRATO oggi: dal prezzo d'acquisto (l'apertura) alla
    chiusura. USCITO oggi: dalla chiusura di ieri al prezzo di vendita (l'apertura di oggi). Prima la curva contava
    un titolo solo dalla chiusura del suo primo giorno e lo perdeva all'ultima: saltava proprio il giorno
    d'ingresso e quello d'uscita (04/11: MPC comprato a 417.90 e chiuso a 392.68 lo stesso giorno non c'era).
    Il rendimento del giorno della curva e' la media semplice dei valori del dict.
    lots=True: chiavi (ticker, prezzo d'acquisto) invece del solo ticker, per distinguere i giri di uno stesso titolo."""
    from src.rank import price_cache
    if opens is None:
        opens = price_cache.load_opens()
    out, prev = [], {}
    for h in hist:
        cur = {d["ticker"]: d for d in h.get("holdings", []) if d.get("price")}
        key = (lambda t, d: (t, round(d.get("buy_price") or 0, 4))) if lots else (lambda t, d: t)
        day = {}
        for t, d in cur.items():
            if t in prev and prev[t]["price"] > 0:
                day[key(t, d)] = d["price"] / prev[t]["price"] - 1
            elif d.get("buy_price"):
                day[key(t, d)] = d["price"] / d["buy_price"] - 1
        for t, d in prev.items():
            if t not in cur and d["price"] > 0:
                o = price_cache.open_price(opens, t, h["date"])
                if o:
                    day[key(t, d)] = o / d["price"] - 1
        out.append((h["date"], day))
        prev = cur
    return out


def eq_curve(hist: list, opens=None) -> dict:
    """{data: indice} della curva EQUAL WEIGHT (base 100) da eq_returns."""
    idx, out = 100.0, {}
    for d, day in eq_returns(hist, opens):
        if day:
            idx *= 1 + sum(day.values()) / len(day)
        out[d] = idx
    return out


def capital_in(st: dict) -> float | None:
    """Capitale VERSATO, il denominatore del REAL: somma dei flow positivi (event-driven) o il capitale iniziale."""
    hist = st.get("history", [])
    if not hist:
        return None
    versato = sum(h["flow"] for h in hist if h.get("flow", 0) > 0)
    return versato or st.get("capital0", 10000.0)


def real_pct(st: dict) -> float | None:
    hist = st.get("history", [])
    if not hist:
        return None
    versato = sum(h["flow"] for h in hist if h.get("flow", 0) > 0)
    incassato = sum(-h["flow"] for h in hist if h.get("flow", 0) < 0)
    if versato == 0:                      # ribilanciati: nessun flow, usano il capitale iniziale
        if all(not h.get("value") for h in hist):
            return None                   # event-driven appena partito: ancora nessun capitale investito
        versato = st.get("capital0", 10000.0)
    if versato <= 0:
        return None
    return (hist[-1].get("value", 0.0) + incassato - versato) / versato * 100
