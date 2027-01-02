"""
checks.py — Sanity check / data-quality della pipeline. Girano come step finale di run_daily.

Non sono unit test: sono ASSERTION sui DATI prodotti (il sistema e' data-driven). Ognuno nasce
da un bug reale gia' successo. Due livelli:
  - FAIL (bloccante): dati corrotti -> run_daily NON deploya (non si pubblica spazzatura).
  - WARN (informativo): sospetto ma non fatale (es. 1 titolo con prezzo strano) -> segnala, prosegue.

Uso:  python -m src.checks            (stampa report, exit 1 se qualche FAIL)
run_daily lo chiama e blocca il deploy se ci sono FAIL.
"""
import json
import os

import pandas as pd

from src.paths import data, web, WEB_DIR
from src.rank import price_cache

RANKING = data("sp500_factor_ranking.csv")

# Ritardo massimo TOLLERATO del checkpoint EDGAR, in sedute di borsa. EDGAR pubblica l'indice
# un giorno dopo i prezzi (1 seduta di ritardo e' fisiologica) + 1 di margine per i cron che
# partono tardi. Oltre = la raccolta e' FERMA (bug Labor Day 2026-09-07). Vedi test_checks.py:
# alzarlo ritarda l'allarme di 1 giorno per unita' (con soglia 3 lo stallo resto' invisibile
# per 3 giorni mentre il sito mostrava segnali insider/buyback congelati).
EDGAR_LAG_MAX = 2


def sedute_da(sedute, day) -> int:
    """Sedute di borsa passate da `day` (esclusa) nel calendario `sedute` (l'indice del price
    cache): 0 = il checkpoint e' allineato all'ultima seduta. Fuori da run_checks per poterla
    testare in isolamento (test_checks.py): e' il conteggio da cui dipende l'allarme EDGAR."""
    return int((sedute > pd.Timestamp(day)).sum())


def ticker_fermi(cache, n_sedute: int = 3, universo: set | None = None) -> list:
    """Ticker con dato NULL su TUTTE le ultime `n_sedute` mentre la loro serie e' lunga (>3
    valori): un titolo consolidato che smette di aggiornarsi = download fallito in silenzio.
    Chi ha serie corta (IPO/reingresso) e' escluso: null iniziali legittimi.

    `universo` (se passato): insieme dei ticker ANCORA attivi (constituents correnti + benchmark
    + posizioni detenute). I ticker FUORI universo sono IGNORATI: un titolo uscito dall'S&P500
    (scissione/rimozione, es. BLDR/CTVA/PSKY/TAP/TTD a ott-2026) smette legittimamente di
    aggiornarsi e NON e' un download fallito -> non deve bloccare il deploy. Il check serve a
    prendere i titoli VIVI che si bucano, non le colonne morte dei titoli usciti dall'indice.

    Fuori da run_checks per il test (test_checks.py)."""
    recenti = cache.tail(n_sedute)
    cols = cache.columns if universo is None else [c for c in cache.columns if c in universo]
    return sorted(tk for tk in cols
                  if recenti[tk].isna().all() and cache[tk].notna().sum() > 3)


class Report:
    def __init__(self):
        self.fails, self.warns, self.oks = [], [], []

    def check(self, cond, msg, blocking=True):
        if cond:
            self.oks.append(msg)
        elif blocking:
            self.fails.append(msg)
        else:
            self.warns.append(msg)

    def ok(self):   # True se nessun FAIL
        return not self.fails

    def print(self):
        for m in self.oks:
            print(f"  [OK]   {m}")
        for m in self.warns:
            print(f"  [WARN] {m}")
        for m in self.fails:
            print(f"  [FAIL] {m}")
        # "check", non "test": gli unit test sulla LOGICA sono un conteggio a parte
        # (tests/, lanciati da run_daily prima di questi). Due numeri diversi nello stesso
        # output confondono se non si dice di cosa sono.
        print(f"\n  {len(self.oks)} check ok, {len(self.warns)} warning, {len(self.fails)} FAIL")


def run_checks() -> Report:
    r = Report()

    # ── PRICE CACHE ──
    c = price_cache.load()
    if not len(c):
        r.check(False, "price cache VUOTO", blocking=True)
    else:
        last = c.index.max()
        cov = c.loc[last].notna().sum() / c.shape[1]
        # 1. l'ultima data e' allineata (copertura ~piena): il bug del 3% oggi
        r.check(cov >= 0.9, f"cache ultima data {last.date()} copertura {cov*100:.0f}% (>=90%)", blocking=True)
        # 2. l'ultima data non e' nel futuro / non e' un giorno non-chiuso
        r.check(last <= price_cache._last_close(),
                f"cache ultima data {last.date()} <= ultima chiusura {price_cache._last_close().date()}", blocking=True)
        # 3. prezzi tutti positivi
        neg = (c.tail(5) <= 0).sum().sum()
        r.check(neg == 0, f"prezzi ultimi 5gg tutti > 0 (trovati {neg} <= 0)", blocking=False)
        # 4. benchmark presenti
        r.check("SPY" in c.columns and "SOXX" in c.columns, "benchmark SPY e SOXX nel cache", blocking=True)
        # 5. SALTI che la correzione automatica NON ha sistemato.
        #    price_cache.fix_splits() corregge da solo split non aggiustati (rapporto ~0.5,
        #    ~0.33, ~2.0) e glitch andata-e-ritorno. Qui resta cio' che NON e' riconducibile
        #    a nessuno dei due: MRNA che passa da 63 a 174 e ci RESTA non e' uno split
        #    (2.77 non e' un rapporto standard) ne' un errore isolato — puo' essere un evento
        #    societario vero, e correggerlo a caso sarebbe peggio che segnalarlo.
        #    Soglia 60%: i movimenti da earnings arrivano al 30-40% (SMCI, DELL, DDOG) e sono
        #    reali, quindi vanno lasciati passare senza rumore.
        rr = c.tail(90).pct_change().abs()
        anomali = [(tk, rr[tk].max() * 100) for tk in c.columns if rr[tk].max() > 0.60]
        r.check(not anomali,
                f"prezzi: {len(anomali)} ticker con salto >60% non spiegato da split"
                + (": " + ", ".join(f"{tk} {v:.0f}%" for tk, v in sorted(anomali, key=lambda x: -x[1])[:5])
                   if anomali else ""),
                blocking=False)
        # 6. TICKER FERMO: null nelle ultime 3 sedute mentre il resto del mercato ha il dato.
        #    Il check #1 guarda la copertura dell'ULTIMA seduta e la media resta alta anche se
        #    un singolo titolo e' bucato: PFE senza prezzo per 3 sedute (download fallito in
        #    silenzio su un ticker) passava inosservato finche' non faceva crashare l'export.
        #    Escludo chi ha serie CORTA (IPO/reingresso recente): li' i null iniziali sono
        #    legittimi. BLOCCANTE: uno score calcolato su un prezzo vecchio e' un dato sbagliato.
        #    UNIVERSO: solo i titoli ANCORA attivi (constituents correnti + benchmark + posizioni
        #    detenute). I titoli USCITI dall'S&P500 (es. BLDR/CTVA/PSKY/TAP/TTD a ott-2026) restano
        #    come colonne morte nel cache ma NON sono download falliti -> vanno ignorati, non devono
        #    bloccare il deploy. I detenuti restano controllati: se un portfolio tiene un titolo
        #    appena uscito e quello si buca davvero, lo vogliamo sapere.
        from src.portfolio.sector_etf_portfolio import ALL_ETFS
        universo = {"SPY", "SOXX"} | set(ALL_ETFS)
        try:
            con = pd.read_csv(data("sp500_constituents.csv"))
            universo |= set(con["Symbol"].astype(str).str.replace(".", "-", regex=False))
        except Exception:
            universo = None   # senza constituents, ricado sul controllo di TUTTE le colonne
        if universo is not None:
            for pid in ["core", "aggressive", "smartmoney", "smartdef", "bigmovers", "smartevent",
                        "contrarian", "contrarian_aggr", "momdrop", "minvar", "postearning", "regime",
                        "quality", "longterm", "longterm_all", "regime_dip", "sectoretf", "etfrebound", "sectorrebound", "sectorreboundlr", "cyberrebound", "sectorreboundclaude", "momentumpullbackclaude", "qualityclaude", "postearningclaude", "regimeclaude", "regimedipclaude", "aieventsclaude", "aggressiveclaude", "contrarianclaude", "claudeblend", "best4", "etoroplan", "multimom", "trendfollow", "smartdip", "balanced_dip", "ainews", "aireported", "aievents", "aimovers"]:
                p = data(f"portfolio_state_{pid}.json")
                if os.path.exists(p):
                    universo |= set(json.load(open(p)).get("positions", {}))
        fermi = ticker_fermi(c, n_sedute=3, universo=universo)
        r.check(not fermi,
                f"prezzi: {len(fermi)} ticker senza dato nelle ultime 3 sedute"
                + (": " + ", ".join(fermi[:8]) if fermi else ""),
                blocking=True)
        # 7. SEDUTA ATTESA (17/11, si opera davvero): il cache arriva all'ultima seduta NYSE gia' chiusa? Festivo e
        #    guasto di Yahoo hanno lo stesso aspetto (cache fermo): lo distingue solo il calendario. NON bloccante:
        #    il sito pubblica con il banner (data_status) e il giro di recupero riprova prima dell'apertura.
        from src.rank import nyse_calendar as nc
        exp = nc.expected_session()
        r.check(last >= exp, f"cache ultima seduta {last.date()} = seduta attesa {exp.date()} (calendario NYSE)",
                blocking=False)
        # 8. ETF della pagina NEWS (data/etf_prices.csv, download separato): il 17/11 Yahoo ha dato SPY vuoto e il
        #    file e' stato riscritto con la sola intestazione
        try:
            e = pd.read_csv(data("etf_prices.csv"), index_col=0, parse_dates=True)
            e_last = e["SPY"].dropna().index.max()
            r.check(len(e) >= 1000 and e_last >= last,
                    f"etf_prices: {len(e)} sedute, SPY al {e_last.date()} (cache al {last.date()})", blocking=False)
        except Exception as ex:
            r.check(False, f"etf_prices.csv illeggibile ({ex})", blocking=False)

    # ── RANKING ──
    if not os.path.exists(RANKING):
        r.check(False, "ranking CSV mancante", blocking=True)
        return r
    d = pd.read_csv(RANKING)
    r.check(450 <= len(d) <= 505, f"ranking {len(d)} titoli (450-505 attesi)", blocking=True)
    r.check(d["score_100"].between(0, 100).all(), "score_100 tutti in [0,100]", blocking=True)
    r.check(d["rank"].is_unique, "rank univoci (no duplicati)", blocking=True)
    # ogni fattore valorizzato per la maggioranza (un fattore che sparisce = bug)
    for f in ["value_p", "quality_p", "momentum_p", "lowrisk_p", "growth_p", "upside_p"]:
        frac = d[f].notna().mean()
        r.check(frac >= 0.85, f"{f} valorizzato {frac*100:.0f}% (>=85%)", blocking=False)
    # ...e titolo per titolo (04/12): la media all'85% non vede KEYS senza growth
    for f in ["value_p", "quality_p", "growth_p"]:
        miss = sorted(d.loc[d[f].isna(), "ticker"])
        r.check(not miss, f"{f}: {len(miss)} titoli senza il fattore" + (f": {', '.join(miss[:15])}" if miss else ""),
                blocking=False)

    # ── FONDAMENTALI NON CALCOLATI (04/12) ──
    # HSY/MNST/KIM con un EPS di anni prima, KEYS senza ricavi annuali: nessun check se ne accorgeva. Ogni voce
    # mancante col motivo (refresh_fundamentals.diagnose); i buchi legittimi (patrimonio negativo, societa' nuova)
    # si riconoscono dai dati e non compaiono. Non bloccante: dice dove serve un altro modo di calcolarli.
    try:
        from src.collect import refresh_fundamentals as rf
        gg = rf.gaps(tickers=set(d["ticker"]))
        # EPS mancante ma P/E gia' da capitalizzazione / utile (pe_note): sostituito, non un buco aperto (sotto)
        noted = set(d.loc[d["pe_note"].notna(), "ticker"]) if "pe_note" in d.columns else set()
        gg = [g for g in gg if not (g["metric"] == "eps_ttm" and g["ticker"] in noted)]
        by = {}
        for g in gg:
            by.setdefault(g["metric"], []).append(g)
        for m, lst in sorted(by.items()):
            r.check(False, f"fondamentali: {m} non calcolato per {len(lst)} titoli: "
                    + "; ".join(f"{g['ticker']} ({g['reason']})" for g in lst[:10])
                    + (f" e altri {len(lst) - 10}" if len(lst) > 10 else ""), blocking=False)
        if not gg:
            r.check(True, "fondamentali: tutti gli indicatori calcolati (salvo buchi legittimi)")
        # EPS dichiarato incoerente con l'utile (split non riportato?): il ranking ha messo capitalizzazione / utile
        if "pe_note" in d.columns:
            off = [(t, str(n)[8:]) for t, n in zip(d["ticker"], d["pe_note"]) if str(n).startswith("eps_off:")]
            miss = sorted(t for t, n in zip(d["ticker"], d["pe_note"]) if n == "eps_missing")
            r.check(not off, f"fondamentali: {len(off)} titoli con EPS incoerente con l'utile (P/E sostituito da "
                    f"capitalizzazione/utile): " + ", ".join(f"{t} x{x}" for t, x in off), blocking=False)
            r.check(not miss, f"fondamentali: {len(miss)} titoli senza EPS (P/E da capitalizzazione/utile): "
                    + ", ".join(miss), blocking=False)
    except Exception as e:
        r.check(False, f"fondamentali: diagnosi non riuscita ({e})", blocking=False)

    # ── SMART MONEY coerente (flag <-> sign) ──
    n_sm = (d["smart_money"] > 0).sum()
    r.check(0 <= n_sm <= 200, f"smart_money attivo su {n_sm} titoli (0-200 plausibile)", blocking=False)
    # smart_bonus = BONUS diretto sullo score (non un percentile 0-100): INTERO in [-5, +10].
    # Intercetta la regressione "e' tornato un profilo 0-100" (avrebbe valori >10 o non interi).
    # NB: bonus 0 NON implica assenza di segnale: puo' essere un segnale bullish e uno short
    # che si ANNULLANO (es. insider +1, short -1 -> grezzo 0). Il badge/nota lo segnala comunque.
    if "smart_bonus" in d.columns:
        sb = d["smart_bonus"].dropna()
        r.check(sb.between(-5, 10).all(), f"smart_bonus in [-5,+10] (min {sb.min()}, max {sb.max()})", blocking=True)
        r.check((sb == sb.round()).all(), "smart_bonus: tutti interi (nessun decimale)", blocking=True)

    # ── i marker del grafico usano lo stesso criterio del fattore? ──
    # I politici contano solo se AMMESSI (alpha positivo su una finestra breve). Segnare sul
    # grafico anche gli altri li farebbe sembrare segnali: successo con UBER, dove l'acquisto
    # di un politico non qualificato appariva identico a quello di Pelosi.
    try:
        import glob as _glob
        from src.collect import congress_stats
        ammessi = set(congress_stats.filer_weights())
        tr = pd.read_csv(data("congress_trades.csv"))
        tr = tr[(tr["type"] == "P") & (~tr["filer"].isin(ammessi))]
        # per ognuno dei primi ticker con un politico NON ammesso, il marker non deve esserci
        sbagliati = []
        for tk in list(dict.fromkeys(tr["ticker"]))[:40]:
            p = os.path.join(WEB_DIR, "prices", f"{tk}.json")
            if not os.path.exists(p):
                continue
            date_no = set(tr.loc[tr["ticker"] == tk, "filed_date"].astype(str).str[:10])
            j = json.load(open(p))
            for s in j.get("signals", []):
                if s["type"] == "politician" and s["date"] in date_no:
                    # potrebbe esserci ANCHE un politico ammesso nello stesso giorno
                    amm = pd.read_csv(data("congress_trades.csv"))
                    same = amm[(amm["ticker"] == tk) & (amm["filed_date"].astype(str).str[:10] == s["date"])
                               & (amm["filer"].isin(ammessi))]
                    if not len(same):
                        sbagliati.append(f"{tk} {s['date']}")
        r.check(not sbagliati,
                f"grafico: {len(sbagliati)} marker politician da filer non ammessi"
                + (f" ({', '.join(sbagliati[:3])})" if sbagliati else ""),
                blocking=False)
    except Exception:
        pass

    # ── storico del ranking: sta accumulando? ──
    # E' append-only e non ricostruibile: se smettesse di crescere (eccezione silenziosa nel
    # factor_ranking, path sbagliato) nessuno se ne accorgerebbe finche' non servisse — e a
    # quel punto i giorni sarebbero persi.
    p = data("ranking_history.csv")
    if os.path.exists(p):
        try:
            rhst = pd.read_csv(p, usecols=["date", "ticker"])
            n_sed = rhst["date"].nunique()
            ultima = max(rhst["date"])
            r.check(ultima == str(c.index.max().date()) if len(c) else True,
                    f"ranking_history: ultima seduta {ultima} ({n_sed} in archivio)",
                    blocking=False)
            dup = rhst.duplicated(subset=["date", "ticker"]).sum()
            r.check(dup == 0, f"ranking_history: {dup} righe duplicate (data+ticker)",
                    blocking=False)
        except Exception as e:
            r.check(False, f"ranking_history illeggibile ({e})", blocking=False)

    # ── storico degli INGRESSI (04/12): la seduta del ranking deve avere la sua fotografia in data/history/ ──
    # (composizione, dati di mercato, pesi dei politici): un'eccezione nel record_day non blocca il giro, quindi
    # senza questo controllo i giorni persi si scoprirebbero solo al primo test sul passato
    if len(c):
        try:
            from src.collect import input_history
            day = str(c.index.max().date())
            rec = input_history.recorded(day)
            r.check(rec["market"] >= 400 and rec["members"] >= 400 and rec["weights"],
                    f"storico ingressi {day}: {rec['market']} titoli di mercato, {rec['members']} in composizione, "
                    f"pesi politici {'si' if rec['weights'] else 'NO'} (data/history/)", blocking=False)
            # sedute rimaste senza fotografia anche dopo il recupero da git di record_day
            miss = input_history.missing_days(day)
            r.check(not miss, f"storico ingressi: sedute senza fotografia {miss or 'nessuna'}", blocking=False)
        except Exception as e:
            r.check(False, f"storico ingressi illeggibile ({e})", blocking=False)

    # ── buyback IN ATTESA di verifica LLM ──
    # Se la verifica fallisce (chiave mancante, limiti, rete) i candidati restano in buyback_pending.csv
    # invece di entrare nello storico. Prima entravano NON verificati in silenzio (30 falsi su 33 tra
    # settembre e ottobre 2026): ora il problema deve essere visibile.
    p = data("buyback_pending.csv")
    if os.path.exists(p):
        try:
            pend = pd.read_csv(p)
            oldest = pd.to_datetime(pend["filed"], errors="coerce").min()
            from src import llm
            # 01/01/2027: con la verifica di Claude sul PC l'attesa e' normale fino al giro del PC (8:00/13:00 dei
            # giorni feriali): avviso solo se un candidato aspetta da piu' di 5 giorni
            late = pd.isna(oldest) or (pd.Timestamp.now() - oldest).days > 5
            if llm.WHERE != "pc" or late:
                r.check(False, f"buyback: {len(pend)} candidati IN ATTESA di verifica LLM (il piu' vecchio del "
                               f"{oldest.date() if pd.notna(oldest) else '?'}): "
                               + ("il giro di Claude sul PC non li verifica, guarda i suoi log" if llm.WHERE == "pc"
                                  else "controlla GROQ_API_KEY e i log"), blocking=False)
        except Exception as e:
            r.check(False, f"buyback_pending illeggibile ({e})", blocking=False)

    # ── il portfolio smartmoney trova candidati? ──
    # Se il pool si svuotasse — formula del bonus cambiata, segnali tutti scaduti — il
    # portafoglio non potrebbe piu' ruotare e resterebbe fermo senza che nulla lo segnali.
    # La soglia NON e' scritta qui: la leggo dal filtro vero, altrimenti si disallinea (ed e'
    # successo: cambiata la scala del bonus da 6-10 a 5-10, il filtro e' passato a >=7 e
    # questo check continuava a guardare >=8 dando un falso allarme).
    if "smart_bonus" in d.columns:
        try:
            from src.export.export_portfolio import FILTER_SPEC
            thr = FILTER_SPEC["smartmoney"]["all"]["smartmoney"]
        except Exception:
            thr = 7
        n8 = int((d["smart_bonus"] >= thr).sum())
        r.check(n8 >= 5, f"smartmoney: {n8} titoli con SMART >= +{thr} (>=5 per poter ruotare)",
                blocking=False)

    # ── STORICI (date monotone, no duplicati per chiave) ──
    for name, keys in [("insider_trades.csv", ["ticker", "insider", "code", "filed_date", "value"]),
                       ("buyback_history.csv", ["ticker", "filed_date"]),
                       ("congress_trades.csv", ["filer", "ticker", "type", "txn_date", "filed_date"])]:
        p = data(name)
        if os.path.exists(p):
            h = pd.read_csv(p, dtype=str)
            dups = h.duplicated(subset=[k for k in keys if k in h.columns]).sum()
            r.check(dups == 0, f"{name}: {dups} righe duplicate", blocking=False)

    # ── FRESCHEZZA della raccolta (dati STALE, non corrotti) ──
    # Nasce dal bug del 2026-09-04: il crawler EDGAR usciva con break sul primo giorno senza
    # indice, e siccome nei weekend l'indice non esiste si BLOCCAVA al primo sabato. Il
    # checkpoint resto' fermo al 28/08 per giorni. NESSUN check se ne accorse: il ranking era
    # completo (497 titoli), gli score validi, i JSON ben formati -> tutto verde, ma i segnali
    # insider/buyback erano CONGELATI. I check di allora vedevano solo dati CORROTTI, non dati
    # VECCHI. Questi guardano quanto e' indietro la raccolta rispetto alle sedute di borsa.
    if len(c):
        sedute = c.index                       # date delle sedute (il calendario di borsa reale)
        _sedute_da = lambda day: sedute_da(sedute, day)   # noqa: E731

        # 1. CHECKPOINT EDGAR: e' il cursore della raccolta insider/buyback/fondamentali.
        #    Soglia in EDGAR_LAG_MAX (vedi la costante in cima). Con un blocco che CRESCE il
        #    ritardo si accumula 1 seduta al giorno: la vecchia soglia 3 lo lasciava invisibile
        #    per 3 giorni (crawler fermo sul Labor Day 2026-09-07 -> allarme solo a ritardo 4).
        cp_file = data("edgar_checkpoint.json")
        if os.path.exists(cp_file):
            try:
                cp = json.load(open(cp_file))["last_processed_date"]
                lag = _sedute_da(cp)
                r.check(lag <= EDGAR_LAG_MAX,
                        f"checkpoint EDGAR {cp}: {lag} sedute di ritardo (<={EDGAR_LAG_MAX})",
                        blocking=True)
            except (KeyError, ValueError) as e:
                r.check(False, f"edgar_checkpoint.json illeggibile ({e})", blocking=True)

        # 2. STORICI che il crawler alimenta: se il crawler si blocca, smettono di crescere.
        #    Soglie larghe e differenziate per FREQUENZA REALE della fonte, non uniformi:
        #    i Form 4 arrivano ogni giorno di borsa; gli annunci di buyback sono sporadici
        #    (72 in 6 mesi) e i PTR dei politici hanno ~30-45gg di ritardo di deposito.
        for name, col, max_sedute in [("insider_trades.csv", "filed_date", 5),
                                      ("buyback_history.csv", "filed_date", 45),
                                      ("congress_trades.csv", "filed_date", 30)]:
            p = data(name)
            if not os.path.exists(p):
                continue
            h = pd.read_csv(p, usecols=[col])
            last_f = pd.to_datetime(h[col], errors="coerce").max()
            if pd.isna(last_f):
                r.check(False, f"{name}: nessuna data valida in {col}", blocking=False)
                continue
            lag = _sedute_da(last_f)
            # non bloccante: una fonte lenta (EDGAR indietro, Congress in pausa) non e'
            # un dato corrotto e non deve fermare il deploy. Il checkpoint sopra, si.
            r.check(lag <= max_sedute,
                    f"{name}: ultimo filing {last_f.date()}, {lag} sedute fa (<={max_sedute})",
                    blocking=False)

    # ── FORWARD TEST (storico senza date duplicate) ──
    for pid in ["core", "aggressive", "smartmoney", "smartdef", "bigmovers", "smartevent", "contrarian",
                "contrarian_aggr", "momdrop", "minvar", "postearning", "regime", "quality", "longterm", "longterm_all", "regime_dip", "smartdip", "balanced_dip", "ainews", "aireported", "aievents", "aimovers", "cyberrebound"]:
        p = data(f"portfolio_state_{pid}.json")
        if os.path.exists(p):
            st = json.load(open(p))
            dates = [h["date"] for h in st.get("history", [])]
            r.check(len(dates) == len(set(dates)),
                    f"portfolio {pid}: storico senza date duplicate ({len(dates)} punti, {len(set(dates))} uniche)",
                    blocking=False)

    # ── JSON FRONTEND (esistono, parsano, hanno i campi) ──
    for fname, key in [("ranking.json", "stocks"), ("portfolios.json", "portfolios"),
                       ("recap.json", "per_portfolio"),
                       ("politicians.json", "filers"), ("insider.json", "tickers"),
                       ("buyback.json", "tickers"), ("short.json", "recent")]:
        p = web(fname)
        try:
            j = json.load(open(p))
            r.check(key in j and len(j[key]) > 0, f"{fname}: valido, {len(j[key])} record", blocking=True)
        except Exception as e:
            r.check(False, f"{fname}: invalido/mancante ({e})", blocking=True)

    # ── ranking.json: smartmoney = BONUS (non percentile 0-100) ──
    # Protegge il frontend: la colonna/barra SMART assume il bonus (-5..+10). Se qualcuno
    # rimettesse il vecchio profilo 0-100, i valori sforerebbero e la barra bipolare si romperebbe.
    try:
        stocks = json.load(open(web("ranking.json")))["stocks"]
        sms = [s["smartmoney"] for s in stocks if s.get("smartmoney") is not None]
        r.check(all(-5 <= v <= 10 for v in sms),
                f"ranking.json smartmoney in [-5,+10] (bonus, non 0-100): {len(sms)} valorizzati",
                blocking=True)
    except Exception as e:
        r.check(False, f"ranking.json: check smartmoney fallito ({e})", blocking=True)

    # ── cronologia RECENT nelle sezioni smart money ──
    # Ogni sezione ha una tab con i singoli episodi (chi/quando/com'e' andata): se resta
    # vuota la tab c'e' ma non mostra nulla, e a colpo d'occhio sembra che non ci siano
    # stati eventi invece che un export rotto.
    for fname, key, lbl in [("politicians.json", "trades", "trade dei politici"),
                            ("insider.json", "recent", "acquisti insider"),
                            ("buyback.json", "recent", "annunci buyback"),
                            ("short.json", "recent", "short spike")]:
        try:
            jj = json.load(open(web(fname)))
            n = len(jj.get(key, []))
            r.check(n > 0, f"{fname}: {n} {lbl} nella cronologia", blocking=False)
        except Exception as e:
            r.check(False, f"{fname}: cronologia illeggibile ({e})", blocking=False)

    # ── short.json: event study presente e coerente con le altre sezioni ──
    # La sezione SHORT ha la stessa struttura di insider/buyback (overall per tf + per azienda).
    # L'EFFECT collettivo deve restare NEGATIVO (e' la ragione d'essere del malus): se diventa
    # positivo su tutte le finestre, il segnale non ha piu' base empirica -> warning.
    try:
        sj = json.load(open(web("short.json")))
        ov = sj.get("overall", {})
        r.check(all(tf in ov and ov[tf] for tf in ["1m", "2m", "3m", "6m"]),
                "short.json: event study 1m/2m/3m/6m presente", blocking=False)
        effs = [ov[tf].get("effect") for tf in ov if ov.get(tf)]
        r.check(any(e is not None and e < 0 for e in effs),
                f"short.json: effect collettivo negativo su almeno una finestra ({effs})", blocking=False)
    except Exception as e:
        r.check(False, f"short.json: check event study fallito ({e})", blocking=False)

    # ── PORTFOLIO performance live (protegge la scrittura di ret_live) ──
    try:
        pf = json.load(open(web("portfolios.json")))["portfolios"]
        for p in pf:
            pid = p["id"]
            # 1. ret_live valorizzato per ogni titolo (il calcolo non si e' rotto)
            rls = [h.get("ret_live") for h in p["holdings"]]
            r.check(all(x is not None for x in rls),
                    f"{pid}: ret_live presente per tutti i titoli", blocking=False)
            # 2. start <= ultima data (non nel futuro -> ret_live sballato)
            r.check(pd.Timestamp(p["start"]) <= price_cache.load().index.max() if len(c) else True,
                    f"{pid}: start {p['start']} <= ultimo prezzo", blocking=False)
            # 3. INVARIANTE (disattivato): la media ret_live dei titoli eguagliava la perf solo nel
            #    modello equal-weight puro. Ora TUTTI i portafogli ACCUMULANO (ribilanciati: +EUR2000
            #    sui top-5 persistenti; event-driven: entrate scaglionate) -> i titoli hanno pesi
            #    diversi e la media semplice non eguaglia piu' il rendimento. L'invariante vero e'
            #    ora REAL == CUM del day-by-day (verificato in export, formula universale).
            pass
    except Exception as e:
        r.check(False, f"portfolio live checks: errore ({e})", blocking=False)

    # --- CRITERI DEL BUSINESS (17/12): debito non letto e storia mancante, da data/criteria_checks.json scritto da
    # stock_criteria (src/rank/criteria_checks.py). Non bloccanti: la pagina titolo resta, ma un giudizio e' sbagliato
    from src.rank import criteria_checks
    cc = criteria_checks.load()
    if cc is None:
        r.check(False, "criteria_checks.json: assente (stock_criteria non ha girato?)", blocking=False)
    else:
        du, sh = cc.get("debt_unread") or [], cc.get("short_history") or []
        r.check(not du, f"criteri: debito letto per tutti i non finanziari con interessi"
                        + (f" — NON letto per {len(du)}: {', '.join(x['t'] for x in du[:15])}" if du else ""),
                blocking=False)
        r.check(not sh, f"criteri: almeno {criteria_checks.MIN_YEARS} esercizi per chi e' nell'indice da "
                        f"{criteria_checks.MEMBER_YEARS}+ anni"
                        + (f" — mancano per {len(sh)}: {', '.join(x['t'] for x in sh[:15])}" if sh else ""),
                blocking=False)
        cm = cc.get("cash_misplaced") or []
        r.check(not cm, "criteri: nessuna cassa operativa finita fra gli investimenti (crediti ceduti)"
                        + (f" — per {len(cm)}: {', '.join(x['t'] for x in cm[:15])}" if cm else ""), blocking=False)

    return r


if __name__ == "__main__":
    import sys
    print("=== SANITY CHECKS ===")
    rep = run_checks()
    rep.print()
    sys.exit(0 if rep.ok() else 1)
