"""
run_daily.py — Collante del cron: aggiorna TUTTO in un colpo, in sequenza.

Catena completa (da lanciare dopo la CHIUSURA del mercato USA, cosi' i prezzi sono
chiusure ufficiali e non intraday sporchi):

  1. refresh_orchestrator.py  -> eventi EDGAR (insider/buyback/fondamentali) + congress
                                 + prezzi freschi + ricalcolo fattori + ranking
  2. portfolio.py             -> avanza il forward test di un "giorno" (ordini + valore vs S&P)
  3. export_json.py           -> web/ranking.json      (pagina ranking)
  4. export_portfolio.py      -> web/portfolios.json   (pagina portfolio + grafico)
  5. unit test + sanity check -> DOPPIO GATE prima di pubblicare:
       - unittest discover tests: la LOGICA (calendario di borsa, scansione EDGAR).
         Serve perche' un crawler bloccato produce dati VECCHI, non corrotti: nessuna
         assertion sui CSV lo vede (bug del 2026-09-04, passato inosservato per giorni).
       - src.checks: i DATI prodotti (copertura, range, freschezza del checkpoint).
  6. git push (opzionale)     -> Netlify auto-deploya il frontend aggiornato

Uso:
  python run_daily.py                # catena completa senza push (per test locale)
  python run_daily.py --push         # + commit & push (deploy Netlify)
  python run_daily.py --no-prices    # salta il download prezzi (test veloce dai cache)
  python run_daily.py --skip-refresh # salta l'orchestrator (solo export dai dati esistenti)

Ogni step logga esito e durata. Se uno step FALLISCE, la catena si ferma (fail-fast):
meglio non deployare dati a meta' che pubblicare un ranking corrotto.
"""
import argparse
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import time
import datetime


from src.paths import ROOT_DIR   # tutti i sotto-processi girano da qui (per importare 'src')
from src import llm              # llm.skip_here(): brief e 8-K fatti da Claude sul PC (01/01/2027)


def sync_memory():
    """Copia i .md della memoria (~/.claude/projects/<proj>/memory) in ./memory del progetto,
    cosi' la memoria e' versionata col deploy e non si perde cambiando macchina. La sorgente
    resta ~/.claude (Claude Code la carica da li all'avvio); ./memory ne e' sempre l'ultima copia."""
    # cartella del progetto in ~/.claude/projects: il percorso della root con i caratteri non alfanumerici -> "-"
    # (calcolata, non scritta: niente nome utente nel codice pubblico, 26/12)
    base = os.path.join(os.path.expanduser("~"), ".claude", "projects")
    want = re.sub(r"[^A-Za-z0-9]", "-", ROOT_DIR).lower()
    proj = next((d for d in (os.listdir(base) if os.path.isdir(base) else []) if d.lower() == want), None)
    if proj is None:
        return
    src_dir = os.path.join(base, proj, "memory")
    dst_dir = os.path.join(ROOT_DIR, "memory")
    if not os.path.isdir(src_dir):
        return
    os.makedirs(dst_dir, exist_ok=True)
    n = 0
    for f in glob.glob(os.path.join(src_dir, "*.md")):
        shutil.copy2(f, dst_dir)
        n += 1
    print(f"[OK] memory sync -- {n} file .md -> ./memory")


def step(name: str, cmd: list) -> bool:
    """Esegue un comando (dalla root del progetto), logga durata ed esito."""
    print(f"\n{'='*60}\n>> {name}\n{'='*60}")
    t0 = time.time()
    rc = subprocess.run(cmd, cwd=ROOT_DIR)
    dt = time.time() - t0
    ok = rc.returncode == 0
    print(f"[{'OK' if ok else 'FAIL'}] {name} -- {dt:.0f}s (exit {rc.returncode})")
    return ok


def git_deploy() -> bool:
    """Commit & push del frontend aggiornato. Netlify auto-deploya sul push.
    Dal 26/12 i dati stanno nel repo privato in store/ (il codice e' pubblico): se c'e', salva li' (publish_store)."""
    today = datetime.date.today().isoformat()
    if os.path.isdir(os.path.join(ROOT_DIR, "store", ".git")):
        from src.orchestrate import publish_store
        try:
            print(f"sito: {publish_store.copy_site()} file copiati in store/web")
            publish_store.publish(["data", "web", "memory", *publish_store.SITE_FILES], f"data: daily refresh {today}")
            return True
        except Exception as e:
            print(f"[FAIL] salvataggio nel repo dei dati: {e}")
            return False
    # web/ e data/ INTERI, non un elenco file per file: quella lista andava aggiornata a
    # ogni export nuovo e si era gia' disallineata (mancavano big_movers.csv e movers.json).
    # Cosa NON deve entrare e' scritto in .gitignore — un posto solo, non due elenchi da
    # tenere allineati a mano.
    subprocess.run(["git", "add", "web", "data", "memory"], cwd=ROOT_DIR)
    # commit; se non c'e' nulla da committare, git ritorna 1 ma non e' un errore
    r = subprocess.run(["git", "commit", "-m", f"data: daily refresh {today}"], cwd=ROOT_DIR)
    if r.returncode != 0:
        print("  (niente da committare o commit fallito — provo comunque il push)")
    return subprocess.run(["git", "push"], cwd=ROOT_DIR).returncode == 0


LLM_ERRORS = os.path.join(ROOT_DIR, "data", "llm_errors.json")


def _buyback_llm_error(t_start: float) -> str | None:
    """Errore della verifica LLM dei buyback scritta IN QUESTO run (refresh_orchestrator), o None."""
    p = os.path.join(ROOT_DIR, "data", "buyback_verify_status.json")
    try:
        st = json.load(open(p))
        run = datetime.datetime.strptime(st["run"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc)
        if run.timestamp() >= t_start and st.get("ok") is False:
            return st.get("error") or "verifica fallita"
    except Exception:
        pass
    return None


def _snap_asof(day: str):
    """Seduta (market_asof) della pagina NEWS del giorno, None se non c'e'."""
    try:
        return json.load(open(os.path.join(ROOT_DIR, "web", "daily", f"{day}.json"), encoding="utf-8")).get("market_asof")
    except Exception:
        return None


def release_block(py: str, llm_errors: list, rebuild: bool = True):
    """4e: voti degli 8-K (giorni rimasti incompleti, giorno prima, buchi recenti, poi l'ultimo giorno). Dal giro
    quotidiano e, con llm.WHERE = "pc", da Claude sul PC (src.orchestrate.pc_llm, rebuild=False: i portafogli AI li
    rifa' il giro di esportazione su GitHub). Gli errori finiscono in llm_errors."""
    # giorni precedenti con titoli rimasti senza voto (data/release_pending.json): si rifanno solo quelli
    try:
        _pend = json.load(open(os.path.join(ROOT_DIR, "data", "release_pending.json"), encoding="utf-8"))
    except Exception:
        _pend = {}
    def _pend_msg(d=None):                  # titoli rimasti senza voto, per la mail di GitHub
        try:
            allp = json.load(open(os.path.join(ROOT_DIR, "data", "release_pending.json"), encoding="utf-8"))
        except Exception:
            allp = {}
        d = d or (max(allp) if allp else None)   # senza giorno: il piu' recente rimasto incompleto
        left = list(allp.get(d) or [])
        return (f"{d}: {len(left)} comunicati 8-K senza voto ({', '.join(left[:15])}) -> giorno NON pubblicato, "
                "portafogli AI senza quel giorno; il giro dopo rifa' solo quelli") if left else "vedi il log dello step"
    _redo = sorted(_pend)[-3:]               # al massimo gli ultimi 3 giorni: piu' vecchi non servono piu'
    # RICONTROLLO DEL GIORNO PRIMA (04/11): un 8-K che al momento del giro non era ancora nell'elenco EDGAR non
    # risulta "fallito", semplicemente manca (LNT il 30/10). Rifacendo il giorno precedente si valutano SOLO i
    # titoli senza nessun voto (i voti gia' pubblicati restano), con l'orario di adesso: niente retroattivi.
    try:
        _days = sorted(glob.glob(os.path.join(ROOT_DIR, "web", "daily", "2*.json")))
        _prev = os.path.basename(_days[-2])[:10] if len(_days) >= 2 else None
    except Exception:
        _prev = None
    if _prev and _prev not in _redo:
        _redo.append(_prev)
    # BUCHI NELLE ULTIME GIORNATE (10/12): anche le giornate piu' vecchie del giorno prima con 8-K senza voto
    # (giro saltato, elenco EDGAR incompleto allora). Voto con l'orario di adesso: niente ingressi retroattivi.
    try:
        from src.brief.release_score import incomplete_days
        _gaps = incomplete_days([os.path.basename(p)[:10] for p in _days[-11:-1]])
        if _gaps:
            print(f"  release score: giornate con 8-K senza voto da completare: {_gaps}")
        _redo += [d for d in _gaps if d not in _redo]
    except Exception as e:
        print(f"  [WARN] controllo dei buchi nei voti 8-K non riuscito: {e}")
    for _d in sorted(_redo):
        if not step(f"4e Comunicati 8-K da completare del {_d}", [py, "-m", "src.brief.release_score", "--day", _d]):
            llm_errors.append({"step": f"4e release score {_d}", "error": _pend_msg(_d)})
    if not step("4e Aspetti dai comunicati 8-K (LLM)", [py, "-m", "src.brief.release_score"]):
        print("  [WARN] release score incompleto: il giorno non e' pubblicato, portafogli AI senza i voti di oggi")
        llm_errors.append({"step": "4e release score", "error": _pend_msg()})
    # 4f. I portafogli AI usano gli score: ricostruiti DOPO il news score del giorno. Non bloccante.
    elif rebuild and not step("4f AI portfolio con gli score di oggi", [py, "-m", "src.portfolio.ai_news_portfolio"]):
        print("  [WARN] ai_news_portfolio fallito: restano gli stati del passo 2l")
    # avviso del fornitore (modello ritirato, Groq giu'): messaggio chiaro nella mail
    _alf = os.path.join(ROOT_DIR, "data", "release_alert.json")
    try:
        llm_errors.append({"step": "4e release score", "error": json.load(open(_alf, encoding="utf-8"))["error"]})
        os.remove(_alf)
    except Exception:
        pass
    # titoli pubblicati come NON valutati (2 giri falliti): il giorno e' uscito, ma l'avviso arriva lo stesso
    _skp = os.path.join(ROOT_DIR, "data", "release_skipped.json")
    try:
        for _d, _tks in json.load(open(_skp, encoding="utf-8")).items():
            llm_errors.append({"step": f"4e release score {_d}", "error": f"{len(_tks)} comunicati 8-K pubblicati "
                               f"come NON valutati dopo 2 giri falliti ({', '.join(_tks)}): i portafogli AI non li comprano"})
        os.remove(_skp)
    except Exception:
        pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--push", action="store_true", help="commit & push (deploy Netlify)")
    ap.add_argument("--no-prices", action="store_true", help="salta il download prezzi")
    ap.add_argument("--skip-refresh", action="store_true", help="salta l'orchestrator (solo export)")
    args = ap.parse_args()

    py = sys.executable
    t_start = time.time()
    # ERRORI LLM: non fermano il run (ranking e portafogli non dipendono dall'LLM e vanno pubblicati),
    # ma vengono raccolti in data/llm_errors.json; il workflow, DOPO il push, fa fallire il run se ce ne
    # sono (run rosso su GitHub + mail). Con --push qui, stesso comportamento: deploy, poi exit 1.
    llm_errors = []
    print(f"===  RUN DAILY {datetime.datetime.now():%Y-%m-%d %H:%M}  ===")

    # 1. Refresh dati + ranking
    if not args.skip_refresh:
        cmd = [py, "-m", "src.orchestrate.refresh_orchestrator"]
        if args.no_prices:
            cmd.append("--no-prices")
        if not step("1/4 Refresh dati + ranking (orchestrator)", cmd):
            print("\n[FAIL] STOP: refresh fallito, non proseguo (non deployo dati a meta').")
            sys.exit(1)
        e = _buyback_llm_error(t_start)
        if e:
            llm_errors.append({"step": "verifica buyback (LLM)", "error": e})
    else:
        print("\n>> 1/4 Refresh SALTATO (--skip-refresh)")

    # 1b. DEPOSITI EDGAR (8-K con item, 10-Q/10-K): date VERE dei risultati (badge REP, big movers, POST
    # EARNING) e dei bilanci (flag FILED). Prima di portafogli ed export, che li usano. NON bloccante:
    # se fallisce restano i depositi gia' in archivio (e il calendario prima dell'archivio).
    if not step("1b Depositi EDGAR (risultati e bilanci)", [py, "-m", "src.collect.filings"]):
        print("  [WARN] aggiornamento depositi fallito: uso l'archivio esistente")

    # 2. Avanza il forward test del portafoglio
    # i ribilanciati (core/aggr/smart) si RICOSTRUISCONO da zero col modello accumulo+cuscinetto
    # (idempotente, come gli event-driven) -> rebuild_rebal sostituisce il vecchio portfolio.py
    # che AVANZAVA lo stato. Cosi' la storia e' sempre coerente col modello corrente.
    if not step("2/4 Forward test ribilanciati (rebuild)", [py, "-m", "src.portfolio.rebuild_rebal"]):
        print("\n[FAIL] STOP: portfolio fallito.")
        sys.exit(1)

    # 2a. SMART MONEY DIP: stesse regole di smartmoney, solo titoli in storno a 1 mese (idempotente)
    if not step("2a Forward test smart money dip", [py, "-m", "src.portfolio.smart_dip_portfolio"]):
        print("\n[FAIL] STOP: smart_dip_portfolio fallito.")
        sys.exit(1)

    # 2b. BALANCED DIP: titoli con tutti i fattori >= 40 in storno a 1 mese (idempotente)
    if not step("2b Forward test balanced dip", [py, "-m", "src.portfolio.balanced_dip_portfolio"]):
        print("\n[FAIL] STOP: balanced_dip_portfolio fallito.")
        sys.exit(1)

    # 2b. Portafoglio EVENT-DRIVEN big movers (ricostruito dallo storico eventi, idempotente)
    if not step("2b Forward test big movers", [py, "-m", "src.portfolio.big_movers_portfolio"]):
        print("\n[FAIL] STOP: big_movers_portfolio fallito.")
        sys.exit(1)

    # 2c. Portafoglio EVENT-DRIVEN smart money (entra/esce sul segnale, idempotente)
    if not step("2c Forward test smart event", [py, "-m", "src.portfolio.smart_event_portfolio"]):
        print("\n[FAIL] STOP: smart_event_portfolio fallito.")
        sys.exit(1)

    # 2d. Portafoglio EVENT-DRIVEN contrarian value-stabile (idempotente)
    if not step("2d Forward test contrarian", [py, "-m", "src.portfolio.contrarian_portfolio"]):
        print("\n[FAIL] STOP: contrarian_portfolio fallito.")
        sys.exit(1)

    # 2e. Portafoglio EVENT-DRIVEN contrarian aggressive "pullback in uptrend" (idempotente)
    if not step("2e Forward test contrarian aggressive",
                [py, "-m", "src.portfolio.contrarian_aggressive_portfolio"]):
        print("\n[FAIL] STOP: contrarian_aggressive_portfolio fallito.")
        sys.exit(1)

    # 2f. Portafoglio EVENT-DRIVEN minimum variance (diversificatore low-beta, idempotente)
    if not step("2f Forward test minimum variance", [py, "-m", "src.portfolio.minvar_portfolio"]):
        print("\n[FAIL] STOP: minvar_portfolio fallito.")
        sys.exit(1)

    # 2g. Portafoglio EVENT-DRIVEN smart money POST-EARNING (balzo del bonus entro 3 sedute
    #     dall'earning, idempotente)
    if not step("2g Forward test post earning", [py, "-m", "src.portfolio.post_earning_portfolio"]):
        print("\n[FAIL] STOP: post_earning_portfolio fallito.")
        sys.exit(1)

    # 2h. SECTOR MOMENTUM VALUE: top-3 settori per momentum 12-1 -> 2 titoli value per settore (idempotente)
    if not step("2h Forward test regime", [py, "-m", "src.portfolio.regime_portfolio"]):
        print("\n[FAIL] STOP: regime_portfolio fallito.")
        sys.exit(1)

    # 2i. Portafoglio QUALITY (top-5 quality dell'S&P, hold 2 mesi, idempotente)
    if not step("2i Forward test quality", [py, "-m", "src.portfolio.quality_portfolio"]):
        print("\n[FAIL] STOP: quality_portfolio fallito.")
        sys.exit(1)

    # 2j. SECTOR MOMENTUM DIP: top-3 settori per momentum 12-1 -> 3 storni quality per settore (idempotente)
    if not step("2j Forward test regime dip", [py, "-m", "src.portfolio.regime_dip_portfolio"]):
        print("\n[FAIL] STOP: regime_dip_portfolio fallito.")
        sys.exit(1)

    # 2j2. ETF MOMENTUM: top-3 ETF SPDR di settore per momentum 12-1 (idempotente). NON bloccante: nuovo (12/11)
    if not step("2j2 Forward test sector ETF", [py, "-m", "src.portfolio.sector_etf_portfolio"]):
        print("  [WARN] sector_etf_portfolio fallito: proseguo senza")

    # 2j3. ETF REBOUND: ETF di settore in ipervenduto (RSI14 < 30 o prezzo < media 20 - 2.5 dev.st.), venduti a RSI > 50
    # o dopo 21 sedute (idempotente). NON bloccante: nuovo (12/11)
    if not step("2j3 Forward test ETF rebound", [py, "-m", "src.portfolio.etf_rebound_portfolio"]):
        print("  [WARN] etf_rebound_portfolio fallito: proseguo senza")

    # 2j4. SECTOR REBOUND UPSIDE: segnale di ETF REBOUND -> i 3 titoli del settore con l'upside piu' alto (idempotente).
    # NON bloccante: nuovo (12/11)
    if not step("2j4 Forward test sector rebound stocks", [py, "-m", "src.portfolio.sector_rebound_portfolio"]):
        print("  [WARN] sector_rebound_portfolio fallito: proseguo senza")

    # 2j4e. CYBER REBOUND UPSIDE (02/01/2027, THEMATIC): titoli cyber dell'S&P sopra la media a 200, comprati quando XLK e'
    # in ipervenduto, 63 sedute (idempotente). NON bloccante
    if not step("2j4e Forward test cyber rebound", [py, "-m", "src.portfolio.cyber_rebound_portfolio"]):
        print("  [WARN] cyber_rebound_portfolio fallito: proseguo senza")

    # 2j4b. SECTOR REBOUND DEF: stesso segnale, i 3 titoli del settore col LOW-RISK piu' alto (13/11). NON bloccante
    if not step("2j4b Forward test sector rebound defensive", [py, "-m", "src.portfolio.sector_rebound_defensive_portfolio"]):
        print("  [WARN] sector_rebound_defensive_portfolio fallito: proseguo senza")

    # 2j4d. SECTOR REBOUND CLAUDE: i giri di SECTOR REBOUND UPSIDE filtrati dalle valutazioni di Claude scritte prima
    # dell'apertura (data/claude_evaluations.json, aggiornato a mano dall'utente con Claude Code). NON bloccante (24/12)
    if not step("2j4d Forward test sector rebound Claude", [py, "-m", "src.portfolio.sector_rebound_claude_portfolio"]):
        print("  [WARN] sector_rebound_claude_portfolio fallito: proseguo senza")
    # 2j4e. MOMENTUM PULLBACK CLAUDE: i ribilanci di MOMENTUM PULLBACK filtrati dalle valutazioni di Claude. NON bloccante (24/12)
    if not step("2j4e Forward test momentum pullback Claude", [py, "-m", "src.portfolio.momentum_pullback_claude_portfolio"]):
        print("  [WARN] momentum_pullback_claude_portfolio fallito: proseguo senza")
    # 2j4f-g. QUALITY CLAUDE e SMART POST EARNING CLAUDE: i giri di QUALITY e SMART POST EARNING filtrati dalle valutazioni
    # di Claude. NON bloccanti (25/12)
    if not step("2j4f Forward test quality Claude", [py, "-m", "src.portfolio.quality_claude_portfolio"]):
        print("  [WARN] quality_claude_portfolio fallito: proseguo senza")
    if not step("2j4g Forward test smart post earning Claude", [py, "-m", "src.portfolio.post_earning_claude_portfolio"]):
        print("  [WARN] post_earning_claude_portfolio fallito: proseguo senza")
    # 2j4i-k. SECTOR MOMENTUM VALUE, SECTOR MOMENTUM DIP e AI SHAREHOLDER CLAUDE: i giri dei tre motori filtrati dalle
    # valutazioni di Claude. NON bloccanti (25/12). AI SHAREHOLDER CLAUDE legge lo stato di AI SHAREHOLDER solo per i
    # candidati (evaluations.todo): il motore si ricostruisce da solo
    for sid, mod in (("2j4i", "sector_momentum_value_claude_portfolio"), ("2j4j", "sector_momentum_dip_claude_portfolio"),
                     ("2j4k", "ai_shareholder_claude_portfolio"), ("2j4l", "strong_momentum_claude_portfolio"),
                     ("2j4m", "contrarian_claude_portfolio")):
        if not step(f"{sid} Forward test {mod}", [py, "-m", f"src.portfolio.{mod}"]):
            print(f"  [WARN] {mod} fallito: proseguo senza")
    # 2j4h. CLAUDE e BEST 4 (25/12): le posizioni dei quattro CLAUDE, e dei quattro portafogli base che
    # controllano, in un conto solo ciascuno; dopo che sono stati ricostruiti
    if not step("2j4h Forward test Claude blend + rules blend", [py, "-m", "src.portfolio.claude_blend_portfolio"]):
        print("  [WARN] claude_blend_portfolio fallito: proseguo senza")
    # 2j4n. ETORO (26/12): il piano del conto eToro sopra MOMENTUM PULLBACK CLAUDE e SECTOR REBOUND CLAUDE, dopo di loro
    if not step("2j4n Forward test piano eToro", [py, "-m", "src.portfolio.etoro_plan_portfolio"]):
        print("  [WARN] etoro_plan_portfolio fallito: proseguo senza")

    # 2j4c. MOMENTUM DROP: calo forte del momentum (BIG MOVERS) + attesa dell'ipervenduto dell'ETF del settore, uscita a RSI dell'ETF > 50 o 21 sedute
    # (19/12). NON bloccante
    if not step("2j4c Forward test momentum drop", [py, "-m", "src.portfolio.momentum_drop_portfolio"]):
        print("  [WARN] momentum_drop_portfolio fallito: proseguo senza")

    # 2j5. MULTI-ASSET MOMENTUM: top 3 di 17 ETF multi-asset per 12-1, ingresso sul pullback, pesi per rischio (13/11)
    if not step("2j5 Forward test multi-asset momentum", [py, "-m", "src.portfolio.multi_asset_portfolio"]):
        print("  [WARN] multi_asset_portfolio fallito: proseguo senza")

    # 2j6. TREND FOLLOWING: trend assoluto sui 28 ETF (momentum 12-1 > 0), pesi per rischio, ribilancio mensile (13/11)
    if not step("2j6 Forward test trend following", [py, "-m", "src.portfolio.trend_following_portfolio"]):
        print("  [WARN] trend_following_portfolio fallito: proseguo senza")

    # 2l. AI NEWS e JUST REPORTED: +2 del news score LLM (sui titoli dei portafogli in utile, hold 10
    # sedute / sulle societa' che hanno appena riportato, hold 20 sedute). Usa gli score
    # dei run PRECEDENTI (quello di oggi si calcola al passo 4e e si compra all'open di domani: niente si
    # perde). NON bloccante: e' sperimentale e dipende da un LLM esterno.
    if not step("2l Forward test AI news", [py, "-m", "src.portfolio.ai_news_portfolio"]):
        print("  [WARN] ai_news_portfolio fallito: proseguo senza")

    # 2k. CONTESTO di mercato (notizie, macro FRED, geopolitica, ETF): solo raccolta, da accumulare per
    # l'allocatore LLM futuro. NON bloccante: fonti esterne gratuite possono non rispondere (429, SSL),
    # e non devono fermare ranking, portafogli e deploy.
    if not step("2k Raccolta contesto (news/macro/ETF)", [py, "-m", "src.collect.context_collector"]):
        print("  [WARN] raccolta contesto fallita: proseguo senza (i dati si recuperano al run successivo)")

    # 2m. FASE MACRO (pagina MACRO): FRED + French + Yahoo, dati mensili. NON bloccante: se una fonte non
    # risponde restano le serie gia' salvate in data/macro/ e la pagina mostra l'ultima lettura.
    if not step("2m Fase macro e scenari", [py, "-m", "src.macro.regimes"]):
        print("  [WARN] fase macro non aggiornata: la pagina MACRO resta all'ultima lettura")

    # 3. Export ranking JSON
    if not step("3/4 Export ranking.json", [py, "-m", "src.export.export_json"]):
        print("\n[FAIL] STOP: export_json fallito.")
        sys.exit(1)

    # 3a. Bilanci del codice EDGAR precedente per chi si e' riorganizzato sotto una nuova capogruppo (BLK, XOM):
    # scarica solo se compare un ticker con un codice nuovo, e unisce solo se gli utili in comune coincidono (17/12)
    if not step("3a Bilanci dei codici EDGAR precedenti", [py, "-m", "src.collect.predecessors"]):
        print("  [WARN] predecessors fallito: i criteri usano l'archivio com'e'")

    # 3b. I 10 criteri del business per la pagina titolo (dai bilanci in archivio): informativo, non blocca
    if not step("3b Criteri del business (criteria.json)", [py, "-m", "src.rank.stock_criteria"]):
        print("  [WARN] stock_criteria fallito: la pagina titolo resta coi criteri di ieri")

    # 3c. SOLID AND FAIR 10 e ALL (categoria LONG TERM): verdetto closer look dei criteri (passo 3b) [+ QUALITY >= 70], ribilancio mensile (idempotente).
    # Dopo 3b perche' legge lo storico dei verdetti. NON bloccante: nuovo (15/12)
    if not step("3c Forward test long term", [py, "-m", "src.portfolio.longterm_portfolio"]):
        print("  [WARN] longterm_portfolio fallito: proseguo senza")

    # 4. Export portfolio JSON
    if not step("4/5 Export portfolios.json", [py, "-m", "src.export.export_portfolio"]):
        print("\n[FAIL] STOP: export_portfolio fallito.")
        sys.exit(1)

    # 4b. Export recap (i 7 portafogli come meta-portfolio equipesato: KPI + correlazioni)
    if not step("4b Export recap.json", [py, "-m", "src.export.export_recap"]):
        print("\n[FAIL] STOP: export_recap fallito.")
        sys.exit(1)

    # 4c. Pagina NEWS: fotografia del contesto raccolto (macro, ETF, notizie nuove, portafogli). Dopo
    # portfolios.json (ne legge nomi e rendimenti). NON bloccante come la raccolta del contesto.
    # UNA PAGINA PER SEDUTA (25/11): export_daily fa la pagina della seduta corrente (o AGGIORNA quella gia' fatta:
    # giro di recupero) e RICOSTRUISCE quelle delle sedute saltate; scrive in data/daily_built.json le pagine fatte da
    # questo giro. GIRO DEL LUNEDI' (21/12): pagina NUOVA di oggi con la seduta del venerdi' (quella del sabato resta
    # com'e'), brief del weekend al passo 4d.
    if not step("4c Export daily/", [py, "-m", "src.export.export_daily"]):
        print("  [WARN] export daily fallito: proseguo senza")
    else:
        try:
            _built = json.load(open(os.path.join(ROOT_DIR, "data", "daily_built.json"), encoding="utf-8"))["days"]
        except Exception:
            _built = []
        # 4d. BRIEF LLM sui dati della pagina NEWS (~1-2 minuti l'uno). Uno per pagina: una pagina che ce l'ha gia'
        # (giro di recupero) non si rifa' (spesa LLM inutile). La pagina del lunedi' ha l'edizione weekend. NON
        # bloccante: senza chiave o con il fornitore giu' la pagina resta con i soli dati.
        if _built and llm.skip_here():         # 01/01/2027: il brief lo fa Claude sul PC (src.orchestrate.pc_llm)
            print(f"\n>> 4d Brief LLM {', '.join(_built)}: lo fa Claude sul PC (llm.WHERE = 'pc'), qui si salta")
            _built = []
        for _d in _built:
            if os.path.exists(os.path.join(ROOT_DIR, "data", "briefs", f"{_d}.json")):
                print(f"\n>> 4d Brief LLM {_d}: gia' fatto per la seduta {_snap_asof(_d)}, non si rifa'")
                continue
            if not step(f"4d Brief LLM {_d}", [py, "-m", "src.brief.daily_brief", "--day", _d]):
                print(f"  [WARN] brief LLM del {_d} fallito: la pagina NEWS resta senza brief")
                try:                           # il motivo lo scrive daily_brief (data/briefs/_last_error.json)
                    _be = json.load(open(os.path.join(ROOT_DIR, "data", "briefs", "_last_error.json"), encoding="utf-8")).get("error")
                except Exception:
                    _be = None
                llm_errors.append({"step": f"4d brief {_d}", "error": _be or "vedi il log dello step"})
    # 4e. ASPETTI dai COMUNICATI UFFICIALI (8-K su EDGAR) di ogni societa' con un 8-K rilevante (LLM che
    # estrae numeri e fatti, confronti nel codice). Dal 30/10 sostituisce il news score sulle notizie
    # (troppo rumore, deciso con l'utente). Storicizzato in data/release_scores.csv. NON bloccante.
    # 01/01/2027: con llm.WHERE = "pc" i voti li da' Claude sul PC (src.orchestrate.pc_llm): qui si salta tutto il 4e
    if llm.skip_here():
        print("\n>> 4e Aspetti dai comunicati 8-K (LLM): li fa Claude sul PC (llm.WHERE = 'pc'), qui si salta")
    elif os.path.exists(os.path.join(ROOT_DIR, "web", "daily", "index.json")):
        release_block(py, llm_errors)
    # 4e-bis. COMUNICATI VOTATI e NOTIZIE per la pagina del titolo (18/12): 8-K di ogni societa' coi voti
    # del passo 4e -> web/releases/<TICKER>.json, articoli dei 30 giorni -> web/tnews/. Non bloccante: la pagina mostra l'ultimo export riuscito.
    if not step("4e Export comunicati e notizie per titolo (releases/, tnews/)", [py, "-m", "src.export.export_releases"]):
        print("  [WARN] export_releases fallito: le pagine dei titoli restano con i comunicati di ieri")
    # 4g. NEXT OPEN: cosa faranno TUTTI i portafogli all'apertura della prossima seduta (motori rifatti
    # girare con una seduta finta in piu'), poi riesporto portfolios.json che lo mostra. Non bloccante.
    if step("4g Prossima apertura (ingressi/uscite)", [py, "-m", "src.portfolio.next_open"]):
        if not step("4g Export portfolios.json (next open)", [py, "-m", "src.export.export_portfolio"]):
            print("  [WARN] riesportazione portfolios.json fallita: resta quella del passo 4")
    # 4h. STATO DATI (17/11, si opera davvero): l'ultima seduta del cache e' quella attesa (calendario NYSE)?
    # Titoli detenuti / in ordine senza prezzo? -> web/data_status.json, banner sul sito. Non bloccante: un sito
    # con l'avviso e' meglio di un sito fermo a ieri senza avviso.
    if not step("4h Stato dati (sedute attese, prezzi mancanti)", [py, "-m", "src.orchestrate.data_status"]):
        print("  [WARN] stato dati non calcolato: il sito resta senza banner")
    with open(LLM_ERRORS, "w") as f:          # sempre scritto: lista vuota = nessun errore LLM
        json.dump({"run": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                   "errors": llm_errors}, f, indent=2)

    # 5. Export statistiche politici (approfondimento smart money)
    if not step("5/6 Export politicians.json", [py, "-m", "src.export.export_congress"]):
        print("\n[FAIL] STOP: export_congress fallito.")
        sys.exit(1)

    # 6. Export statistiche insider (approfondimento smart money)
    if not step("6/7 Export insider.json", [py, "-m", "src.export.export_insider"]):
        print("\n[FAIL] STOP: export_insider fallito.")
        sys.exit(1)

    # 7. Export statistiche buyback (approfondimento smart money)
    if not step("7/8 Export buyback.json", [py, "-m", "src.export.export_buyback"]):
        print("\n[FAIL] STOP: export_buyback fallito.")
        sys.exit(1)

    # 8c. Export serie prezzi (grafico nella pagina di dettaglio)
    if not step("Export prices/", [py, "-m", "src.export.export_prices"]):
        print("\n[FAIL] STOP: export_prices fallito.")
        sys.exit(1)

    # 8c2. Indicatori di performance per la pagina STOCKS (azioni + ETF, dal price cache). NON bloccante (16/12)
    if not step("Export performance.json", [py, "-m", "src.export.export_performance"]):
        print("  [WARN] export_performance fallito: la vista PERFORMANCE resta coi dati di ieri")

    # 8b. Export big movers (salti di score)
    if not step("Export movers.json", [py, "-m", "src.export.export_movers"]):
        print("\n[FAIL] STOP: export_movers fallito.")
        sys.exit(1)

    # 8. Export short warning (faccia bearish smart money)
    if not step("8/8 Export short.json", [py, "-m", "src.export.export_short"]):
        print("\n[FAIL] STOP: export_short fallito.")
        sys.exit(1)

    # UNIT TEST (gate): la LOGICA con casi al contorno (calendario di borsa, scansione degli
    # indici EDGAR) non e' validabile da assertion sui dati — un crawler bloccato produce dati
    # VECCHI, non corrotti. Girano in <1s, senza rete. Se sono rossi il resto non vale nulla.
    # NB senza -q: cosi' stampa "Ran N tests", altrimenti si vede solo [OK] e il "44 ok" dei
    # SANITY CHECK qui sotto sembra riferirsi anche a questi (sono due conteggi distinti:
    # N unit test sulla LOGICA, 44 assertion sui DATI).
    if not step("UNIT TEST (logica: calendario di borsa, scansione EDGAR)",
                [py, "-m", "unittest", "discover", "tests"]):
        print("\n[FAIL] STOP: unit test falliti -> la logica di raccolta e' rotta.")
        sys.exit(1)

    # SANITY CHECKS (gate): se ci sono FAIL i dati sono corrotti -> NON si deploya.
    print(f"\n{'='*60}\n>> SANITY CHECKS\n{'='*60}")
    from src.checks import run_checks
    rep = run_checks()
    rep.print()
    if not rep.ok():
        print("\n[FAIL] STOP: sanity check falliti -> NON deployo (dati corrotti).")
        sys.exit(1)

    # NOTIFICHE TELEGRAM (29/11): ordini della prossima apertura agli iscritti del bot @stockarena_bot, solo DOPO i
    # controlli (dati che verranno pubblicati). Solo su GitHub Actions; non bloccante.
    if not step("Notifiche Telegram", [py, "-m", "src.notify.telegram_notify"]):
        print("  [WARN] notifiche Telegram non inviate")
    # ESECUZIONE SUL CONTO DEMO eToro (29/11): CONTRARIAN, SECTOR REBOUND UPSIDE e DEF allineati al modello, solo dopo i
    # controlli e solo nei giorni di borsa (data/etoro_config.json). Non bloccante. Dal 01/12 manda ordini SOLO a mercato
    # aperto (apertura +10 minuti, chiusura -15): il giro notturno li salta e li manda il giro "solo eToro" avviato da
    # Netlify dopo l'apertura; un giro notturno arrivato in ritardo a mercato aperto li manda lui.
    if not step("eToro demo (allineamento ai portafogli)", [py, "-m", "src.execute.etoro_demo"]):
        print("  [WARN] allineamento del conto demo eToro non riuscito")

    # Sync memoria nel progetto (versionata col deploy)
    sync_memory()

    # Deploy (opzionale)
    if args.push:
        if git_deploy():
            print("\n[OK] Push completato — Netlify sta deployando.")
        else:
            print("\n[FAIL] Push fallito (verifica git remote / credenziali).")
            sys.exit(1)

    print(f"\n===  FATTO in {time.time()-t_start:.0f}s  ===")
    if llm_errors:
        print(f"\n[FAIL LLM] {len(llm_errors)} errori LLM (dati gia' pubblicati): {llm_errors}")
        if args.push:                        # in locale con --push: deploy fatto, ora segnalo il fallimento
            sys.exit(1)


if __name__ == "__main__":
    main()
