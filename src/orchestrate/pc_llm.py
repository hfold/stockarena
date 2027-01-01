"""
pc_llm.py — Brief, voti degli 8-K e verifica dei buyback fatti da CLAUDE SUL PC (01/01/2027, deciso con l'utente).

Con llm.WHERE = "pc" il giro di GitHub salta questi passi (llm.skip_here()); li fa questo modulo, lanciato
dall'attivita' pianificata delle valutazioni (scripts/claude_eval/run_eval.ps1, lun-sab alle 7:00) nella
copia stock_arena_eval, con LLM_PROVIDER=claude: ogni chiamata di src.llm va a `claude -p` con l'abbonamento,
niente chiave API. Il codice dei passi e' lo stesso del giro di GitHub (daily_brief, release_score, verifica buyback).

  0. aspetta (fino alle 9) che il giro principale di oggi su GitHub abbia pubblicato (di solito e' gia' finito alle 7)
  1. JSON del sito da store/web a web/ (le pagine NEWS delle sedute, portfolios.json ... che i prompt leggono)
  2. brief delle pagine NEWS recenti che non ce l'hanno (in ordine: il lunedi' prima il sabato, poi il weekend)
  3. voti degli 8-K (run_daily.release_block: giorni incompleti, giorno prima, buchi, ultimo giorno)
  4. verifica dei candidati buyback in attesa (refresh_orchestrator.verify_pending)
  5. pubblica SOLO i file di dati toccati (data/briefs, release_*, buyback_*) nel repo privato; poi avvia su GitHub
     il giro "export" (run_daily --skip-refresh) che rifa' pagine, portafogli AI e prossima apertura con questi dati.
     Prima di pubblicare aspetta che su GitHub non ci sia un giro in corso (stessi file: il push dell'altro fallirebbe).

TRACCIA (01/01/2027, chiesto dall'utente: sul PC non c'e' il log di GitHub Actions). Ogni chiamata a Claude finisce in
un registro (llm.LLM_USAGE_LOG: passo, modello, secondi, token, errore intero); il riepilogo del giro va in
data/pc_llm_status.json (passi fatti, errori, chiamate e token per passo, chiamate fallite col motivo), pubblicato
con i dati quando c'e' qualcosa di nuovo o un errore: lo storico del repo dei dati fa da registro, leggibile da
ovunque. L'output completo resta nel log del task (stock_arena_eval_logs\<data_ora>.log).

Uso:  python -m src.orchestrate.pc_llm [--summary file.json] [--no-publish]
"""
import argparse
import datetime as dt
import glob
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request

from src import llm
from src.paths import ROOT_DIR

STORE = os.path.join(ROOT_DIR, "store")
CODE_REPO = os.environ.get("CODE_REPO", "hfold/stockarena")    # repo pubblico del codice, dove gira daily.yml
BRIEF_DAYS = 5                 # pagine NEWS degli ultimi giorni ancora senza brief: piu' vecchie non servono piu'
DATA_FILES = ["data/briefs", "data/release_scores.csv", "data/release_numbers.json", "data/release_raw.json",
              "data/release_pending.json", "data/release_staging.json", "data/buyback_edgar.csv",
              "data/buyback_pending.csv", "data/buyback_history.csv", "data/buyback_verify_status.json"]
STATUS_FILE = "data/pc_llm_status.json"      # riepilogo dell'ultimo giro (vedi TRACCIA sopra)


def _run(name: str, args: list) -> bool:
    os.environ["LLM_STEP"] = name                    # per il registro delle chiamate (passa ai sotto-processi)
    print(f"\n>> {name}", flush=True)
    t0 = time.time()
    rc = subprocess.run([sys.executable, *args], cwd=ROOT_DIR).returncode
    print(f"[{'OK' if rc == 0 else 'FAIL'}] {name} -- {time.time() - t0:.0f}s", flush=True)
    return rc == 0


def sync_web() -> int:
    """store/web -> web/: solo i JSON (le pagine del sito stanno nel repo del codice), solo quelli cambiati."""
    n, src_root = 0, os.path.join(STORE, "web")
    for root, _, files in os.walk(src_root):
        dst = os.path.join(ROOT_DIR, "web", os.path.relpath(root, src_root))
        for f in files:
            if not f.endswith(".json"):
                continue
            s, d = os.path.join(root, f), os.path.join(dst, f)
            if not os.path.exists(d) or os.path.getsize(d) != os.path.getsize(s) or open(s, "rb").read() != open(d, "rb").read():
                os.makedirs(dst, exist_ok=True)
                shutil.copy2(s, d)
                n += 1
    return n


def days_without_brief(today: dt.date = None) -> list:
    """Pagine NEWS degli ultimi BRIEF_DAYS giorni senza data/briefs/<giorno>.json, dalla piu' vecchia."""
    today = today or dt.date.today()
    first = (today - dt.timedelta(days=BRIEF_DAYS)).isoformat()
    days = sorted(os.path.basename(p)[:10] for p in glob.glob(os.path.join(ROOT_DIR, "web", "daily", "2*.json")))
    return [d for d in days if d >= first and not os.path.exists(os.path.join(ROOT_DIR, "data", "briefs", f"{d}.json"))]


def main_run_done() -> bool:
    """Il giro principale di oggi (UTC) su GitHub c'e' stato? data_status.json lo scrive ogni giro completo."""
    try:
        gen = json.load(open(os.path.join(STORE, "web", "data_status.json"), encoding="utf-8")).get("generated", "")
    except Exception:
        return False
    return gen[:10] == dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")


def wait_main_run(max_min: int = 60) -> bool:
    """Giro delle 7:00 (01/01/2027): il principale parte alle 04:00 UTC, cioe' alle 5 d'inverno e alle 6 d'estate, e dura
    ~20 minuti; se e' in ritardo (Netlify, coda di GitHub) si aspetta. Prima delle 9 (ora del PC) si aspetta che abbia pubblicato, riscaricando i dati ogni 2 minuti; dopo, o
    passata un'ora, si va avanti con i dati che ci sono (le valutazioni non devono saltare per questo)."""
    t0 = time.time()
    while not main_run_done():
        if dt.datetime.now().hour >= 9 or time.time() - t0 > max_min * 60:
            print("  giro principale di oggi non trovato: vado avanti coi dati che ci sono")
            return False
        print("  aspetto il giro principale su GitHub (data_status.json di oggi non c'e' ancora)", flush=True)
        time.sleep(120)
        subprocess.run(["git", "-C", STORE, "pull", "-q", "--rebase", "--autostash"], cwd=ROOT_DIR)
    return True


def _github(path: str, body: dict = None) -> dict:
    tok = llm._key("GITHUB_KEY")
    if not tok:
        raise RuntimeError("GITHUB_KEY mancante (key.env)")
    req = urllib.request.Request(f"https://api.github.com/repos/{CODE_REPO}/{path}",
                                 data=None if body is None else json.dumps(body).encode(),
                                 headers={"Authorization": f"Bearer {tok}", "Accept": "application/vnd.github+json",
                                          "User-Agent": "stock-arena-bot"})
    with urllib.request.urlopen(req, timeout=30) as r:
        raw = r.read()
    return json.loads(raw) if raw else {}


def github_busy() -> bool:
    """C'e' un giro di daily.yml in corso o in coda su GitHub?"""
    for st in ("in_progress", "queued"):
        if _github(f"actions/workflows/daily.yml/runs?status={st}&per_page=5").get("total_count"):
            return True
    return False


def wait_github(max_min: int = 40) -> bool:
    t0 = time.time()
    while time.time() - t0 < max_min * 60:
        try:
            if not github_busy():
                return True
        except Exception as e:
            print(f"  GitHub non interrogabile ({e}): pubblico lo stesso")
            return True
        print("  giro in corso su GitHub: aspetto 2 minuti prima di pubblicare", flush=True)
        time.sleep(120)
    return False


def _data_paths() -> list:
    """I DATA_FILES che esistono o che git conosce (una cancellazione va pubblicata anche lei)."""
    from src.orchestrate import publish_store as ps
    tracked = set(ps._git("ls-files", "--", *DATA_FILES).stdout.split())
    return [p for p in DATA_FILES if os.path.exists(os.path.join(STORE, p)) or any(t.startswith(p) for t in tracked)]


def data_changed() -> bool:
    """Brief, voti o buyback nuovi da pubblicare? (il file di stato da solo non conta)"""
    from src.orchestrate import publish_store as ps
    paths = _data_paths()
    return bool(paths and ps._git("status", "--porcelain", "--", *paths).stdout.strip())


def publish(msg: str) -> bool:
    """Commit e push dei DATA_FILES cambiati (cancellazioni comprese) e del file di stato. True se c'era qualcosa."""
    from src.orchestrate import publish_store as ps
    return ps.publish(_data_paths() + [STATUS_FILE], msg)


def usage_summary(path: str) -> dict:
    """Il registro delle chiamate (una riga JSON a tentativo) riassunto per passo, con le chiamate fallite."""
    rows = []
    try:
        with open(path, encoding="utf-8") as f:
            rows = [json.loads(x) for x in f if x.strip()]
    except FileNotFoundError:
        pass
    steps = {}
    for r in rows:
        s = steps.setdefault(r.get("step") or "?", {"calls": 0, "failed": 0, "tokens_in": 0, "tokens_out": 0, "seconds": 0})
        s["calls"] += 1
        s["failed"] += bool(r.get("error"))
        s["tokens_in"] += r.get("in") or 0
        s["tokens_out"] += r.get("out") or 0
        s["seconds"] = round(s["seconds"] + (r.get("seconds") or 0))
    return {"calls": len(rows), "failed": sum(1 for r in rows if r.get("error")),
            "tokens_in": sum(r.get("in") or 0 for r in rows), "tokens_out": sum(r.get("out") or 0 for r in rows),
            "steps": steps,
            "failures": [{k: r.get(k) for k in ("at", "step", "model", "seconds", "error")} for r in rows if r.get("error")][-20:]}


def write_status(summary: dict, usage: dict):
    status = {"run_at": dt.datetime.now().strftime("%Y-%m-%dT%H:%M:%S"), **summary, "claude": usage,
              "log": "stock_arena_eval_logs\\<data_ora>.log sul PC"}
    with open(os.path.join(STORE, STATUS_FILE), "w", encoding="utf-8") as f:
        json.dump(status, f, ensure_ascii=False, indent=1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--summary", help="file JSON col riepilogo (per il messaggio del giro)")
    ap.add_argument("--no-publish", action="store_true", help="niente commit, push e giro export su GitHub")
    a = ap.parse_args()
    os.environ["LLM_PROVIDER"] = "claude"             # anche per i sotto-processi
    usage_log = os.path.join(tempfile.gettempdir(), f"pc_llm_usage_{os.getpid()}.jsonl")
    os.environ["LLM_USAGE_LOG"] = usage_log
    t0, errors, done = time.time(), [], []
    print(f"=== Claude sul PC: brief, 8-K, buyback ({dt.datetime.now():%Y-%m-%d %H:%M}) ===")
    if not llm._claude_exe():
        errors.append("claude.exe not found")
    else:
        if not wait_main_run() and dt.date.today().weekday() < 6:     # la domenica il giro principale non c'e'
            errors.append("today's main run on GitHub not found: news done on the data available")
        print(f"web: {sync_web()} JSON aggiornati da store/web")
        for d in days_without_brief():
            if _run(f"Brief {d}", ["-m", "src.brief.daily_brief", "--day", d]):
                done.append(f"brief {d}")
            else:
                try:
                    why = json.load(open(os.path.join(ROOT_DIR, "data", "briefs", "_last_error.json"), encoding="utf-8")).get("error")
                except Exception:
                    why = None
                errors.append(f"brief {d}: {why or 'see the log'}")
        before = _votes()
        from src.orchestrate.run_daily import release_block
        rel_err = []
        os.environ["LLM_STEP"] = "8-K"
        release_block(sys.executable, rel_err, rebuild=False)
        errors += [f"{e['step']}: {e['error']}" for e in rel_err]
        n_votes = _votes() - before
        if n_votes:
            done.append(f"{n_votes} 8-K rated")
        # verify_pending: None = nessun candidato, 0 = verifica fallita (restano in attesa), n = giudicati
        if not _run("Verifica buyback in attesa", ["-c", "from src.orchestrate.refresh_orchestrator import verify_pending as v; "
                                                   "import sys; n = v(); print('BUYBACK', n); sys.exit(1 if n == 0 else 0)"]):
            errors.append("buyback check failed (candidates stay pending)")
    usage = usage_summary(usage_log)
    try:
        os.remove(usage_log)
    except OSError:
        pass
    if os.path.isdir(os.path.join(STORE, "data")):
        write_status({"seconds": round(time.time() - t0), "done": done, "errors": errors}, usage)
        # si pubblica se c'e' qualcosa di nuovo (e allora parte il giro export) o un errore da lasciare nel registro;
        # un giro a vuoto lascia il file di stato solo sul PC (lo porta il prossimo commit)
        if not a.no_publish and (data_changed() or errors):
            try:
                fresh = data_changed()
                wait_github()
                if publish(f"data: brief, 8-K e buyback di Claude sul PC {dt.date.today().isoformat()}") and fresh:
                    _github("actions/workflows/daily.yml/dispatches", {"ref": "main", "inputs": {"mode": "export"}})
                    done.append("published, export run started on GitHub")
            except Exception as e:
                errors.append(f"publish/export: {str(e)[:200]}")
    summary = {"seconds": round(time.time() - t0), "done": done, "errors": errors,
               "claude": {k: usage[k] for k in ("calls", "failed", "tokens_in", "tokens_out")}}
    print(f"\nRIEPILOGO {json.dumps(summary, ensure_ascii=False)}")
    if a.summary:
        json.dump(summary, open(a.summary, "w", encoding="utf-8"), ensure_ascii=False)
    if errors:
        try:
            from src.notify.telegram_notify import alert_admins
            alert_admins("Claude news/reports on the PC: " + "; ".join(errors)[:900])
        except Exception as e:
            print(f"  avviso Telegram non mandato: {e}")


def _votes() -> int:
    """Righe nello storico dei voti 8-K (per contare quelle nuove del giro)."""
    try:
        with open(os.path.join(ROOT_DIR, "data", "release_scores.csv"), encoding="utf-8") as f:
            return sum(1 for _ in f)
    except Exception:
        return 0


if __name__ == "__main__":
    main()
