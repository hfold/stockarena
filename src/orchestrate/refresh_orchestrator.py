"""
refresh_orchestrator.py — Punto d'ingresso del cron (event-driven).

Strategia (decisa con l'utente):
  - PREZZI: refreshati sempre, tutti i 503 (i prezzi cambiano ogni giorno).
  - INSIDER / BUYBACK / CONGRESS: refreshati SOLO ad evento. Ogni notte controllo gli
    indici delle fonti e aggiorno solo i ticker che hanno depositato qualcosa di nuovo.

Come funziona l'event-driven:
  EDGAR pubblica un "daily index" con TUTTI i filing di ogni giorno (form type, CIK, data).
  Con UNA chiamata al giorno so quali dei nostri 503 titoli hanno un Form 4 (insider) o un
  8-K (possibile buyback) nuovo. Aggiorno solo quelli. Da 503 controlli a ~1 chiamata/giorno.

  Il giorno CORRENTE non viene mai processato: EDGAR pubblica l'indice solo a fine giornata
  (l'indice di oggi da' 403 finche' non e' completo). Quindi processo sempre fino a IERI,
  senza rischio di prendere un giorno a meta'.

  Un checkpoint (last_processed_date) ricorda l'ultimo giorno fatto: al run successivo
  processo da (checkpoint+1) fino all'ultimo indice disponibile. Se il cron salta un giorno,
  recupera tutti i giorni arretrati.

  Congress (House PTR): fonte diversa (file ZIP aggiornato ogni giorno feriale). Lo ricarico
  e refresho sempre (e' leggero: 1 ZIP, pochi PTR/settimana).

Uso:
  python refresh_orchestrator.py                 # run completo (cron)
  python refresh_orchestrator.py --no-prices     # salta i prezzi (test veloce)
  python refresh_orchestrator.py --since 20260801  # forza il ricalcolo da una data
"""
import argparse
import datetime
import json
import os
import re
import ssl
import subprocess
import sys
import urllib.request

import certifi
import pandas as pd

from src.collect import edgar_index
from src.collect import refresh_insider as ins_mod
from src.collect import refresh_buyback as bb_mod
from src.collect import refresh_congress as cong_mod
from src.collect import refresh_fundamentals as fund_mod
from src.paths import data, edgar_ua

CONSTITUENTS = data("sp500_constituents.csv")
CHECKPOINT = data("edgar_checkpoint.json")
INSIDER_CACHE = data("insider_edgar.csv")
BUYBACK_CACHE = data("buyback_edgar.csv")
BUYBACK_PENDING = data("buyback_pending.csv")   # candidati la cui verifica LLM e' fallita: si riprovano
BUYBACK_VERIFY_STATUS = data("buyback_verify_status.json")   # esito dell'ultima verifica (ok, fornitori)
BUYBACK_REPEAT_DAYS = 91                         # stesso titolo+importo entro 91gg = annuncio ripetuto
UA = edgar_ua()
_SSL = ssl.create_default_context(cafile=certifi.where())

INSIDER_DAYS = ins_mod.INSIDER_DAYS
BUYBACK_DAYS = bb_mod.ANNOUNCE_DAYS


def _get(url: str) -> bytes:
    return urllib.request.urlopen(
        urllib.request.Request(url, headers={"User-Agent": UA}), timeout=30, context=_SSL).read()


def _quarter(d: datetime.date) -> str:
    return f"QTR{(d.month - 1) // 3 + 1}"


def daily_index_events(day: datetime.date, our_ciks: set) -> dict:
    """Filing rilevanti dei nostri titoli depositati in `day`, per form type:
       '4'   -> insider (Form 4)
       '8-K' -> buyback (annunci)
       '10-Q'/'10-K' -> fondamentali (nuovo bilancio trimestrale/annuale)
    Ritorna None se l'indice del giorno non e' ancora disponibile (403).
    10/12: se manca il giornaliero, le righe del giorno dall'indice trimestrale (src/collect/edgar_index.py)."""
    txt = edgar_index.day_index(day, _get)
    if txt is None:
        return None   # ne' giornaliero ne' trimestrale coprono il giorno: non ancora pubblicato
    out = {"4": set(), "8-K": set(), "10-Q": set(), "10-K": set()}
    for line in txt.splitlines():
        m = re.match(r"^(\S+)\s+.+?\s+(\d+)\s+(\d{8})\s+(\S+)", line)
        if not m:
            continue
        ftype, cik = m.group(1), int(m.group(2))
        if cik in our_ciks and ftype in out:
            out[ftype].add(cik)
    return out


def _has_later_index(day: datetime.date, today: datetime.date, our_ciks: set) -> bool:
    """C'e' almeno un giorno FERIALE dopo `day` (ed entro ieri) con l'indice EDGAR gia'
    pubblicato? Se si', il buco di `day` era un festivo (l'indice non arrivera' mai), non un
    ritardo -> il crawler puo' scavalcarlo. Controlla solo i feriali: nei weekend l'indice
    non esiste comunque e interrogarli sarebbe rumore."""
    d = day + datetime.timedelta(days=1)
    while d < today:
        if is_market_day(d) and daily_index_events(d, our_ciks) is not None:
            return True
        d += datetime.timedelta(days=1)
    return False


def is_market_day(day: datetime.date) -> bool:
    """True se in `day` EDGAR puo' aver pubblicato un indice, cioe' se non e' un weekend.

    Volutamente SEMPLICE. Prima c'era un calendario di borsa completo (festivi osservati dal
    price cache + ricorrenze dedotte per i giorni futuri): ~66 righe per risparmiare, sui 7
    festivi l'anno, UN run di ritardo — il crawler chiede, non trova, e riprova il giorno
    dopo recuperando tutto. Non valeva la complessita' ne' il rischio: sbagliare in verso
    "chiuso" fa SALTARE un giorno di filing, e piu' logiche di data che si sovrappongono
    (qui, in _last_close(), nei check) sono esattamente cio' che ha prodotto i bug di questi
    giorni.
    Sul weekend invece serve saperlo: senza, il crawler si fermerebbe ogni sabato e il
    checkpoint non avanzerebbe piu' (era il bug del 2026-09-04)."""
    return day.weekday() < 5


def load_checkpoint() -> datetime.date | None:
    try:
        with open(CHECKPOINT) as f:
            return datetime.date.fromisoformat(json.load(f)["last_processed_date"])
    except (FileNotFoundError, KeyError, ValueError):
        return None


def save_checkpoint(day: datetime.date):
    with open(CHECKPOINT, "w") as f:
        json.dump({"last_processed_date": day.isoformat()}, f)


def update_insider(ciks: set, c2t: dict, today: datetime.date, lookback: int):
    """Scarica i Form 4 NUOVI (finestra `lookback` = giorni dal checkpoint + margine) dei ticker
    con novita', e li APPENDE allo STORICO insider_trades.csv. NON riscarica 3 mesi: il net-3-mesi
    lo calcola il FATTORE dallo storico. Cosi' il quotidiano scarica solo l'incremento."""
    if not ciks:
        return
    all_trades = []
    for cik in ciks:
        tk = c2t.get(cik)
        if not tk:
            continue
        try:
            r = ins_mod.insider_net(cik, lookback, today, ticker=tk)
            all_trades.extend(r.get("trades", []))
        except Exception:
            continue
    if all_trades:
        new = pd.DataFrame(all_trades)
        if os.path.exists(ins_mod.TRADES):
            old = pd.read_csv(ins_mod.TRADES, dtype=str)
            new = pd.concat([old, new.astype(str)], ignore_index=True)
        new = new.drop_duplicates(subset=["ticker", "insider", "code", "filed_date", "value"])
        new.to_csv(ins_mod.TRADES, index=False)
    print(f"  Insider: {len(all_trades)} transazioni nuove da {len(ciks)} ticker -> storico")


def update_buyback(ciks: set, c2t: dict, today: datetime.date, lookback: int):
    """Cerca annunci buyback negli 8-K NUOVI (finestra `lookback` dal checkpoint) dei ticker con
    novita', verifica Gemini, e APPENDE gli annunci confermati allo STORICO buyback_history.csv.
    NON riscarica 3 mesi: il segnale-3-mesi lo calcola il fattore dallo storico."""
    if not ciks:
        return
    try:
        mc = pd.read_csv(data("sp500_factor_raw.csv"))[["ticker", "marketCap"]]
        mc = dict(zip(mc["ticker"], mc["marketCap"]))
    except Exception:
        mc = {}
    rows = []
    for cik in ciks:
        tk = c2t.get(cik)
        if not tk:
            continue
        try:
            a = bb_mod.announce_amount(cik, lookback, today)
        except Exception:
            a = {"musd": None, "filed": None, "snippet": None}
        pct = a["musd"] * 1e6 / mc[tk] if a["musd"] and mc.get(tk) else None
        if pct and pct > bb_mod.MAX_PLAUSIBLE_PCT:
            a["musd"], pct, a["filed"] = None, None, None
        if a["musd"]:
            rows.append({"ticker": tk, "buyback_announce_musd": a["musd"], "pct_mktcap": pct,
                         "filed": a["filed"], "snippet": a.get("snippet"),
                         "fetched_at": pd.Timestamp(today)})
    # candidati IN ATTESA da run precedenti la cui verifica era fallita: si riprovano ora
    pending = pd.read_csv(BUYBACK_PENDING) if os.path.exists(BUYBACK_PENDING) else pd.DataFrame()
    if not rows and not len(pending):
        print("  Buyback: nessun candidato nuovo")
        try:                                        # stato anche senza candidati: la chiave c'e' sul runner?
            from src.llm import available
            with open(BUYBACK_VERIFY_STATUS, "w") as f:
                json.dump({"run": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                           "ok": None, "providers": available(), "candidates": 0}, f, indent=2)
        except Exception:
            pass
        return
    cand = pd.concat([pending, pd.DataFrame(rows)], ignore_index=True) if len(pending) else pd.DataFrame(rows)
    cand = cand.drop_duplicates(subset=["ticker", "filed"], keep="last").reset_index(drop=True)
    # cache candidati per la verifica LLM (sovrascrive: nuovi di questo run + eventuali in attesa)
    cand.to_csv(BUYBACK_CACHE, index=False)
    print(f"  Buyback: {len(rows)} candidati nuovi + {len(pending)} in attesa -> verifica LLM")
    from src import llm
    if llm.skip_here():
        # 01/01/2027: la verifica la fa Claude sul PC (src.orchestrate.pc_llm -> verify_pending): qui i candidati
        # restano in attesa, come quando la verifica falliva, e nello storico entrano solo dopo il giudizio
        cand.to_csv(BUYBACK_PENDING, index=False)
        with open(BUYBACK_VERIFY_STATUS, "w") as f:
            json.dump({"run": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                       "ok": None, "providers": ["claude sul PC"], "candidates": int(len(cand))}, f, indent=2)
        print(f"  Buyback: {len(cand)} candidati in attesa della verifica di Claude sul PC")
        return
    _verify_and_store(cand)


def verify_pending() -> int | None:
    """Verifica dei candidati buyback IN ATTESA (data/buyback_pending.csv) e aggiunta allo storico dei confermati.
    La usa Claude sul PC (src.orchestrate.pc_llm). Numero di candidati giudicati, None se non ce n'erano."""
    if not os.path.exists(BUYBACK_PENDING):
        return None
    cand = pd.read_csv(BUYBACK_PENDING)
    if not len(cand):
        os.remove(BUYBACK_PENDING)
        return None
    cand.to_csv(BUYBACK_CACHE, index=False)
    print(f"  Buyback: {len(cand)} candidati in attesa -> verifica LLM")
    return len(cand) if _verify_and_store(cand) else 0


def _verify_and_store(cand: pd.DataFrame) -> bool:
    """Verifica LLM dei candidati (gia' in BUYBACK_CACHE) e aggiunta allo storico dei confermati. False se la
    verifica e' fallita (i candidati restano in attesa)."""
    ok = False
    try:
        from src.collect import verify_buyback_llm as vb
        ok = vb.main()
    except Exception as e:
        print(f"  ATTENZIONE: verifica LLM buyback fallita ({e})")
    # STATO della verifica, committato col resto dei dati: dice dal repo (senza leggere i log del cron) se
    # la chiave LLM funziona sul runner e quanti candidati ha giudicato.
    try:
        from src import llm
        with open(BUYBACK_VERIFY_STATUS, "w") as f:
            json.dump({"run": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                       "ok": bool(ok), "providers": llm.available(), "candidates": int(len(cand)),
                       "error": None if ok else llm.LAST_ERROR}, f, indent=2)
    except Exception as e:
        print(f"  (stato verifica buyback non salvato: {e})")
    if not ok:
        # SENZA verifica i candidati NON entrano nello storico (prima entravano in silenzio): restano in
        # attesa e si riverificano al prossimo run. checks.py segnala se l'attesa si allunga.
        cand.to_csv(BUYBACK_PENDING, index=False)
        print(f"  ATTENZIONE: {len(cand)} candidati buyback IN ATTESA di verifica ({BUYBACK_PENDING})")
        return False
    if os.path.exists(BUYBACK_PENDING):
        os.remove(BUYBACK_PENDING)
    # gli annunci confermati dall'LLM (musd non azzerato) -> APPENDI allo storico
    try:
        verified = pd.read_csv(BUYBACK_CACHE)
        confirmed = verified[verified["buyback_announce_musd"].notna()][["ticker", "filed", "buyback_announce_musd"]]
        confirmed = confirmed.rename(columns={"filed": "filed_date", "buyback_announce_musd": "amount_musd"})
        hist_path = data("buyback_history.csv")
        hist = pd.read_csv(hist_path) if os.path.exists(hist_path) else pd.DataFrame(columns=confirmed.columns)
        # RIPETIZIONI: stesso titolo e stesso importo entro BUYBACK_REPEAT_DAYS da un annuncio gia' in storico
        # = la stessa notizia citata di nuovo (es. un comunicato che riprende il programma), non un nuovo +1
        h = hist.assign(fd=pd.to_datetime(hist["filed_date"]))
        def _ripetuto(r):
            same = h[(h["ticker"] == r["ticker"]) & ((h["amount_musd"] - r["amount_musd"]).abs() < 1)]
            return bool(((pd.Timestamp(r["filed_date"]) - same["fd"]).dt.days.abs() <= BUYBACK_REPEAT_DAYS).any())
        dup = confirmed.apply(_ripetuto, axis=1) if len(confirmed) and len(h) else pd.Series(False, index=confirmed.index)
        if dup.any():
            print(f"  Buyback: {int(dup.sum())} ripetizioni scartate {confirmed[dup]['ticker'].tolist()}")
        out = pd.concat([hist, confirmed[~dup]], ignore_index=True)
        out.drop_duplicates(subset=["ticker", "filed_date"]).to_csv(hist_path, index=False)
        print(f"  Buyback: {len(confirmed[~dup])} nuovi, {len(out)} annunci nello storico")
    except Exception as e:
        print(f"  ATTENZIONE: append storico buyback fallito ({e})")
    return True


_in_selfcheck = [False]   # guardia: selfcheck_calendar() esegue la suite, non deve rientrare


def selfcheck_calendar() -> bool:
    """Verifica la logica del calendario di borsa PRIMA di usarla per scansionare EDGAR.

    Perche' qui e non solo in run_daily: questo modulo e' anche un entry point autonomo
    (`python -m src.orchestrate.refresh_orchestrator`), e se is_market_day() sbaglia in
    verso "chiuso" i filing di quel giorno vengono SALTATI e il checkpoint avanza comunque
    -> perdita silenziosa e non recuperabile senza --since. Meglio non partire.
    Gira in ~0.5s, nessuna rete: e' la suite tests/ che copre queste invarianti."""
    import unittest
    # GUARDIA anti-ricorsione: questa funzione ESEGUE la suite, quindi un test che la
    # chiamasse rientrerebbe qui all'infinito (ci sono cascato scrivendo i test).
    if _in_selfcheck[0]:
        return True
    _in_selfcheck[0] = True
    try:
        suite = unittest.TestLoader().loadTestsFromName("tests.test_market_calendar")
        with open(os.devnull, "w") as devnull:
            res = unittest.TextTestRunner(verbosity=0, stream=devnull).run(suite)
    finally:
        _in_selfcheck[0] = False
    n_bad = len(res.failures) + len(res.errors)
    if n_bad:
        print(f"  ATTENZIONE: {n_bad}/{res.testsRun} test del calendario di borsa FALLITI.")
        for t, _ in res.failures + res.errors:
            print(f"    - {t.id().split('.')[-1]}")
    return n_bad == 0


def main(no_prices: bool = False, since: str = None):
    # GATE: la logica di calendario decide quali giorni EDGAR interrogare e quali saltare.
    # Se e' rotta, non parto: un giorno saltato per errore e' una perdita silenziosa.
    # `--since` la bypassa esplicitamente (ricostruzione manuale su un range dato).
    if not since and not selfcheck_calendar():
        print("STOP: logica del calendario di borsa non valida -> non scansiono EDGAR "
              "(rischio di saltare giorni e perdere filing). Lancia: "
              "python -m unittest tests.test_market_calendar -v")
        raise SystemExit(1)

    # 0. Aggiorna l'universo dalla fonte (Wikipedia) PRIMA di leggerlo: i titoli usciti
    #    dall'indice (scissioni come WBD, rimozioni) spariscono da soli, i nuovi entrano.
    #    NON fatale: se Wikipedia e' irraggiungibile o il parse e' sospetto, il modulo tiene
    #    la lista esistente e noi proseguiamo con quella (un universo vecchio di un giorno e'
    #    accettabile; bloccare il refresh quotidiano no).
    #    Saltato con --since (ricostruzione storica manuale): l'universo di OGGI non c'entra
    #    con un range passato, e cosi' i test (che usano --since) restano offline.
    if not since:
        try:
            from src.collect import refresh_constituents as cons_mod
            cons_mod.refresh()
        except Exception as e:
            print(f"ATTENZIONE: refresh constituents fallito ({e}) -> uso la lista esistente")

    cons = pd.read_csv(CONSTITUENTS)
    cons = cons.dropna(subset=["CIK"])
    cons["CIK"] = cons["CIK"].astype(int)
    cons["ticker"] = cons["Symbol"].str.replace(".", "-", regex=False)
    our_ciks = set(cons["CIK"])
    c2t = dict(zip(cons["CIK"], cons["ticker"]))

    today = datetime.date.today()   # il loop 'while day < today' esclude oggi (EDGAR incompleto)

    # da quale giorno processare gli indici EDGAR
    if since:
        start = datetime.date.fromisoformat(since)
    else:
        cp = load_checkpoint()
        start = (cp + datetime.timedelta(days=1)) if cp else (today - datetime.timedelta(days=INSIDER_DAYS))
    print(f"Event-driven: processo indici EDGAR da {start} fino a ieri ({today - datetime.timedelta(days=1)})")

    # ── 1. Scan indici EDGAR daily (fino a ieri; oggi non e' ancora pubblicato) ──
    form4_ciks, form8k_ciks = set(), set()
    day = start
    fund_ciks = set()   # 10-Q / 10-K -> fondamentali
    last_ok = None
    sedute_fatte = []   # giorni feriali con indice effettivamente letto (per l'allarme sotto)
    # Nel WEEKEND EDGAR non pubblica l'indice, mai: va saltato, non trattato come "non ancora
    # pubblicato". Prima il break sul primo giorno mancante bloccava il crawler al primo
    # SABATO e il checkpoint non avanzava piu' (bug del 2026-09-04: fermo al 28/08 con 4
    # giorni lavorativi pieni non visti).
    # Un giorno FERIALE senza indice puo' essere un FESTIVO di borsa (l'indice non arrivera'
    # MAI) oppure l'indice non ancora pronto. Li distinguo guardando AVANTI: se un giorno
    # SUCCESSIVO ha l'indice, quello vuoto era un festivo -> lo salto. Solo se non c'e' nessun
    # giorno con dati dopo, e' il vero "non ancora pubblicato" -> mi fermo.
    # Senza questo, un festivo infrasettimanale (Labor Day 2026-09-07) bloccava il crawler
    # esattamente come faceva il sabato: il checkpoint restava fermo per sempre.
    while day < today:
        ev = daily_index_events(day, our_ciks)
        if ev is None:
            if not is_market_day(day):                  # weekend: indice mai pubblicato
                last_ok = day                           # consolidato: non ha filing da vedere
                day += datetime.timedelta(days=1)
                continue
            # feriale senza indice: festivo o non-ancora-pronto? decido dal futuro.
            if _has_later_index(day, today, our_ciks):
                print(f"  {day}: nessun indice ma ce n'e' uno successivo -> festivo, salto.")
                last_ok = day                           # consolidato: era chiuso, niente da vedere
                day += datetime.timedelta(days=1)
                continue
            print(f"  {day}: indice non ancora pubblicato, mi fermo qui.")
            break
        form4_ciks |= ev["4"]
        form8k_ciks |= ev["8-K"]
        fund_ciks |= ev["10-Q"] | ev["10-K"]
        last_ok = day
        sedute_fatte.append(day)        # solo i giorni con indice LETTO (non i weekend saltati)
        day += datetime.timedelta(days=1)

    # ALLARME STALENESS: se non e' stata processata NESSUNA SEDUTA mentre ce n'erano in attesa,
    # la raccolta e' FERMA. E' il sintomo esatto del bug del 2026-09-04, che resto' invisibile
    # per giorni perche' tutto il resto sembrava sano.
    # NB: guardo le SEDUTE processate, non last_ok. last_ok avanza anche solo saltando un
    # weekend, quindi un crawler bloccato il lunedi sembrerebbe "avanzato" per via del sabato.
    # Qui e' un avviso, non un'uscita: il resto del refresh (congress, prezzi, ranking) e'
    # indipendente da EDGAR e deve comunque girare. Il gate BLOCCANTE e' in checks.py, che
    # misura il ritardo del checkpoint in sedute e ferma il deploy.
    attese = [d for d in (start + datetime.timedelta(days=i)
                          for i in range(max((today - start).days, 0)))
              if is_market_day(d)]
    if attese and not sedute_fatte:
        print(f"  ATTENZIONE: nessuna seduta processata ma {len(attese)} in attesa "
              f"({attese[0]}..{attese[-1]}): la raccolta EDGAR e' FERMA.")
    elif len(attese) > len(sedute_fatte):
        print(f"  (sedute processate {len(sedute_fatte)}/{len(attese)}: le restanti al "
              f"prossimo run, indice non ancora pubblicato)")

    print(f"Eventi trovati: {len(form4_ciks)} Form 4, {len(form8k_ciks)} 8-K, "
          f"{len(fund_ciks)} 10-Q/10-K")

    # ── 2. Aggiorna insider, buyback, fondamentali solo sui ticker con eventi ──
    # lookback = giorni dal checkpoint (start) a oggi + margine: cattura i filing nuovi senza
    # riscaricare 3 mesi. I filing sono APPESI allo storico; il net-3-mesi lo calcola il fattore.
    lookback = max((today - start).days + 3, 7)
    update_insider(form4_ciks, c2t, today, lookback)
    update_buyback(form8k_ciks, c2t, today, lookback)
    # TUTTE le classi della societa' (04/12): c2t tiene un solo ticker per CIK, e GOOGL/FOXA/NWSA restavano coi
    # fondamentali del 29/08 mentre GOOG/FOX/NWS si aggiornavano (il ranking prende lo score migliore della coppia)
    fund_tickers = sorted(set(cons.loc[cons["CIK"].isin(fund_ciks), "ticker"]))
    if fund_tickers:
        print(f"Fondamentali: {len(fund_tickers)} ticker con nuovo 10-Q/10-K")
        try:
            fund_mod.update(tickers=fund_tickers)
        except Exception as e:
            print(f"  ATTENZIONE: fondamentali falliti ({e})")
    # RITARDO dei dati strutturati (04/12): un 10-Q depositato ma non ancora nel companyfacts di EDGAR (bilanci
    # congiunti, es. DUK/EXC/PCG) lascerebbe i fondamentali vecchi fino alla trimestrale dopo: li riprovo a ogni
    # giro (poche richieste) finche' EDGAR non li carica. data_status li elenca sul sito.
    try:
        lag = [x["ticker"] for x in fund_mod.lagging() if x["ticker"] not in fund_tickers]
        if lag:
            print(f"Fondamentali in ritardo su EDGAR, riprovo: {lag}")
            fund_mod.update(tickers=lag)
    except Exception as e:
        print(f"  ATTENZIONE: nuovo tentativo fondamentali in ritardo fallito ({e})")
    # RECUPERO constituents MANCANTI: il flusso event-driven sopra prende solo chi ha un NUOVO
    # 10-Q/10-K. Un constituent entrato nell'indice senza filing recente (o il cui scaricamento
    # falli' una volta) resterebbe SENZA fondamentali per sempre -> escluso dal ranking (serve
    # copertura >=5/6 fattori). Es. ILMN. Qui scarico i soli constituents assenti dal cache
    # fondamentali (update() senza `tickers` = ramo "mancanti", leggero se non ce ne sono).
    try:
        fund_mod.update()
    except Exception as e:
        print(f"  ATTENZIONE: recupero fondamentali mancanti fallito ({e})")

    # ── 3. Congress: fonte House, sempre (leggera) ──
    print("Congress: refresh (House PTR)")
    try:
        cong_mod.main()
    except Exception as e:
        print(f"  ATTENZIONE: congress fallito ({e})")

    # ── 3b. Short interest: FINRA (bisettimanale). Aggiorna la finestra recente e appende
    #        allo storico (dedup). Il segnale short warning si ricava poi dallo storico. ──
    print("Short interest: refresh (FINRA)")
    try:
        from src.collect import short_interest
        cutoff = (today - datetime.timedelta(days=60)).isoformat()   # solo rilevazioni recenti
        short_interest.main(since=cutoff)   # merge+dedup con lo storico esistente
    except Exception as e:
        print(f"  ATTENZIONE: short interest fallito ({e})")

    # ── 3b. Date delle trimestrali: solo i titoli con la prossima data superata ──
    # Le passate sono immutabili e la prossima si sposta di rado: rinfrescare tutto ogni giorno
    # sarebbe 500 chiamate yfinance per un dato che non cambia. update() riscarica solo chi ha la "prossima" gia'
    # superata (ha pubblicato e serve la successiva): pochi secondi. Guarda il CONTENUTO, non la data del file:
    # su GitHub il clone e' sempre nuovo (29/12, date ferme dal 09/10).
    try:
        from src.collect import earnings
        earnings.update()
    except Exception as e:
        print(f"NOTA: date trimestrali non aggiornate ({e}).")

    # ── 4. Prezzi + ranking (factor_ranking scarica i prezzi e ricalcola) ──
    # Lanciato come MODULO (-m src.rank.factor_ranking) con cwd=ROOT: cosi' il package
    # 'src' e' importabile (from src.paths import ...).
    from src.paths import ROOT_DIR
    ranking_cmd = [sys.executable, "-m", "src.rank.factor_ranking"]
    if no_prices:
        print("Prezzi: SALTATI (--no-prices). Ricalcolo ranking dai cache esistenti.")
        rc = subprocess.run(ranking_cmd + ["--no-download"], cwd=ROOT_DIR)
    else:
        print("Prezzi + ranking: factor_ranking")
        rc = subprocess.run(ranking_cmd, cwd=ROOT_DIR)
    if rc.returncode != 0:
        print("ATTENZIONE: factor_ranking ha fallito")

    # ── 5. Salva checkpoint ──
    if last_ok:
        save_checkpoint(last_ok)
        print(f"Checkpoint aggiornato a {last_ok}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-prices", action="store_true", help="salta il refresh prezzi (test)")
    ap.add_argument("--since", help="processa gli indici EDGAR da questa data (YYYYMMDD/ISO)")
    args = ap.parse_args()
    main(no_prices=args.no_prices, since=args.since)
