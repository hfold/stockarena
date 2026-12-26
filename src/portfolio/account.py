"""
account.py — CONTO del sito (21/12, la regola scelta per Darwinex Zero): $100.000 virtuali; a ogni ingresso o uscita
META' del capitale (FRACTION) viene divisa in parti uguali fra le posizioni aperte, l'altra meta' resta in cassa.
Sostituisce REAL (rendimento sui EUR2000 versati a ogni ingresso) ed EQUAL WEIGHT (media semplice dei titoli).

Le operazioni vengono dalla storia del motore (gli `holdings` di ogni seduta), quindi i segnali restano quelli di
sempre: si entra al prezzo d'acquisto (l'apertura), si esce all'apertura della prima seduta in cui il titolo non c'e'
piu', si valuta alla chiusura. Quando entra o esce un titolo, quelli gia' in portafoglio vengono riportati alla nuova
quota all'apertura. Nessun costo, frazioni di azione ammesse.

Accanto al conto, la media delle OPERAZIONI (trade_stats): rendimento di ogni giro dall'ingresso all'uscita (le aperte
all'ultima chiusura) contro il benchmark comprato e venduto negli stessi giorni.
"""
CAPITAL = 100_000.0
FRACTION = 0.5


def _by_date(hist: list) -> list:
    """Un punto per seduta (l'ultimo, se il motore ha girato piu' volte lo stesso giorno), in ordine di data."""
    out = {}
    for h in hist:
        out[h["date"]] = h
    return [out[d] for d in sorted(out)]


def open_pairs(hist: list) -> list:
    """(ticker, data) delle aperture che servono al conto: in ogni seduta in cui cambia la composizione, tutti i
    titoli tenuti il giorno prima (chi esce si vende all'apertura, chi resta si riporta alla quota all'apertura)."""
    pairs, prev = [], set()
    for h in _by_date(hist):
        cur = {x["ticker"] for x in h.get("holdings") or []}
        if cur != prev:
            pairs += [(t, h["date"]) for t in prev]
        prev = cur
    return pairs


def simulate(hist: list, open_px, capital: float = CAPITAL, frac: float = FRACTION) -> dict:
    """Conto da `capital` sugli ingressi e le uscite di `hist`. open_px(ticker, data) -> apertura o None.

    rows: per seduta {date, equity, invested, cash, realized, holdings: [{ticker, shares, price, buy_price, value}],
          sold: [{ticker, shares, price (vendita all'apertura), prev (chiusura di ieri), buy_price}] (25/12)}
    trades: per giro {ticker, in, out (None se aperto), pnl in dollari}; la somma dei pnl e' equity finale - capitale.
    """
    cash, realized = capital, 0.0
    pos = {}                                   # ticker -> {sh, last, bp, in, pnl}
    trades, rows = [], []
    for h in _by_date(hist):
        d = h["date"]
        cur = {x["ticker"]: x for x in h.get("holdings") or []}
        outs = [t for t in pos if t not in cur]
        ins = [t for t in cur if t not in pos and (cur[t].get("buy_price") or cur[t].get("price"))]
        sold = []
        for t in outs:                         # vendita all'apertura
            p = pos.pop(t)
            px = open_px(t, d) or p["last"]
            sold.append({"ticker": t, "shares": p["sh"], "price": px, "prev": p["last"], "buy_price": p["bp"]})
            p["pnl"] += p["sh"] * (px - p["last"])
            cash += p["sh"] * px
            realized += p["pnl"]
            trades.append({"ticker": t, "in": p["in"], "out": d, "pnl": p["pnl"]})
        if ins or outs:
            names = list(pos) + ins
            if names:
                pxs = {t: (open_px(t, d) or p["last"]) for t, p in pos.items()}
                for t in ins:
                    pxs[t] = cur[t].get("buy_price") or cur[t].get("price")
                for t, p in pos.items():       # chiusura di ieri -> apertura di oggi
                    p["pnl"] += p["sh"] * (pxs[t] - p["last"])
                    p["last"] = pxs[t]
                equity = cash + sum(p["sh"] * p["last"] for p in pos.values())
                tgt = equity * frac / len(names)
                for t in ins:
                    pos[t] = {"sh": 0.0, "last": pxs[t], "bp": pxs[t], "in": d, "pnl": 0.0}
                for t in names:                # ognuno alla stessa quota
                    new = tgt / pxs[t]
                    cash -= (new - pos[t]["sh"]) * pxs[t]
                    pos[t]["sh"] = new
        for t, p in pos.items():               # valutazione alla chiusura
            c = cur[t].get("price") or p["last"]
            p["pnl"] += p["sh"] * (c - p["last"])
            p["last"] = c
        inv = sum(p["sh"] * p["last"] for p in pos.values())
        rows.append({"date": d, "equity": cash + inv, "invested": inv, "cash": cash, "realized": realized,
                     "holdings": [{"ticker": t, "shares": p["sh"], "price": p["last"], "buy_price": cur[t].get("buy_price"),
                                   "value": p["sh"] * p["last"]} for t, p in pos.items()], "sold": sold})
    trades += [{"ticker": t, "in": p["in"], "out": None, "pnl": p["pnl"]} for t, p in pos.items()]
    return {"capital": capital, "frac": frac, "rows": rows, "trades": trades}


def trade_stats(items: list) -> dict | None:
    """Media delle operazioni: items [{ret, bret, open}] in percento (bret = benchmark negli stessi giorni).
    n tutte (aperte comprese, all'ultima chiusura), open quante ancora aperte; avg, bench, extra = medie;
    win = % in utile, beat = % sopra il benchmark."""
    xs = [x for x in items if x.get("ret") is not None]
    if not xs:
        return None
    both = [x for x in xs if x.get("bret") is not None]
    mean = lambda v: round(sum(v) / len(v), 2) if v else None
    return {"n": len(xs), "open": sum(1 for x in xs if x.get("open")),
            "avg": mean([x["ret"] for x in xs]),
            "bench": mean([x["bret"] for x in both]),
            "extra": mean([x["ret"] - x["bret"] for x in both]),
            "win": round(100 * sum(1 for x in xs if x["ret"] > 0) / len(xs)),
            "beat": round(100 * sum(1 for x in both if x["ret"] > x["bret"]) / len(both)) if both else None}
