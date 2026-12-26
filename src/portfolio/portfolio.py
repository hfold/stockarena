"""
portfolio.py — Portafoglio concentrato progressivo (forward test dal vivo).

Strategia (decisa con l'utente):
  - Avvio: prime 5 del ranking FILTRATO, ~20% ciascuna del capitale iniziale.
  - Nuovo titolo entra in TOP-5 -> lo AGGIUNGO con liquidita' fresca = 20% del capitale
    INIZIALE (unita' di misura fissa). Il portafoglio cresce di numero nel tempo.
  - Ribilancio PESO: se un titolo supera +-REBAL_BAND di peso dal target -> lo riporto al
    target (i vincitori non esplodono, i nuovi si allineano). Poche vendite.
  - Uscita: un titolo scende sotto la TOP-15 -> VENDO. La liquidita' ricavata la reinvesto
    sul miglior TOP-5 che non ho gia'.
  Filtri di selezione (profilo momentum-quality): momentum>=70, growth>=60, quality>=50,
  lowrisk>=40, upside>=30. Piu' peso ai fattori robusti (momentum/growth/quality), meno
  all'upside analisti (il piu' rumoroso). Selettivi: ~5 titoli passano.

Forward test: parte OGGI, nessun look-ahead. Ogni run confronta il ranking attuale con lo
stato salvato e genera gli ORDINI (compra/vendi/ribilancia). Traccia il valore vs S&P 500.
Stato in portfolio_state.json (posizioni, prezzi/date acquisto, capitale, storico valore).

Uso:
  python portfolio.py            # esegue un "giorno" del forward test: ordini + aggiorna stato
  python portfolio.py --status   # mostra solo lo stato attuale, senza modificare
"""
import argparse
import datetime
import json
import os

import pandas as pd
import yfinance as yf

from src.paths import data
from src.rank import price_cache
from src.portfolio.perf import real_pct
RANKING = data("sp500_factor_ranking.csv")

CAPITAL0 = 10000.0       # capitale iniziale (EUR simbolici)
POSITION_SIZE = 0.20     # ogni posizione = 20% del capitale INIZIALE
TOP_ENTRY = 5            # entra chi e' nei primi 5 (del ranking filtrato)
TOP_EXIT = 15            # esce chi scende sotto i primi 15
REBAL_BAND = 0.05        # ribilancia il peso se si allontana oltre +-5% dal target

# PORTAFOGLI: stesse regole (5 titoli equal-weight, ribilancio +-5%, esci sotto top-15,
# +200 su nuovo top-5), DIVERSI solo per i FILTRI di selezione. Ognuno ha il suo stato-file.
#  - core:       BALANCED BEST (era BALANCED TOP 5): ranking Arena (per score) tra i titoli con TUTTI i fattori >= 30
#  - aggressive: soglie alte -> titoli piu' caldi (oggi tema memory/AI, concentrato)
PORTFOLIOS = [
    # core = BALANCED BEST: segue il ranking generale (score) tra i titoli SENZA punti deboli, cioe'
    # con TUTTI e 6 i fattori >= 30. Prima chiedeva solo momentum>=60 e lowrisk>=50, lasciando entrare
    # titoli scadenti su value/quality/growth/upside: col floor su tutti, REAL forward -1.6% -> +1.4%
    # (2 ribilanci). Soglia 20 troppo bassa (entrano NVDA/AVGO/UBER, -8%), da 50 in su qualificano 4-5
    # titoli. Allineato a FILTER_SPEC["core"] in export_portfolio.py (un test verifica che selezionino
    # gli stessi titoli).
    {"id": "core", "benchmark": "SPY",
     "filters": {"value_p": 30, "quality_p": 30, "momentum_p": 30, "lowrisk_p": 30,
                 "growth_p": 30, "upside_p": 30}},
    # aggressive: benchmark = SPY (mercato generale). I filtri non sono settoriali (soglie su
    # momentum/quality/growth/upside): che oggi sia tech-pesante e' un esito, non un vincolo, quindi
    # il metro giusto e' il mercato, non un ETF di settore.
    # 08/11: soglie nuove, allineate a FILTER_SPEC["aggressive"] (il limite di 3 per settore sta in rebuild_rebal)
    {"id": "aggressive", "benchmark": "SPY",
     "filters": {"quality_p": 70, "momentum_p": 70, "growth_p": 60, "upside_p": 30, "lowrisk_p": 20}},
    # smartmoney: titoli con un SEGNALE smart money FORTE (doppio segnale, o un politico
    # ammesso col track record migliore: non i singoli deboli) + almeno un pregio di VALORE/
    # POTENZIALE (val|ups>75) + almeno un CATALIZZATORE di trend/crescita (mom|grw>75).
    # Soglia su SMART_BONUS, cioe' il numero mostrato nella colonna SMART del ranking: prima
    # era sul grezzo (>=1.75), non leggibile dalla pagina — chi guardava non poteva verificare
    # perche' un titolo c'era o non c'era.
    # ERA >=8; portata a >=7 quando la scala del bonus e' passata da 6-10 a 5-10: con la
    # nuova formula un grezzo 2.0 (un politico dal track record migliore) da' +7 invece di
    # +8, e a soglia 8 restavano DUE soli candidati — non abbastanza per un portafoglio da 5
    # titoli. A 7 sono 14, cioe' lo stesso pool di prima.
    # soglie dei gruppi any portate da >75 (=>76) a >=71: con 76 qualificavano solo 4 titoli
    # (top-5 non pieno); a 71 entra anche TYL e il top-5 si riempie. smart_bonus>=7 resta.
    # Deve restare allineato a FILTER_SPEC["smartmoney"] in export_portfolio.py (un test lo verifica).
    {"id": "smartmoney", "benchmark": "SPY",
     # 12/11: smart >= 7 + value >= 30 + upside >= 30 (allineato a FILTER_SPEC["smartmoney"])
     "filters": lambda d: (d.smart_bonus >= 7) & (d.value_p >= 30) & (d.upside_p >= 30)},
    # smartdef: stesso segnale smart money (soglia 6, piu' larga) ma SOLO su titoli stabili
    # (lowrisk>=60). Allineato a FILTER_SPEC["smartdef"] in export_portfolio.py (un test lo verifica).
    {"id": "smartdef", "benchmark": "SPY",
     "filters": lambda d: (d.smart_bonus >= 6) & (d.lowrisk_p >= 60)},
]


def state_path(pid: str) -> str:
    return data(f"portfolio_state_{pid}.json")


def today() -> str:
    return datetime.date.today().isoformat()


def valuation_date(cache=None) -> str:
    """Data della CHIUSURA con cui il portafoglio viene valorizzato = ultima data del price
    cache, non il giorno in cui gira lo script.

    Prima lo storico usava today(): il punto veniva datato col giorno del RUN mentre i prezzi
    erano l'ultima chiusura disponibile. Due conseguenze sbagliate:
      - lanciando di SABATO nasceva un punto datato sabato coi prezzi di venerdi (un giorno
        di borsa chiusa nello storico);
      - lanciando in ritardo (o due volte in giorni diversi senza prezzi nuovi) lo stesso
        valore veniva scritto sotto due date diverse.
    Datando con la chiusura, un run a vuoto SOVRASCRIVE il punto esistente invece di
    inventarne uno nuovo: lo storico ha un punto per SEDUTA, che e' cio' che il grafico e il
    confronto col benchmark assumono."""
    if cache is None:
        cache = price_cache.load()
    if len(cache):
        return cache.index.max().date().isoformat()
    return today()


def _price_on(cache, tk: str, day: str) -> float | None:
    """Prezzo di `tk` alla chiusura di `day` (per ricostruire le sedute saltate).
    None se quel giorno non c'e' o il titolo non era quotato: il punto non viene inventato."""
    if cache is None or tk not in cache.columns:
        return None
    try:
        v = cache.at[pd.Timestamp(day), tk]
    except (KeyError, TypeError):
        return None
    return float(v) if pd.notna(v) else None


def price(tk: str, cache=None) -> float | None:
    """Ultimo prezzo dal PRICE CACHE (aggiornato dal refresh, immune ai glitch di rete).
    Fallback su yf .info solo se il titolo non e' nel cache (es. SPY prima del primo update)."""
    if cache is not None and tk in cache.columns:
        s = cache[tk].dropna()
        if len(s):
            return float(s.iloc[-1])
    try:
        info = yf.Ticker(tk).info
        return info.get("currentPrice") or info.get("regularMarketPrice")
    except Exception:
        return None


def load_state(pid: str) -> dict:
    path = state_path(pid)
    if os.path.exists(path):
        with open(path) as f:
            return json.load(f)
    return {"capital0": CAPITAL0, "cash": CAPITAL0, "positions": {}, "history": []}


def save_state(pid: str, st: dict):
    with open(state_path(pid), "w") as f:
        json.dump(st, f, indent=2)


def filtered_ranking(filters) -> pd.DataFrame:
    """filters: o un dict {colonna: soglia} (tutte in AND, col>=soglia), o una FUNZIONE
    d -> maschera booleana (per filtri con OR/logica complessa, es. smartmoney)."""
    d = pd.read_csv(RANKING)
    if callable(filters):
        d = d[filters(d)]
    else:
        for col, thr in filters.items():
            d = d[d[col] >= thr]
    return d.sort_values("score", ascending=False).reset_index(drop=True)


def portfolio_value(st: dict, prices: dict) -> float:
    val = st["cash"]
    for tk, pos in st["positions"].items():
        p = prices.get(tk) or pos["last_price"]
        val += pos["shares"] * p
    return val


def run_portfolio(pf: dict, cache, status_only: bool = False):
    """Esegue un 'giorno' di forward test per UN portafoglio (pf = {id, filters, benchmark})."""
    pid = pf["id"]
    bench = pf.get("benchmark", "SPY")
    d = filtered_ranking(pf["filters"])
    top_entry = list(d["ticker"].head(TOP_ENTRY))
    top_exit = set(d["ticker"].head(TOP_EXIT))
    st = load_state(pid)
    held = st["positions"]

    prices = {tk: price(tk, cache) for tk in set(top_entry) | set(held) | {bench}}
    missing = [tk for tk, p in prices.items() if p is None]
    if missing:
        raise RuntimeError(f"[{pid}] prezzo mancante per {missing}: il forward test userebbe "
                           f"dati vecchi. Controlla il price cache prima di procedere.")

    if status_only:
        val = portfolio_value(st, prices)
        print(f"=== {pid.upper()} (capitale iniziale EUR{st['capital0']:.0f}) ===")
        print(f"Valore: EUR{val:.2f}  ({(val/st['capital0']-1)*100:+.1f}%)  cash EUR{st['cash']:.2f}")
        for tk, pos in sorted(held.items(), key=lambda x: -x[1]["shares"] * (prices.get(x[0]) or x[1]["last_price"])):
            p = prices.get(tk) or pos["last_price"]; v = pos["shares"] * p
            print(f"  {tk:6} EUR{v:6.2f} ({v/val*100:4.1f}%)  @ EUR{p:.2f}"
                  f"  (comprato {pos['buy_date']} @ EUR{pos['buy_price']:.2f}, {(p/pos['buy_price']-1)*100:+.0f}%)")
        return

    orders = []
    target_eur = st["capital0"] * POSITION_SIZE
    flow = 0.0      # capitale entrato da fuori in questo run (versato, per il REAL)

    # PREZZI DI ESECUZIONE del ribilancio = APERTURA del primo giorno del mese (la seduta
    # valorizzata quando il ribilancio scatta). Modello (deciso con l'utente, coerente con gli
    # event-driven): il ribilancio si DECIDE sul ranking di fine mese (ultima chiusura del mese
    # prima) e si ESEGUE all'APERTURA del primo giorno nuovo, con un ordine. L'open di quel giorno
    # e' operabile (ordine market-on-open) e noto quando si opera -> niente look-ahead.
    # Fallback: se l'open manca, la chiusura della seduta precedente (comportamento storico).
    vdate0 = valuation_date(cache)        # seduta valorizzata = primo giorno del mese nuovo
    tickers_exec = set(top_entry) | set(held)
    opens = price_cache.ensure_opens([(tk, vdate0) for tk in tickers_exec]) \
        if tickers_exec else price_cache.load_opens()

    def _exec_price(tk):
        o = price_cache.open_price(opens, tk, vdate0)
        if o is not None:
            return o
        s = cache[tk].dropna() if tk in cache.columns else None   # fallback: chiusura prec.
        if s is None or len(s) < 2:
            return prices.get(tk)
        return float(s.iloc[-2])
    exec_px = {tk: _exec_price(tk) for tk in tickers_exec}

    # GATE MENSILE: le OPERAZIONI (esci/entra/ribilancia) girano solo il PRIMO giorno di mercato
    # del mese. Tengo i titoli >=1 mese -> immuni alle oscillazioni giornaliere (es. GOOGL esce
    # per un calo momentum ma a fine mese potrebbe rientrare -> venderlo/ricomprarlo = rumore +
    # commissioni). La VALORIZZAZIONE + storico restano giornalieri (il grafico avanza sempre).
    # Il mese e' quello della SEDUTA valorizzata (ultima chiusura), NON del giorno del run:
    # un run dell'1 ottobre di mattina valorizza ancora il 30 settembre (l'1 non e' chiuso),
    # e usando today() ribilanciava datando il punto 30/09 con le posizioni di ottobre ->
    # riscriveva il passato (look-ahead: GOOG->GOOGL comparso sul 30/09). Ancorando il gate
    # alla valuation_date, il ribilancio scatta quando la SEDUTA entra nel mese nuovo, coerente
    # con la data del punto storico.
    cur_month = valuation_date(cache)[:7]                     # mese della seduta valorizzata
    rebalance = st.get("last_rebalance") != cur_month         # nuovo mese dall'ultimo ribilancio
    # Gli ordini del ribilancio usano exec_px (chiusura della seduta PRECEDENTE): e' il prezzo
    # a cui si compra/vende all'apertura del primo giorno, gia' noto a fine mese. Il buy_date e'
    # quella seduta precedente, coerente col buy_price.
    exec_date = (cache.index[-2].date().isoformat()
                 if len(cache) >= 2 else valuation_date(cache))
    realized_add = 0.0   # profit REALIZZATO in questo ribilancio (vendite intere + aggiustamenti)
    if rebalance:
        # 1. USCITE: posseduti scesi sotto la top-15 -> vendi ai prezzi del giorno prima
        for tk in list(held):
            if tk not in top_exit:
                p = exec_px.get(tk) or held[tk]["last_price"]
                st["cash"] += held[tk]["shares"] * p
                # profit realizzato = quote vendute x (prezzo vendita - prezzo acquisto)
                realized_add += held[tk]["shares"] * (p - held[tk].get("buy_price", p))
                orders.append(f"VENDI {tk} (uscito dalla top-{TOP_EXIT})")
                del held[tk]

        # 2. ENTRATE/ACCUMULO: compra EUR{target_eur} su OGNI titolo nel top-5, ANCHE se gia'
        # posseduto (accumulo sui persistenti: un titolo costantemente forte accumula capitale,
        # +target_eur al mese finche' resta nel top-5). Deciso con l'utente: niente ribilancio di
        # peso verso 1/N -> i vincitori persistenti pesano di piu'.
        # CUSCINETTO: ogni acquisto attinge prima al `cash` (capitale incassato dalle vendite),
        # poi versa fresco solo lo scoperto. Se nel mese si vende piu' di quanto si compra, il cash
        # resta parcheggiato: ABBASSA il rischio (meno capitale esposto) ed e' una scelta reale.
        for tk in top_entry:
            p = exec_px.get(tk)
            if not p:
                continue
            amount = target_eur
            coperto = max(0.0, min(st["cash"], amount))
            flow += amount - coperto                 # scoperto = versamento fresco (versato del REAL)
            st["cash"] = max(0.0, st["cash"] - amount)
            add_shares = amount / p
            if tk in held:
                # accumulo: media il buy_price sulle quote vecchie + nuove
                old = held[tk]
                tot_shares = old["shares"] + add_shares
                old["buy_price"] = (old["shares"] * old.get("buy_price", p) + amount) / tot_shares
                old["shares"] = tot_shares
                old["last_price"] = p
                orders.append(f"ACCUMULA {tk}: +EUR{amount:.2f} @ EUR{p:.2f}")
            else:
                held[tk] = {"shares": add_shares, "buy_price": p,
                            "buy_date": exec_date, "last_price": p}
                orders.append(f"COMPRA {tk}: EUR{amount:.2f} @ EUR{p:.2f}")
        st["last_rebalance"] = cur_month
        if orders:
            # registro la DATA delle operazioni: da quel giorno in poi il portafoglio ha una
            # composizione diversa, e il backfill non deve ricostruire le sedute precedenti
            # con le posizioni nuove.
            rd = valuation_date(cache)
            st.setdefault("rebalances", [])
            if rd not in st["rebalances"]:
                st["rebalances"].append(rd)
                st["rebalances"].sort()

    # aggiorna sempre last_price (per la valorizzazione giornaliera)
    for tk, pos in held.items():
        pos["last_price"] = prices.get(tk) or pos["last_price"]

    # stato + storico: UN solo punto per SEDUTA. La data e' quella della CHIUSURA usata per
    # valorizzare (ultima nel price cache), NON il giorno del run: cosi' un run di sabato, o
    # un run ripetuto senza prezzi nuovi, SOVRASCRIVE il punto invece di crearne uno finto in
    # un giorno di borsa chiusa.
    vdate = valuation_date(cache)
    val = portfolio_value(st, prices)
    if flow:
        # capitale totale immesso finora: serve a mostrare "quanto ci ho messo" accanto al
        # rendimento, che di suo non lo dice piu'
        st["invested"] = round(st.get("invested", st["capital0"]) + flow, 2)
    # profit REALIZZATO cumulato: somma dei profit sulle vendite (uscite + ribilanci di peso)
    st["realized"] = round(st.get("realized", 0.0) + realized_add, 2)
    st["_last_val"] = val
    # COMPOSIZIONE CONGELATA nel punto: quali titoli, quante quote, a che prezzo. Cosi' il
    # dettaglio di una seduta passata resta quello vero anche dopo una rotazione — prima
    # l'export lo ricalcolava con le posizioni ATTUALI e, dopo un ribilancio, le sedute
    # vecchie avrebbero mostrato titoli che allora non c'erano.
    holds = []
    for tk, pos in st["positions"].items():
        p = prices.get(tk) or pos.get("last_price")
        if not p:
            continue
        holds.append({"ticker": tk, "shares": round(pos["shares"], 6),
                      "price": round(p, 4), "buy_price": round(pos.get("buy_price", p), 4)})
    point = {"date": vdate, "value": round(val, 2),
             "invested": round(st.get("invested", 0.0), 2),
             "realized": round(st.get("realized", 0.0), 2),
             "holdings": holds,
             "bench": prices.get(bench), "bench_ticker": bench}
    if flow:
        point["flow"] = round(flow, 2)
    # STORICO IMMUTABILE: un punto gia' scritto NON si riscrive.
    # Prima si cancellava sempre il punto con la stessa data e lo si ricreava. Su un giorno
    # di RIBILANCIO questo riscriveva il passato: il punto di quella seduta veniva rifatto
    # con le posizioni NUOVE, cioe' con titoli che quel giorno il portafoglio non aveva
    # ancora. Lo storico e' il forward test: se lo si riscrive non e' piu' una prova di
    # nulla.
    # L'unica sovrascrittura ammessa e' un rerun dello STESSO giorno SENZA ordini (es. il
    # cron parte due volte, o si rilancia dopo un errore): li' il punto e' solo una
    # rivalutazione degli stessi titoli con prezzi piu' freschi.
    esistente = next((h for h in st["history"] if h["date"] == vdate), None)
    if esistente is None:
        st["history"].append(point)
    elif not orders:
        st["history"] = [h for h in st["history"] if h["date"] != vdate]
        st["history"].append(point)
    else:
        # ribilancio su una data gia' storicizzata: il punto vecchio resta com'e' (fotografa
        # il portafoglio PRIMA delle operazioni). Le nuove posizioni entreranno nel punto
        # della prossima seduta.
        print(f"    NB punto {vdate} gia' presente: non riscritto (ordini eseguiti oggi)")

    # RECUPERO delle sedute saltate: se il run non gira per qualche giorno (cron fermo, PC
    # spento, run fallito) i punti mancanti restavano buchi PERMANENTI nello storico, anche
    # se i prezzi di quei giorni erano nel cache. Qui li ricostruisco valorizzando le
    # posizioni attuali alle chiusure di quelle sedute.
    # LIMITE: ricostruisco solo le sedute in cui il portafoglio aveva GIA' i titoli di ora,
    # cioe' quelle successive all'ultimo ribilancio. Prima della rotazione le posizioni erano
    # altre, e rivalutarle con quelle di oggi inventerebbe una storia mai avvenuta: meglio un
    # buco onesto. `rebalances` registra le date delle operazioni proprio per saperlo.
    if not orders and len(st["history"]) > 1 and len(cache):
        st["history"].sort(key=lambda h: h["date"])
        noti = {h["date"] for h in st["history"]}
        ultima_nota = max(noti)
        # non tocco nulla prima dell'ultimo ribilancio: li' il portafoglio era diverso
        reb = st.get("rebalances", [])
        prima = max([min(noti)] + [r for r in reb if r <= ultima_nota])
        mancanti = [d.date().isoformat() for d in cache.index
                    if prima < d.date().isoformat() < ultima_nota
                    and d.date().isoformat() not in noti]
        for gd in mancanti:
            gp = {tk: _price_on(cache, tk, gd) for tk in list(held) + [bench]}
            if any(gp.get(tk) is None for tk in held):
                continue                       # prezzi incompleti: non invento il punto
            gval = st["cash"] + sum(p["shares"] * gp[tk] for tk, p in held.items())
            # il backfill e' per sedute DOPO l'ultimo ribilancio: le posizioni sono le stesse di
            # oggi, quindi invested/realized/holdings sono noti e vanno inclusi (altrimenti la
            # tabella day-by-day mostra "-" su quel giorno).
            gholds = [{"ticker": tk, "shares": round(p["shares"], 6),
                       "price": round(gp[tk], 4), "buy_price": round(p.get("buy_price", gp[tk]), 4)}
                      for tk, p in held.items()]
            st["history"].append({"date": gd, "value": round(gval, 2),
                                  "invested": round(st.get("invested", 0.0), 2),
                                  "realized": round(st.get("realized", 0.0), 2),
                                  "holdings": gholds,
                                  "bench": gp.get(bench), "bench_ticker": bench,
                                  "backfilled": True})
        if mancanti:
            print(f"    recuperate {len(mancanti)} sedute mancanti: {', '.join(mancanti)}")

    st["history"].sort(key=lambda h: h["date"])
    save_state(pid, st)

    print(f"--- [{pid}] RUN {today()} (chiusura {vdate}) "
          f"({'; '.join(orders) if orders else 'in linea'}) ---")
    inv = st.get("invested", st["capital0"])
    print(f"    Rendimento {real_pct(st) or 0.0:+.2f}% (REAL)  valore EUR{val:.2f}  "
          f"investito EUR{inv:.0f}  pos {len(held)}  vs {bench}")


def main(status_only: bool = False):
    # tutti i ticker di tutti i portafogli + i benchmark, in un solo price cache condiviso
    # LEGGE il cache, NON lo aggiorna: il cache lo aggiorna SOLO il refresh completo (scarica
    # tutti i 503 insieme -> sempre allineati). Aggiornarlo qui per pochi ticker disallineerebbe
    # il checkpoint (era il bug: max(date) globale saltava giorni per gli altri ticker).
    cache = price_cache.load()
    for pf in PORTFOLIOS:
        run_portfolio(pf, cache, status_only=status_only)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--status", action="store_true", help="mostra solo lo stato, senza ordini")
    args = ap.parse_args()
    main(status_only=args.status)
