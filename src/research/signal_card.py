"""
signal_card.py — Scheda di valutazione di uno o piu' titoli a una data (24/12/2026).

Raccoglie in modo deterministico, con i soli dati noti alla data (niente look-ahead), quello che serve alla checklist
della skill VALUTA TITOLI: perche' il settore e' sceso, se il titolo segue il settore, quanto del calo e' suo, come
si muovono i target degli analisti, fattori, bilanci, risultati in arrivo, macrotema, smart money, notizie. I numeri li
calcola lo script; il giudizio sulle notizie (calo passeggero o strutturale) resta al modello che legge la scheda.

Checklist (voci e soglie, punto di partenza da verificare sullo storico):
  A  settore: ETF del settore a 1 mese contro SPY, RSI14 e z-score a 20 sedute, brief del giorno
  B  legame: correlazione e beta a 60 sedute verso l'ETF; correlazione < 0.4 = avviso
  C  calo proprio: rendimento a 1 mese - beta x ETF; sotto -10 punti = avviso (cercare la notizia)
  D  analisti: target medio contro 20 sedute prima; taglio oltre il 5% = avviso
  E  fattori: posizione nel ranking o qualita' nel 10% peggiore dell'S&P = AVVISO; BLOCCO solo nel profilo quality (25/12,
     deciso con l'utente: prima era un blocco ovunque; sono fattori da pesare, da soli non scartano)
  F  bilanci: giudizio del controllo bilanci alla data; diluizione oltre il 5% l'anno = avviso (criteri di oggi: non esiste
     lo storico dei singoli criteri). REVISORE E CONTI RIEMESSI (25/12, deciso con l'utente; era un BLOCCO per entrambi):
     dall'archivio data/audit_events.csv, solo i depositi fino alla data del segnale (prima si leggevano i criteri di oggi:
     CFG e MKC risultavano bloccati anche prima del loro 8-K). Riemissione (8-K 4.02) nei 12 mesi prima = AVVISO, piu'
     vecchia (fino a 3 anni) = informazione; cambio di revisore (8-K 4.01) = informazione, di solito routine (conta se il
     revisore si e' dimesso o c'erano contrasti, da leggere nell'8-K). Studio 2014-26 su 88 eventi dei membri attuali: dopo
     un cambio di revisore il titolo non fa peggio del mercato (mediana +2.0/+2.5 punti a 3/6 mesi); dopo una riemissione
     al massimo un segnale negativo a 6-12 mesi su pochi casi; gli 11 titoli scartati dal blocco nei giri da ottobre hanno
     fatto +3.7 punti su SPY (8 su 11 positivi)
  G  calendario: risultati entro il periodo di possesso = AVVISO (data annunciata o stimata a +91 giorni). Era un blocco
     fino al 24/12: la finestra e' il massimo del giro (21 sedute, ~30 giorni) ma un giro dura in mediana 9 sedute, e
     sui giri da settembre il blocco non ha protetto da niente (APP rimandato, +54% nel giro)
  H  macrotema (24/12): per i temi di web/themes.json che contengono il ticker, se il tema e' ANALIZZATO la scheda riporta
     cosa dice l'analisi alla data del segnale (memoria: fase del ciclo nel mese prima e cosa e' successo un anno dopo
     quella fase); se e' VUOTO chiede una ricerca (livello 'todo', con la domanda del tema): chi valuta la fa (archivio
     notizie fino al giorno del segnale; ricerca web solo per le valutazioni in tempo reale) e la scrive nella valutazione
     (theme_it / theme_en). Il solo nome del tema non serviva a niente.
  I  smart money: smart_bonus del ranking > 0 = a favore
  L  insieme: correlazione a 60 sedute fra i candidati; sopra 0.7 = stesso motore = AVVISO L su entrambi (25/12, chiesto
     dall'utente: niente doppia esposizione sulla stessa scommessa). Se entrano nello stesso giro si compra solo il piu'
     adatto alla tesi, l'altro SCARTA; se restano due COMPRA, il portafoglio compra solo quello col punteggio piu' alto
     (evaluations.same_bet_drops). SOLO fra titoli dello stesso giro: le posizioni gia' aperte non contano (25/12, utente)

PROFILI (24/12): la checklist segue la tesi del portafoglio che si sta controllando (--profile).
  sectorrebound   SECTOR REBOUND UPSIDE: si scommette sul rimbalzo del SETTORE -> B e C contano (un titolo che non
                  segue il settore o che crolla per conto suo e' un'altra scommessa).
  contrarian_aggr MOMENTUM PULLBACK: si scommette che un titolo in TREND forte riprenda dopo uno storno -> B e C non
                  contano (il settore non c'entra); contano invece
                  P  storno vero: meno dell'8% dal massimo e niente calo nel mese = avviso (fuori dall'idea del portafoglio)
                  T  trend: rendimento a 12 mesi <= 0 = avviso (non e' uno storno dentro un trend)
                  R  calo dopo i conti (ultimi risultati nei 10 giorni prima): informazione, NON un difetto: e' il caso
                     tipico del portafoglio, conta se l'azienda resta sana (qualita', bilanci, target)
                  G  risultati nel periodo: solo informazione (in 2 mesi ci sono quasi sempre)
  quality         QUALITY (25/12): le aziende piu' solide, tenute 2 mesi -> B e C non contano; contano
                  Q  qualita' vera: patrimonio netto negativo o nullo all'ultimo bilancio depositato = avviso (ROE e
                     rendimento sul capitale gonfiati dai riacquisti a debito, la qualita' misurata non dice la solidita')
                  W  peggioramento: prezzo -15% o peggio in 3 mesi = avviso (il mercato vede qualcosa che i bilanci non
                     mostrano ancora); crescita nel 10% peggiore = avviso
                  V  prezzo: valore nel 10% peggiore = avviso (qualita' pagata troppo)
                  R, G solo informazione
  postearning     SMART POST EARNING (25/12): chi sa (dirigenti, la societa' col buyback) compra subito dopo i conti ->
                  B e C non contano; contano
                  S  chi compra: acquisti dei dirigenti nei 30 giorni (Form 4) e annunci di buyback nei 30 giorni con la
                     quota della capitalizzazione; buyback sotto l'1% = avviso (importo piccolo o letto male dal
                     comunicato: verificarlo nelle notizie); nessuna fonte trovata = avviso
                  K  reazione ai conti: titolo contro SPY dalla chiusura prima dei risultati al segnale; -5 punti o peggio
                     = avviso (chi sa compra ma il mercato ha venduto i conti)
                  G  solo informazione (si tiene finche' dura il segnale, fino a 3 mesi)
  regime          SECTOR MOMENTUM VALUE (25/12): i 2 titoli piu' ECONOMICI di ognuno dei 3 settori col momentum 12-1 piu'
                  alto -> la scommessa e' il settore in trend, il prezzo basso e' il margine: B conta (un titolo che non
                  segue il settore e' un'altra scommessa); C solo informazione come in regime_dip (25/12); conta poi che
                  non sia una trappola
                  Y  trappola del valore: prezzo -15% o peggio in 3 mesi = avviso (e' economico perche' sta cadendo);
                     crescita nel 10% peggiore = avviso (utili o ricavi che si restringono)
                  G  solo informazione (si tiene finche' resta scelto, in genere piu' mesi)
  regime_dip      SECTOR MOMENTUM DIP (25/12): nei 3 settori piu' forti, i titoli piu' SOLIDI scesi nell'ultimo mese ->
                  B conta (il titolo deve seguire il settore che lo riporta su); C solo informazione: il calo proprio e'
                  un difetto solo se le notizie ne danno una causa che cambia l'azienda, senza causa e' rumore (25/12);
                  Q  qualita' vera come in QUALITY (patrimonio netto negativo = avviso)
                  P  storno: calo nel mese e dal massimo, solo informazione
                  R  calo sui propri conti (risultati nei 10 giorni prima): informazione, da leggere nelle notizie
                  G  solo informazione
  aggressive      STRONG MOMENTUM (25/12): i primi 5 per score fra i titoli in crescita veloce dentro un trend forte
                  (momentum >= 70, qualita' >= 70, crescita >= 60, upside >= 30, basso rischio >= 20, max 3 per settore),
                  tenuti finche'
                  restano fra i primi 15 -> B e C non contano (il settore non c'entra); contano
                  M  trend vivo: -20% o peggio dal massimo o -15% o peggio nel mese = avviso (il trend si sta rompendo)
                  X  corsa verticale: +60% o piu' in 3 mesi o +30% o piu' nel mese = avviso (gia' tutto nel prezzo)
                  U  prezzo sopra il target medio degli analisti = avviso (l'upside del ranking e' vecchio o finito)
                  R  calo dopo i conti dei 10 giorni prima = informazione: leggere se la crescita regge
                  G  solo informazione (si tiene mesi, i conti ci sono quasi sempre)
  contrarian      CONTRARIAN (25/12): titoli ECONOMICI, stabili e ancora in crescita (value >= 60, basso rischio >= 60,
                  crescita >= 40) scesi a 3 mesi, i 5 piu' scontati, tenuti 2 mesi -> si scommette sul rimbalzo del
                  TITOLO (ritorno alla media), non del settore: B non conta; C solo informazione (il calo e' l'ingresso:
                  conta solo se le notizie mostrano una causa che cambia l'azienda). Il rischio e' la trappola del valore
                  e si legge nelle notizie, non in altre soglie (lo studio del portafoglio: ogni filtro aggiunto peggiorava)
                  Z  sconto: calo a 3 mesi, nel mese e dal massimo, solo informazione (ancora in caduta veloce = da leggere)
                  Q  qualita' vera come in QUALITY (patrimonio netto negativo = avviso: basso rischio e valore misurati male)
                  R  calo dopo i conti dei 10 giorni prima = informazione: guidance tagliata o domanda che cala = trappola,
                     trimestre debole con prospettive intatte = occasione
                  G  solo informazione (in 2 mesi i conti ci sono quasi sempre)
  aievents        AI SHAREHOLDER (25/12): un 8-K FUORI dalla trimestrale con soldi restituiti agli azionisti (buyback nuovo,
                  dividendo aumentato) o una guidance migliore, tenuto 10 sedute -> B e C non contano; contano
                  A  cosa annuncia il comunicato (aspetti e frase letti dal modello sugli 8-K della settimana): da verificare
                     che sia nuovo e grande, non il rinnovo di routine o il dividendo alzato come ogni anno
                  S  buyback nei 10 giorni con la quota della capitalizzazione; sotto l'1% = avviso
                  K  reazione: titolo contro SPY dalla chiusura prima del comunicato al segnale; +8 punti o piu' = avviso
                     (la notizia e' gia' in buona parte nel prezzo)
                  G  risultati dentro le 10 sedute = avviso (un altro evento muove il prezzo nel periodo)
                  P  crollo prima dell'annuncio (1 mese <= -10%): informazione, NON un difetto (25/12, deciso con l'utente).
                     Buyback dell'archivio da marzo 2026: dopo un crollo di 10+ punti su SPY nel mese, +2.3 punti su SPY a 10
                     sedute, 71% positivi (21 casi) contro -2.4 e -1.0 degli altri; i candidati gia' saliti -1.9 (vedi K)

Uso:
  python -m src.research.signal_card COIN HOOD COF --date 2026-12-15
  python -m src.research.signal_card --portfolio sectorrebound            # ultimo giro, alla data del segnale
  python -m src.research.signal_card COIN --date 2026-12-15 --json out.json
"""
import argparse
import json
import os
import re

import numpy as np
import pandas as pd

from src.paths import data, ROOT_DIR
from src.rank import price_cache
from src.portfolio.sector_etf_portfolio import ETF_SECTOR

SECTOR_ETF = {v: k for k, v in ETF_SECTOR.items()}
HOLD = 21                 # sedute di possesso massimo (come i portafogli event-driven)
PROFILES = {
    "sectorrebound": {"name": "SECTOR REBOUND UPSIDE", "hold": 21,
                      "thesis": "rimbalzo del SETTORE in ipervenduto: conta che il titolo segua il settore e che il calo non sia "
                                "tutto suo; esce quando l'RSI dell'ETF torna sopra 50 o dopo 21 sedute"},
    "contrarian_aggr": {"name": "MOMENTUM PULLBACK", "hold": 42,
                        "thesis": "un titolo in TREND forte che riprende dopo uno storno: conta che lo storno sia vero, che il "
                                  "trend a 12 mesi regga e che l'azienda resti sana; un crollo sui propri conti e' il caso tipico, "
                                  "non un difetto; il settore non c'entra; tenuto 2 mesi"},
    "quality": {"name": "QUALITY", "hold": 42,
                "thesis": "le aziende piu' SOLIDE dell'S&P (qualita' piu' alta fra quelle a basso rischio), tenute 2 mesi: conta "
                          "che la qualita' sia vera (non gonfiata da un patrimonio negativo o da voci straordinarie) e che "
                          "l'azienda non stia peggiorando (conti, target, prezzo che crolla); il prezzo pagato conta poco ma "
                          "un multiplo estremo e' un avviso; il settore non c'entra"},
    "postearning": {"name": "SMART POST EARNING", "hold": 63,
                    "thesis": "chi SA (dirigenti con soldi propri, la societa' con un buyback nuovo e grande) compra subito "
                              "dopo i conti: conta che l'acquisto sia vero e significativo (non un piano di routine o un "
                              "importo letto male) e che i conti siano stati buoni; se il mercato li ha venduti la scommessa "
                              "e' piu' debole; si tiene finche' dura il segnale (fino a 3 mesi), il settore non c'entra"},
    "regime": {"name": "SECTOR MOMENTUM VALUE", "hold": 21,
               "thesis": "i 3 settori col momentum 12-1 piu' alto e dentro ognuno i 2 titoli piu' ECONOMICI: la scommessa e' "
                         "il settore in trend, il prezzo basso il margine; conta che il titolo segua il settore e che sia "
                         "economico per un motivo passeggero, non una trappola (utili che si restringono, target tagliati, "
                         "prezzo che scende da mesi); si tiene finche' resta fra i 2 piu' economici del settore"},
    "regime_dip": {"name": "SECTOR MOMENTUM DIP", "hold": 21,
                   "thesis": "nei 3 settori col momentum 12-1 piu' alto, i titoli piu' SOLIDI (qualita') scesi nell'ultimo mese: "
                             "un titolo di qualita' che storna dentro un settore in trend tende a riprenderlo; conta che segua "
                             "il settore, che lo storno sia passeggero (non una notizia che cambia l'azienda) e che la qualita' "
                             "sia vera; si tiene finche' resta selezionato (se recupera lo storno esce)"},
    "aggressive": {"name": "STRONG MOMENTUM", "hold": 42,
                   "thesis": "i titoli in CRESCITA veloce dentro un trend forte (momentum, crescita e upside alti), i primi 5 "
                             "per score, tenuti finche' restano fra i primi 15: conta che il trend sia vivo (vicino ai massimi, "
                             "non in rottura), che la crescita sia vera (conti e previsioni che salgono, target non tagliati) e "
                             "che non sia una corsa verticale gia' tutta nel prezzo; il settore non c'entra"},
    "contrarian": {"name": "CONTRARIAN", "hold": 42,
                   "thesis": "aziende ECONOMICHE, stabili e ancora in crescita che il mercato ha punito negli ultimi 3 mesi, "
                             "comprate per il rimbalzo (ritorno alla media) e tenute 2 mesi: conta che il calo sia passeggero "
                             "(paura del mercato, settore fuori moda, trimestre debole) e non una trappola del valore (guidance "
                             "tagliata, domanda o margini che si restringono, debito, indagini, target tagliati); il settore non "
                             "c'entra: la scommessa e' sul titolo"},
    "aievents": {"name": "AI SHAREHOLDER", "hold": 10,
                 "thesis": "una societa' annuncia da sola, fuori dalla trimestrale, soldi restituiti agli azionisti (buyback "
                           "nuovo, dividendo aumentato) o una guidance migliore: conta che l'annuncio sia vero e significativo "
                           "(non il rinnovo di routine, non il dividendo alzato come ogni anno, non un importo piccolo o letto "
                           "male) e che il mercato non l'abbia gia' prezzato; un titolo crollato prima dell'annuncio NON e' un "
                           "difetto (la societa' compra le proprie azioni a sconto); si tiene 10 sedute, il settore non c'entra"},
}
DIP_MIN, DIP_1M = -8.0, -3.0
QUAL_DROP_3M = -15.0      # QUALITY: calo a 3 mesi che segnala un peggioramento
BB_PCT_MIN = 1.0          # SMART POST EARNING: buyback sotto l'1% della capitalizzazione = da verificare
REACT_MIN = -5.0          # SMART POST EARNING: titolo - SPY dai conti al segnale
VALUE_DROP_3M = -15.0     # SECTOR MOMENTUM VALUE: calo a 3 mesi da trappola del valore
MOM_FROM_HIGH, MOM_DROP_1M = -20.0, -15.0     # STRONG MOMENTUM: trend in rottura
EXT_3M, EXT_1M = 60.0, 30.0                    # STRONG MOMENTUM: corsa verticale
PRICED_IN = 8.0           # AI SHAREHOLDER: titolo - SPY dal comunicato al segnale oltre cui la notizia e' gia' nel prezzo    # MOMENTUM PULLBACK: storno vero = almeno -8% dal massimo oppure calo nel mese oltre -3%
CORR_MIN = 0.4
RESID_MAX = -10.0         # punti
TARGET_CUT = -5.0         # %
DILUTION_MAX = 5.0        # % l'anno
PAIR_CORR = 0.7
BOTTOM = 0.10             # 10% peggiore del ranking


# ───────────── calcoli puri (testati) ─────────────
def _ret(s: pd.Series, n: int):
    s = s.dropna()
    return None if len(s) <= n else float((s.iloc[-1] / s.iloc[-1 - n] - 1) * 100)


def price_stats(px: pd.Series, etf: pd.Series, n_corr: int = 60) -> dict:
    """Serie di chiusura gia' tagliate alla data. Rendimenti 1/3/12 mesi, distanza dal massimo a 52 settimane,
    correlazione e beta a n_corr sedute verso l'ETF, calo proprio a 1 mese = titolo - beta x ETF."""
    px, etf = px.dropna(), etf.dropna()
    out = {"price": round(float(px.iloc[-1]), 2), "ret_1m": _ret(px, 21), "ret_3m": _ret(px, 63), "ret_12m": _ret(px, 252),
           "from_high": float((px.iloc[-1] / px.iloc[-252:].max() - 1) * 100)}
    r = pd.concat([px.pct_change(fill_method=None), etf.pct_change(fill_method=None)], axis=1, keys=["s", "e"], sort=True).dropna().iloc[-n_corr:]
    if len(r) >= 20 and r["e"].var() > 0:
        out["corr"] = float(r["s"].corr(r["e"]))
        out["beta"] = float(r["s"].cov(r["e"]) / r["e"].var())
        e1 = _ret(etf, 21)
        out["resid_1m"] = None if out["ret_1m"] is None or e1 is None else out["ret_1m"] - out["beta"] * e1
    return {k: (round(v, 2) if isinstance(v, float) else v) for k, v in out.items()}


def target_change(hist: pd.DataFrame, d: str, n: int = 20) -> dict:
    """hist: righe di un titolo (date, target_price, n_analysts, upside) gia' tagliate alla data."""
    h = hist.dropna(subset=["target_price"]).sort_values("date")
    if h.empty:
        return {}
    now = h.iloc[-1]
    out = {"target": round(float(now["target_price"]), 2), "upside": round(float(now["upside"]) * 100, 1),
           "n_analysts": int(now["n_analysts"]) if pd.notna(now["n_analysts"]) else None, "asof": now["date"]}
    if len(h) > n:
        then = h.iloc[-1 - n]
        out["target_chg"] = round(float((now["target_price"] / then["target_price"] - 1) * 100), 1)
        out["target_from"] = then["date"]
    return out


def next_earnings(dates: pd.DataFrame, d: str, hold: int = HOLD) -> dict:
    """dates: righe (date, kind) di un titolo viste fino alla data. Prossima data annunciata dopo d, altrimenti
    stimata come ultima passata + 91 giorni. in_window = cade entro hold sedute (~ hold*7/5 giorni)."""
    dd = pd.Timestamp(d)
    ds = sorted(pd.to_datetime(dates["date"]).unique())
    fut = [x for x in ds if x > dd]
    past = [x for x in ds if x <= dd]
    if fut:
        nx, est = fut[0], False
    elif past:
        nx, est = past[-1] + pd.Timedelta(days=91), True
        while nx <= dd:
            nx += pd.Timedelta(days=91)
    else:
        return {}
    end = dd + pd.Timedelta(days=int(hold * 7 / 5) + 1)
    return {"date": nx.strftime("%Y-%m-%d"), "estimated": est, "in_window": bool(nx <= end),
            "last": past[-1].strftime("%Y-%m-%d") if past else None}


def checks(c: dict, n_ranked: int, profile: str = "sectorrebound") -> list:
    """Esito della checklist per la scheda c: [(livello, voce, testo)], livello in block / warn / plus / info / todo.
    profile: il portafoglio che si controlla (PROFILES): cambia quali voci contano."""
    out = []
    ps, f, t, e, b = c.get("prices", {}), c.get("factors", {}), c.get("target", {}), c.get("earnings", {}), c.get("business", {})
    mp = profile == "contrarian_aggr"
    other = profile in ("quality", "postearning", "aievents", "aggressive")      # profili in cui il settore non c'entra
    if profile == "aggressive":
        fh, r1, r3 = ps.get("from_high"), ps.get("ret_1m"), ps.get("ret_3m")
        if (fh is not None and fh <= MOM_FROM_HIGH) or (r1 is not None and r1 <= MOM_DROP_1M):
            out.append(("warn", "M", f"trend in rottura: {_f(fh)}% dal massimo, {_f(r1)}% nel mese"))
        elif fh is not None:
            out.append(("info", "M", f"trend: {_f(ps.get('ret_12m'))}% in 12 mesi, {fh:+.1f}% dal massimo"))
        if (r3 is not None and r3 >= EXT_3M) or (r1 is not None and r1 >= EXT_1M):
            out.append(("warn", "X", f"corsa verticale: {_f(r3)}% in 3 mesi, {_f(r1)}% nel mese: in buona parte gia' nel prezzo"))
        if t.get("upside") is not None and t["upside"] < 0:
            out.append(("warn", "U", f"prezzo sopra il target medio degli analisti ({t['upside']:+.1f}%)"))
        if e.get("last") and 0 <= (pd.Timestamp(c.get("date", e["last"])) - pd.Timestamp(e["last"])).days <= 10 and (r1 or 0) < 0:
            out.append(("info", "R", f"calo dopo i conti del {e['last']}: leggere se la crescita regge"))
    if profile == "contrarian":
        out.append(("info", "Z", f"sconto: {_f(ps.get('ret_3m'))}% in 3 mesi, {_f(ps.get('ret_1m'))}% nel mese, "
                    f"{_f(ps.get('from_high'))}% dal massimo"))
        eq = c.get("equity") or {}
        if eq.get("equity") is not None and eq["equity"] <= 0:
            out.append(("warn", "Q", f"patrimonio netto negativo ({eq['equity'] / 1e9:+.1f} miliardi al {eq['end']}): basso rischio e "
                        "valore misurati male, lo sconto puo' essere debito"))
        if e.get("last") and 0 <= (pd.Timestamp(c.get("date", e["last"])) - pd.Timestamp(e["last"])).days <= 10 and (ps.get("ret_1m") or 0) < 0:
            out.append(("info", "R", f"calo dopo i conti del {e['last']}: guidance tagliata o domanda che cala = trappola, "
                        "trimestre debole con prospettive intatte = occasione"))
    if profile == "regime":
        r3 = ps.get("ret_3m")
        if r3 is not None and r3 <= VALUE_DROP_3M:
            out.append(("warn", "Y", f"prezzo {r3:+.1f}% in 3 mesi: economico perche' sta cadendo, possibile trappola del valore"))
        if f.get("growth_p") is not None and f["growth_p"] <= BOTTOM * 100:
            out.append(("warn", "Y", f"crescita nel 10% peggiore ({f['growth_p']:.0f}): utili o ricavi che si restringono"))
    if profile == "regime_dip":
        eq = c.get("equity") or {}
        if eq.get("equity") is not None and eq["equity"] <= 0:
            out.append(("warn", "Q", f"patrimonio netto negativo ({eq['equity'] / 1e9:+.1f} miliardi al {eq['end']}): la qualita' "
                        "misurata e' gonfiata dai riacquisti a debito"))
        out.append(("info", "P", f"storno: {_f(ps.get('ret_1m'))}% nel mese, {_f(ps.get('from_high'))}% dal massimo"))
        if e.get("last") and 0 <= (pd.Timestamp(c.get("date", e["last"])) - pd.Timestamp(e["last"])).days <= 10 and (ps.get("ret_1m") or 0) < 0:
            out.append(("info", "R", f"calo dopo i conti del {e['last']}: leggere nelle notizie se cambia l'azienda o e' passeggero"))
    if profile == "aievents":
        for a in (c.get("release") or [])[:3]:
            out.append(("info", "A", f"comunicato del {a['day']}: {a['text']}"))
        if not c.get("release"):
            out.append(("warn", "A", "nessun comunicato letto nei giorni del segnale: fonte da capire"))
        for x in (c.get("smart") or {}).get("buybacks") or []:
            pct = x.get("pct_mcap")
            if pct is not None and pct < BB_PCT_MIN:
                out.append(("warn", "S", f"buyback del {x['filed']} di {x['musd']:,.1f} milioni = {pct:.2f}% della capitalizzazione: "
                            "importo piccolo o letto male"))
            else:
                out.append(("info", "S", f"buyback del {x['filed']}: {x['musd']:,.0f} milioni"
                            + (f" ({pct:.1f}% della capitalizzazione)" if pct is not None else "")))
        r1 = ps.get("ret_1m")
        if r1 is not None and r1 <= -10:
            out.append(("info", "P", f"crollo prima dell'annuncio ({r1:+.1f}% nel mese): non e' un difetto, la societa' compra le proprie "
                        "azioni a sconto (dopo un crollo i buyback hanno reso un po' di piu' a 10 sedute)"))
        rx = c.get("reaction") or {}
        if rx.get("rel") is not None:
            lv = "warn" if rx["rel"] >= PRICED_IN else "info"
            out.append((lv, "K", f"dal {rx['earn']} al segnale: titolo {rx['ret']:+.1f}%, SPY {rx['spy']:+.1f}% ({rx['rel']:+.1f} punti)"
                        + (": la notizia e' gia' in buona parte nel prezzo" if lv == "warn" else "")))
    if profile == "quality":
        eq = c.get("equity") or {}
        if eq.get("equity") is not None and eq["equity"] <= 0:
            out.append(("warn", "Q", f"patrimonio netto negativo ({eq['equity'] / 1e9:+.1f} miliardi al {eq['end']}): ROE e redditivita' "
                        "gonfiati dai riacquisti a debito, la qualita' misurata non dice la solidita'"))
        r3 = ps.get("ret_3m")
        if r3 is not None and r3 <= QUAL_DROP_3M:
            out.append(("warn", "W", f"prezzo {r3:+.1f}% in 3 mesi: il mercato vede un peggioramento che i bilanci non mostrano ancora"))
        if f.get("growth_p") is not None and f["growth_p"] <= BOTTOM * 100:
            out.append(("warn", "W", f"crescita nel 10% peggiore ({f['growth_p']:.0f})"))
        if f.get("value_p") is not None and f["value_p"] <= BOTTOM * 100:
            out.append(("warn", "V", f"valore nel 10% peggiore ({f['value_p']:.0f}): qualita' pagata cara"))
        if e.get("last") and 0 <= (pd.Timestamp(c.get("date", e["last"])) - pd.Timestamp(e["last"])).days <= 10:
            out.append(("info", "R", f"risultati del {e['last']}, {_f(ps.get('ret_1m'))}% nel mese"))
    if profile == "postearning":
        sm = c.get("smart") or {}
        ins, bbs = sm.get("insider_buys") or [], sm.get("buybacks") or []
        for x in bbs:
            pct = x.get("pct_mcap")
            if pct is not None and pct < BB_PCT_MIN:
                out.append(("warn", "S", f"buyback del {x['filed']} di {x['musd']:,.1f} milioni = {pct:.2f}% della capitalizzazione: "
                            "importo piccolo o letto male dal comunicato, verificarlo nelle notizie"))
            else:
                out.append(("info", "S", f"buyback annunciato il {x['filed']}: {x['musd']:,.0f} milioni"
                            + (f" ({pct:.1f}% della capitalizzazione)" if pct is not None else "")))
        if ins:
            tot = sum(x["usd"] for x in ins)
            out.append(("plus" if tot >= 1e6 else "info", "S", "acquisti dei dirigenti nei 30 giorni: " + ", ".join(
                f"{x['who']} {x['usd'] / 1e6:.2f} mln ({x['filed']})" for x in ins[:4]) + (f" (totale {tot / 1e6:.2f} mln)" if len(ins) > 1 else "")))
        if not ins and not bbs:
            out.append(("warn", "S", "nessun acquisto dei dirigenti ne' buyback nei 30 giorni: fonte del segnale da capire"))
        rx = c.get("reaction") or {}
        if rx.get("rel") is not None:
            lv = "warn" if rx["rel"] <= REACT_MIN else "info"
            out.append((lv, "K", f"dai conti del {rx['earn']} al segnale: titolo {rx['ret']:+.1f}%, SPY {rx['spy']:+.1f}% ({rx['rel']:+.1f} punti)"
                        + (": il mercato ha venduto i conti" if lv == "warn" else "")))
        for a in (c.get("release") or [])[:2]:
            out.append(("info", "K", f"comunicato del {a['day']}: {a['text']}"))
    if not other and not mp:
        if profile != "contrarian" and ps.get("corr") is not None and ps["corr"] < CORR_MIN:
            out.append(("warn", "B", f"segue poco il settore: correlazione {ps['corr']:.2f} con {c['etf']} (sotto {CORR_MIN})"))
        if ps.get("resid_1m") is not None and ps["resid_1m"] <= RESID_MAX:
            if profile in ("regime", "regime_dip", "contrarian"):
                # 25/12 (utente): un calo proprio senza causa nelle notizie non e' un difetto; pesa solo una causa che cambia l'azienda
                out.append(("info", "C", f"calo proprio {ps['resid_1m']:+.1f} punti in un mese oltre il settore: conta solo se le notizie "
                            "mostrano una causa che cambia l'azienda (guidance tagliata, indagine, perdita di clienti); senza una causa e' rumore"))
            else:
                out.append(("warn", "C", f"calo proprio {ps['resid_1m']:+.1f} punti in un mese oltre il settore: cercare la causa nelle notizie"))
    elif mp:
        fh, r1, r12 = ps.get("from_high"), ps.get("ret_1m"), ps.get("ret_12m")
        if fh is not None:
            if fh > DIP_MIN and (r1 is None or r1 > DIP_1M):
                out.append(("warn", "P", f"nessuno storno vero: {fh:+.1f}% dal massimo, {_f(r1)}% nel mese (fuori dall'idea del portafoglio)"))
            else:
                out.append(("info", "P", f"storno: {fh:+.1f}% dal massimo, {_f(r1)}% nel mese"))
        if r12 is not None and r12 <= 0:
            out.append(("warn", "T", f"trend a 12 mesi negativo ({r12:+.1f}%): non e' uno storno dentro un trend"))
        if e.get("last") and 0 <= (pd.Timestamp(c.get("date", e["last"])) - pd.Timestamp(e["last"])).days <= 10 and (r1 or 0) < 0:
            out.append(("info", "R", f"calo dopo i conti del {e['last']}: per questo portafoglio e' il caso tipico, conta se l'azienda resta sana"))
    if t.get("target_chg") is not None and t["target_chg"] <= TARGET_CUT:
        out.append(("warn", "D", f"target degli analisti {t['target_chg']:+.1f}% dal {t['target_from']}: upside in parte vecchio"))
    if f:
        lv_e = "block" if profile == "quality" else "warn"          # 25/12: blocco solo in QUALITY
        if f.get("rank") and n_ranked and f["rank"] > n_ranked * (1 - BOTTOM):
            out.append((lv_e, "E", f"punteggio nel 10% peggiore dell'S&P ({f['rank']}° su {n_ranked})"))
        if f.get("quality_p") is not None and f["quality_p"] <= BOTTOM * 100:
            out.append((lv_e, "E", f"qualita' nel 10% peggiore ({f['quality_p']:.0f})"))
        if (f.get("smart_bonus") or 0) > 0:
            out.append(("plus", "I", f"smart money: bonus {f['smart_bonus']:+.0f}"))
    dd = pd.Timestamp(c.get("date") or "2100-01-01")
    for kind, day in b.get("audit") or []:
        age = (dd - pd.Timestamp(day)).days
        if kind == "4.02":
            out.append(("warn" if age <= 365 else "info", "F", f"conti riemessi: bilanci passati dichiarati non affidabili (8-K 4.02 del {day})"
                        + ("" if age <= 365 else ", oltre un anno fa")))
        else:
            out.append(("info", "F", f"cambio di revisore (8-K 4.01 del {day}): di solito routine, conta se il revisore si e' "
                        "dimesso o c'erano contrasti (leggere l'8-K)"))
    if b.get("dilution") is not None and b["dilution"] > DILUTION_MAX:
        out.append(("warn", "F", f"diluizione {b['dilution']:+.1f}% l'anno"))
    if b.get("verdict") in ("exclude", "possible trap"):
        out.append(("info", "F", f"controllo bilanci: {b['verdict']} (qualita' {b.get('quality')}, prezzo {b.get('price')})"))
    if e.get("in_window"):
        g_warn = profile in ("sectorrebound", "aievents")
        out.append(("warn" if g_warn else "info", "G", f"risultati il {e['date']}{' (stimati)' if e['estimated'] else ''} dentro il periodo di possesso"))
    nw = c.get("news") or []
    last = max((n["d"] for n in nw), default=None)
    if last is None or (pd.Timestamp(c.get("date", last)) - pd.Timestamp(last)).days > 7:
        out.append(("info", "C", "notizie del titolo assenti o ferme da oltre 7 giorni: la causa del calo va cercata altrove"
                    + (f" (ultima {last})" if last else "")))
    for th in c.get("themes", []):
        st = th.get("state")
        if st:
            out.append(("info", "H", f"{th['title'][1]}: fase {PHASE_IT.get(st['phase'], st['phase'])} a {st['asof']} (un anno dopo "
                        f"questa fase: mediana {st['med']:+.0f}%, positivo {st['pos']:.0f}% delle volte, {st['n']} mesi dal 2016)"))
        elif th.get("page"):
            out.append(("info", "H", f"{th['title'][1]}: tema analizzato, vedi {th['page']}"))
        else:
            out.append(("todo", "H", f"{th['title'][1]}: tema non analizzato, ricerca da fare: {th.get('q', [''])[1]}"))
    return out


def pair_corr(px: pd.DataFrame, tickers: list, n: int = 60) -> list:
    r = px[tickers].pct_change().iloc[-n:]
    out = []
    for i, a in enumerate(tickers):
        for b_ in tickers[i + 1:]:
            v = r[a].corr(r[b_])
            if pd.notna(v):
                out.append({"a": a, "b": b_, "corr": round(float(v), 2), "same_driver": bool(v >= PAIR_CORR)})
    return sorted(out, key=lambda x: -x["corr"])


# ───────────── dati ─────────────
def _news(tickers: list, sector: str, d: str, days: int = 30) -> tuple:
    d0 = (pd.Timestamp(d) - pd.Timedelta(days=days)).strftime("%Y-%m-%d")
    months = sorted({x.strftime("%Y-%m") for x in pd.date_range(d0, d, freq="D")})
    fr = [pd.read_csv(data(os.path.join("news", f"news_{m}.csv"))) for m in months if os.path.exists(data(os.path.join("news", f"news_{m}.csv")))]
    if not fr:
        return {}, []
    n = pd.concat(fr)
    n["d"] = n["published"].astype(str).str[:10]
    n = n[(n["d"] >= d0) & (n["d"] <= d)].drop_duplicates("title").sort_values("published")
    per = {}
    for t in tickers:
        x = n[n["ticker"] == t]
        per[t] = [{"d": r.d, "title": str(r.title)[:180], "filing": str(r.title).startswith("8-K")} for r in x.tail(25).itertuples()]
    s = n[(n["sector"] == sector) & n["ticker"].isna() & (n["d"] >= (pd.Timestamp(d) - pd.Timedelta(days=5)).strftime("%Y-%m-%d"))]
    return per, [{"d": r.d, "title": str(r.title)[:180]} for r in s.tail(12).itertuples()]


def _brief(d: str) -> dict:
    p = data(os.path.join("briefs", f"{d}.json"))
    if not os.path.exists(p):
        return {}
    b = json.load(open(p, encoding="utf-8")).get("brief", {})
    return {"headline": b.get("headline"), "phase": (b.get("phase") or {}).get("label"),
            "phase_lines": (b.get("phase") or {}).get("lines", [])[:2], "sectors": (b.get("sectors") or {}).get("lines", []),
            "macro": [x.get("text") for x in b.get("macro", [])][:3], "risks": [x.get("text") for x in b.get("risks", [])][:3]}


def _business(t: str, d: str) -> dict:
    out = {}
    v = pd.read_csv(data(os.path.join("history", "criteria_verdicts.csv")))
    v = v[(v["ticker"] == t) & (v["date"] <= d)]
    if len(v):
        r = v.sort_values("date").iloc[-1]
        na = lambda x: "n/d" if pd.isna(x) else x
        out.update({"verdict": na(r["verdict"]), "quality": na(r["quality"]), "price": na(r["price"]), "asof": r["date"]})
    p = os.path.join(ROOT_DIR, "web", "criteria", f"{t}.json")
    if os.path.exists(p):                                  # criteri di OGGI: non c'e' lo storico dei singoli criteri
        c = json.load(open(p, encoding="utf-8"))
        out["pass"], out["measured"] = c.get("pass"), c.get("measured")
        for k in c.get("c", []):
            if k["k"] == 7:
                m = re.search(r"azioni ([+-]\d+(?:\.\d+)?)%/anno", k.get("v_it", ""))
                out["dilution"] = float(m.group(1)) if m else None
            if k["k"] == 8:                                  # revisore e riemissioni: da _audit, alla data
                out["accounting_flags"] = [r.get("t_it") for r in k.get("r", []) if r.get("ok") is False
                                           and "4.01" not in (r.get("t_it") or "")]
        out["criteria_asof"] = c.get("asof")
    out["audit"] = _audit(t, d)
    return out


def _audit(t: str, d: str, years: int = 3) -> list:
    """[(voce, data)] degli 8-K 4.01 (cambio di revisore) e 4.02 (bilanci non affidabili) depositati nei `years` anni fino
    a d compreso: solo cio' che si sapeva al segnale."""
    p = data("audit_events.csv")
    if not os.path.exists(p):
        return []
    a = pd.read_csv(p)
    d0 = (pd.Timestamp(d) - pd.DateOffset(years=years)).strftime("%Y-%m-%d")
    a = a[(a["ticker"] == t) & (a["date"] <= d) & (a["date"] > d0)].sort_values("date")
    return [("4.02" if "4.02" in str(r.items) else "4.01", r.date) for r in a.itertuples()]


def _equity(t: str, d: str) -> dict:
    """Patrimonio netto all'ultimo bilancio DEPOSITATO entro d (archivio EDGAR con la data di deposito)."""
    try:
        from src.collect import fundamentals_pit as FP
        x = FP.load([t])
    except Exception:
        return {}
    x = x[x["tag"].isin(["StockholdersEquity", "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"])
          & (x["filed"] <= d)]
    if x.empty:
        return {}
    x = x.sort_values(["end", "tag"]).iloc[-1]
    return {"equity": float(x["val"]), "end": x["end"], "filed": x["filed"]}


def _smart(t: str, d: str, mcap=None, days: int = 30) -> dict:
    """Chi compra: acquisti dei dirigenti (Form 4, codice P) e annunci di buyback depositati nei `days` giorni fino a d."""
    d0 = (pd.Timestamp(d) - pd.Timedelta(days=days)).strftime("%Y-%m-%d")
    out = {"insider_buys": [], "buybacks": []}
    p = data("insider_trades.csv")
    if os.path.exists(p):
        i = pd.read_csv(p)
        i = i[(i["ticker"] == t) & (i["code"] == "P") & (i["filed_date"] >= d0) & (i["filed_date"] <= d)]
        g = i.groupby(["insider", "filed_date"], as_index=False)["value"].sum().sort_values("value", ascending=False)
        out["insider_buys"] = [{"who": r.insider, "filed": r.filed_date, "usd": float(r.value)} for r in g.itertuples()]
    p = data("buyback_history.csv")
    if os.path.exists(p):
        b = pd.read_csv(p)
        b = b[(b["ticker"] == t) & (b["filed_date"] >= d0) & (b["filed_date"] <= d)]
        out["buybacks"] = [{"filed": r.filed_date, "musd": float(r.amount_musd),
                            "pct_mcap": round(float(r.amount_musd) * 1e6 / mcap * 100, 2) if mcap else None} for r in b.itertuples()]
    return out


def _release(t: str, d0: str, d: str, until: str = None, width: int = 100) -> list:
    """Aspetti dei comunicati 8-K (release_scores) fra d0 e d. until (AI SHAREHOLDER): solo quelli letti (scored_at) prima
    dell'apertura della seduta dopo `until`, cioe' noti a chi valuta prima di comprare."""
    p = data("release_scores.csv")
    if not os.path.exists(p):
        return []
    s = pd.read_csv(p)
    s = s[(s["ticker"] == t) & (s["day"] >= d0) & (s["day"] <= d)]
    if until is not None and "scored_at" in s.columns:
        from src.research.evaluations import deadline
        cut = deadline(until)
        s = s[pd.to_datetime(s["scored_at"], utc=True, errors="coerce") < cut]
    out, seen = [], set()
    for r in s.itertuples():
        asp = json.loads(r.aspects) if isinstance(r.aspects, str) and r.aspects.strip().startswith("{") else {}
        key = (getattr(r, "accessions", None), json.dumps(asp, sort_keys=True))
        if asp and key not in seen:
            seen.add(key)
            out.append({"day": r.day, "text": ", ".join(f"{k} {v:+d}" for k, v in asp.items())
                        + (f" ({str(r.key_event)[:width]})" if isinstance(r.key_event, str) else "")})
    return out


PHASE_IT = {"bottom": "fondo", "mid": "a meta'", "mature": "margini alti", "euphoria": "euforia"}


def _theme_state(th: dict, d: str):
    """Cosa dice l'analisi del tema alla data d (solo dati gia' noti: l'ultimo mese CHIUSO prima del segnale).
    Oggi c'e' solo il ciclo della memoria (web/theme_memory.json); gli altri temi -> None."""
    if th.get("id") != "memory":
        return None
    p = os.path.join(ROOT_DIR, "web", "theme_memory.json")
    if not os.path.exists(p):
        return None
    mo = json.load(open(p, encoding="utf-8")).get("monitor") or {}
    h = [x for x in mo.get("history", []) if x["m"] < d[:7]]
    if not h:
        return None
    ph = h[-1]["phase"]
    s = (mo.get("phase_stats") or {}).get(ph) or {}
    return {"phase": ph, "asof": h[-1]["m"], "med": s.get("med"), "pos": s.get("pos"), "n": s.get("n")}


def _themes(t: str) -> list:
    p = os.path.join(ROOT_DIR, "web", "themes.json")
    if not os.path.exists(p):
        return []
    return [th for th in json.load(open(p, encoding="utf-8"))["themes"] if t in th.get("tickers", [])]


def portfolio_round(pid: str) -> tuple:
    """Ultimo giro di acquisti di un portafoglio del sito: (tickers, data del segnale = seduta prima dell'acquisto)."""
    P = json.load(open(os.path.join(ROOT_DIR, "web", "portfolios.json"), encoding="utf-8"))["portfolios"]
    p = next(x for x in P if x.get("id") == pid)
    rows = p.get("holdings", []) + p.get("exited", [])
    last = max(r["buy_date"] for r in rows)
    tks = [r["ticker"] for r in rows if r["buy_date"] == last]
    idx = price_cache.load().index
    sig = idx[idx < pd.Timestamp(last)][-1].strftime("%Y-%m-%d")
    return tks, sig, p.get("name", pid)


def build(tickers: list, d: str, etf: str = None, hold: int = None, profile: str = "sectorrebound") -> dict:
    hold = hold or PROFILES.get(profile, {}).get("hold", HOLD)
    px = price_cache.load()
    px = px[px.index <= pd.Timestamp(d)]
    ep = pd.read_csv(data("etf_prices.csv"), index_col=0, parse_dates=True)
    ep = ep[ep.index <= pd.Timestamp(d)]
    d = px.index[-1].strftime("%Y-%m-%d")                  # ultima seduta disponibile alla data
    con = pd.read_csv(data("sp500_constituents.csv"))
    con["t"] = con["Symbol"].str.replace(".", "-", regex=False)
    sec = dict(zip(con["t"], con["GICS Sector"]))
    sub = dict(zip(con["t"], con.get("GICS Sub-Industry", con["GICS Sector"])))
    rk = pd.read_csv(data("ranking_history.csv"))
    rk = rk[rk["date"] <= d]
    rd = rk["date"].max()
    rk = rk[rk["date"] == rd].copy()
    rk["sec"] = rk["ticker"].map(sec)
    mk = pd.read_csv(data(os.path.join("history", "market_2026.csv")), usecols=["date", "ticker", "target_price", "n_analysts", "upside"])
    mk = mk[mk["date"] <= d]
    ea = pd.read_csv(data(os.path.join("history", "earnings_seen.csv")))
    ea = ea[ea["seen_on"] <= d]
    FCOLS = ["score_100", "value_p", "quality_p", "momentum_p", "lowrisk_p", "growth_p", "upside_p"]

    sectors = sorted({sec.get(t) for t in tickers if sec.get(t)})
    sec_ctx = {}
    spy = ep["SPY"]
    for s in sectors:
        e = etf or SECTOR_ETF.get(s)
        if not e or e not in ep:
            continue
        p = ep[e].dropna()
        dlt = p.diff()
        up = dlt.clip(lower=0).ewm(alpha=1 / 14, adjust=False).mean()
        dn = (-dlt.clip(upper=0)).ewm(alpha=1 / 14, adjust=False).mean()
        rsi = float((100 - 100 / (1 + up / dn)).iloc[-1])
        z = float(((p - p.rolling(20).mean()) / p.rolling(20).std()).iloc[-1])
        sm = rk[rk["sec"] == s][FCOLS].median().round(0).to_dict()
        sec_ctx[s] = {"etf": e, "rsi14": round(rsi, 1), "z20": round(z, 2), "ret_1m": round(_ret(p, 21), 1),
                      "spy_1m": round(_ret(spy, 21), 1), "from_high": round(float((p.iloc[-1] / p.iloc[-252:].max() - 1) * 100), 1),
                      "median_factors": sm, "n": int((rk["sec"] == s).sum())}
    news, sec_news = {}, {}
    for s in sectors:
        per, sn = _news([t for t in tickers if sec.get(t) == s], s, d)
        news.update(per)
        sec_news[s] = sn

    cards = []
    for t in tickers:
        s = sec.get(t)
        e = etf or SECTOR_ETF.get(s)
        c = {"ticker": t, "date": d, "sector": s, "sub_industry": sub.get(t), "etf": e}
        if t in px and e in ep:
            c["prices"] = price_stats(px[t], ep[e])
        f = rk[rk["ticker"] == t]
        if len(f):
            r = f.iloc[0]
            c["factors"] = {"rank": int(r["rank"]), **{k: (None if pd.isna(r[k]) else float(r[k])) for k in FCOLS}, "smart_bonus": 0.0 if pd.isna(r["smart_bonus"]) else float(r["smart_bonus"])}
            secf = rk[rk["sec"] == s].sort_values("upside_p", ascending=False)
            c["factors"]["upside_rank_in_sector"] = int(list(secf["ticker"]).index(t)) + 1
        c["target"] = target_change(mk[mk["ticker"] == t], d)
        c["earnings"] = next_earnings(ea[ea["ticker"] == t], d, hold)
        c["business"] = _business(t, d)
        if profile in ("quality", "regime_dip", "contrarian"):
            c["equity"] = _equity(t, d)
        if profile == "aievents":
            # i comunicati letti fino all'apertura dell'ingresso (la seduta dopo il segnale) sono noti a chi valuta
            nxt = (px.index[-1] + pd.Timedelta(days=4)).strftime("%Y-%m-%d")
            c["release"] = _release(t, (pd.Timestamp(d) - pd.Timedelta(days=7)).strftime("%Y-%m-%d"), nxt, until=d, width=260)
            mc = pd.read_csv(data(os.path.join("history", "market_2026.csv")), usecols=["date", "ticker", "marketCap"])
            mc = mc[(mc["ticker"] == t) & (mc["date"] <= d)].dropna()
            c["smart"] = _smart(t, d, float(mc.iloc[-1]["marketCap"]) if len(mc) else None, days=10)
            if c["release"] and t in px:
                r0 = max(a["day"] for a in c["release"])           # l'ultimo comunicato, quello del segnale
                before = px.index[px.index < pd.Timestamp(r0) - pd.Timedelta(days=1)]
                if len(before):
                    b0 = before[-1]
                    s0, s1 = float(px.at[b0, t]), float(px[t].dropna().iloc[-1])
                    q0, q1 = float(ep["SPY"].dropna().loc[:b0].iloc[-1]), float(ep["SPY"].dropna().iloc[-1])
                    r_, sp_ = (s1 / s0 - 1) * 100, (q1 / q0 - 1) * 100
                    c["reaction"] = {"earn": b0.strftime("%Y-%m-%d"), "ret": round(r_, 1), "spy": round(sp_, 1), "rel": round(r_ - sp_, 1)}
        if profile == "postearning":
            mc = pd.read_csv(data(os.path.join("history", "market_2026.csv")), usecols=["date", "ticker", "marketCap"])
            mc = mc[(mc["ticker"] == t) & (mc["date"] <= d)].dropna()
            c["smart"] = _smart(t, d, float(mc.iloc[-1]["marketCap"]) if len(mc) else None)
            le = c["earnings"].get("last")
            if le and t in px:
                before = px.index[px.index < pd.Timestamp(le)]
                if len(before):
                    b0 = before[-1]
                    s0, s1 = float(px.at[b0, t]), float(px[t].dropna().iloc[-1])
                    q0, q1 = float(ep["SPY"].dropna().loc[:b0].iloc[-1]), float(ep["SPY"].dropna().iloc[-1])
                    r_, sp_ = (s1 / s0 - 1) * 100, (q1 / q0 - 1) * 100
                    c["reaction"] = {"earn": le, "ret": round(r_, 1), "spy": round(sp_, 1), "rel": round(r_ - sp_, 1)}
                c["release"] = _release(t, (pd.Timestamp(le) - pd.Timedelta(days=1)).strftime("%Y-%m-%d"), d)
        c["themes"] = [{"id": th["id"], "title": th["title"], "q": th.get("q"), "page": th.get("page"),
                        "state": _theme_state(th, d)} for th in _themes(t)]
        c["news"] = news.get(t, [])
        c["checks"] = [{"level": lv, "item": it, "text": tx} for lv, it, tx in checks(c, len(rk), profile)]
        cards.append(c)
    ok = [t for t in tickers if t in px]
    pairs = pair_corr(px, ok) if len(ok) > 1 else []
    for c in cards:          # L, stessa scommessa (25/12): avviso su entrambi i titoli della coppia
        sb = [{"ticker": x["b"] if x["a"] == c["ticker"] else x["a"], "corr": x["corr"]}
              for x in pairs if x["same_driver"] and c["ticker"] in (x["a"], x["b"])]
        if sb:
            c["same_bet"] = sb
            c["checks"].append({"level": "warn", "item": "L", "text": "stessa scommessa di " + ", ".join(
                f"{s['ticker']} (correlazione {s['corr']:.2f} a 60 sedute)" for s in sb) + ": se entrano insieme comprarne uno solo"})
    return {"date": d, "ranking_date": rd, "hold": hold, "profile": profile, "brief": _brief(d), "sectors": sec_ctx, "sector_news": sec_news,
            "cards": cards, "pairs": pairs}


# ───────────── testo per il modello / per l'utente ─────────────
def _f(v, fmt="{:+.1f}"):
    return "–" if v is None else fmt.format(v)


def render(S: dict) -> str:
    L = [f"# Scheda titoli al {S['date']} (ranking del {S['ranking_date']}, possesso {S['hold']} sedute)"]
    pr = PROFILES.get(S.get("profile"), {})
    if pr:
        L += [f"Portafoglio controllato: {pr['name']} — tesi: {pr['thesis']}"]
    b = S["brief"]
    if b:
        L += ["", "## Mercato (brief del giorno)", f"- {b.get('headline')}", f"- fase: {b.get('phase')}"]
        L += [f"- {x}" for x in b.get("phase_lines", []) + b.get("sectors", []) + b.get("macro", []) + b.get("risks", [])]
    for s, x in S["sectors"].items():
        L += ["", f"## Settore {s} ({x['etf']}, {x['n']} titoli)",
              f"- A: ETF {x['ret_1m']:+.1f}% in un mese contro SPY {x['spy_1m']:+.1f}%; {x['from_high']:+.1f}% dal massimo; RSI14 {x['rsi14']}, z20 {x['z20']}",
              "- mediane del settore: " + ", ".join(f"{k.replace('_p', '').replace('_100', '')} {v:.0f}" for k, v in x["median_factors"].items())]
        L += [f"  - {n['d']} {n['title']}" for n in S["sector_news"].get(s, [])]
    for c in S["cards"]:
        p, f, t, e, bz = c.get("prices", {}), c.get("factors", {}), c.get("target", {}), c.get("earnings", {}), c.get("business", {})
        L += ["", f"## {c['ticker']} · {c['sub_industry']}"]
        if p:
            L.append(f"- prezzo {p['price']} · 1m {_f(p['ret_1m'])}% · 3m {_f(p['ret_3m'])}% · 12m {_f(p['ret_12m'])}% · dal massimo {_f(p['from_high'])}%")
            L.append(f"- B/C: correlazione {_f(p.get('corr'), '{:.2f}')}, beta {_f(p.get('beta'), '{:.2f}')} verso {c['etf']}; calo proprio a 1m {_f(p.get('resid_1m'))} punti")
        if f:
            n0 = lambda k: _f(f.get(k), "{:.0f}")          # fattore mancante (es. upside senza analisti) -> trattino
            L.append(f"- E: posizione {f['rank']}, score {n0('score_100')} · valore {n0('value_p')} · qualita' {n0('quality_p')} · momentum {n0('momentum_p')} · "
                     f"basso rischio {n0('lowrisk_p')} · crescita {n0('growth_p')} · upside {n0('upside_p')} ({f['upside_rank_in_sector']}° nel settore) · smart {f['smart_bonus']:+.0f}")
        if t:
            L.append(f"- D: target {t['target']} ({t.get('n_analysts')} analisti), upside {t['upside']:+.1f}%, target {_f(t.get('target_chg'))}% dal {t.get('target_from', '–')}")
        if bz:
            L.append(f"- F: controllo bilanci {bz.get('verdict')} al {bz.get('asof')} (qualita' {bz.get('quality')}, prezzo {bz.get('price')}); "
                     f"criteri di oggi {bz.get('pass')}/{bz.get('measured')}, diluizione {_f(bz.get('dilution'))}%/anno, segnali contabili: {', '.join(bz.get('accounting_flags') or []) or 'nessuno'}")
        if e:
            L.append(f"- G: prossimi risultati {e['date']}{' (stimati)' if e['estimated'] else ''}, {'DENTRO' if e['in_window'] else 'fuori dal'} periodo di possesso")
        for it, lab in (("Q", "Q"), ("W", "W"), ("V", "V"), ("Y", "Y"), ("P", "P"), ("R", "R"), ("A", "A"), ("S", "S"), ("K", "K"), ("M", "M"), ("X", "X"), ("U", "U")):
            xs = [x["text"] for x in c["checks"] if x["item"] == it]
            if xs:
                L.append(f"- {lab}: " + "; ".join(xs))
        hs = [x["text"] for x in c["checks"] if x["item"] == "H"]
        L.append("- H: " + ("; ".join(hs) or "nessun macrotema"))
        L.append("- esito automatico: " + ("; ".join(f"[{x['level'].upper()} {x['item']}] {x['text']}" for x in c["checks"]) or "nessun avviso"))
        if c["news"]:
            L.append("- notizie (30 giorni):")
            L += [f"  - {n['d']} {n['title']}" for n in c["news"]]
    if S["pairs"]:
        L += ["", "## L: correlazione fra i candidati (60 sedute)"]
        L += [f"- {x['a']}-{x['b']} {x['corr']:.2f}{' STESSO MOTORE' if x['same_driver'] else ''}" for x in S["pairs"]]
    return "\n".join(L)


def main():
    ap = argparse.ArgumentParser(description="Scheda di valutazione dei titoli a una data")
    ap.add_argument("tickers", nargs="*")
    ap.add_argument("--date", help="data del segnale (chiusura), default ultima seduta")
    ap.add_argument("--etf", help="ETF di riferimento, default quello del settore GICS")
    ap.add_argument("--portfolio", help="id del portafoglio: ultimo giro di acquisti alla data del segnale")
    ap.add_argument("--hold", type=int, default=None)
    ap.add_argument("--profile", default="sectorrebound", choices=sorted(PROFILES), help="portafoglio controllato (checklist)")
    ap.add_argument("--json", help="salva la scheda completa in questo file")
    a = ap.parse_args()
    tks, d = [t.upper() for t in a.tickers], a.date
    if a.portfolio:
        tks, d, name = portfolio_round(a.portfolio)
        print(f"{name}: ultimo giro {', '.join(tks)}, segnale del {d}\n")
    if not tks:
        ap.error("servono dei ticker o --portfolio")
    S = build(tks, d or pd.Timestamp.today().strftime("%Y-%m-%d"), a.etf, a.hold, a.profile)
    if a.json:
        json.dump(S, open(a.json, "w", encoding="utf-8"), ensure_ascii=False, indent=1, default=str)
    print(render(S))


if __name__ == "__main__":
    main()
