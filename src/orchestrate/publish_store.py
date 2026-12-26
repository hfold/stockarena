"""
publish_store.py — Salva i dati nel repo PRIVATO (store/) e ne fa il push (26/12/2026).

Il codice sta nel repo pubblico; i dati (data/, memory/, i JSON del sito) nel repo privato, scaricato in store/.
In locale data/ e memory/ sono collegamenti a store/data e store/memory (scripts/setup_store.ps1), sul giro di
GitHub collegamenti simbolici: il codice scrive li' senza saperlo. Il sito invece e' uno: web/ (pagine nel repo
pubblico, JSON generati ignorati) si copia in store/web, insieme alla configurazione di Netlify, che pubblica il
sito dal repo privato.

Uso:  python -m src.orchestrate.publish_store                 # giro completo: web/ + data/ + memory/
      python -m src.orchestrate.publish_store --etoro         # solo il registro degli ordini eToro
      python -m src.orchestrate.publish_store --only data/claude_evaluations.json -m "data: valutazioni"
      python -m src.orchestrate.publish_store --no-push       # copia e commit, niente push
"""
import argparse
import datetime
import os
import shutil
import subprocess
import sys
import time

from src.paths import ROOT_DIR, WEB_DIR

STORE = os.path.join(ROOT_DIR, "store")
SITE_FILES = ["netlify", "netlify.toml", "package.json"]   # configurazione di Netlify, viaggia col sito
ETORO_FILES = ["data/etoro_ledger.json", "data/etoro_instruments.json", "data/etoro_status.json"]


def _git(*args, check=True) -> subprocess.CompletedProcess:
    r = subprocess.run(["git", "-C", STORE, *args], capture_output=True, text=True, encoding="utf-8", errors="replace")
    if check and r.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)}: {r.stderr.strip()[:500]}")
    return r


def copy_site() -> int:
    """web/ -> store/web (pagine e JSON) e la configurazione di Netlify. Copia solo i file cambiati."""
    n = 0
    for root, _, files in os.walk(WEB_DIR):
        rel = os.path.relpath(root, WEB_DIR)
        dst_dir = os.path.join(STORE, "web", rel) if rel != "." else os.path.join(STORE, "web")
        os.makedirs(dst_dir, exist_ok=True)
        for f in files:
            s, d = os.path.join(root, f), os.path.join(dst_dir, f)
            if not os.path.exists(d) or os.path.getsize(d) != os.path.getsize(s) or open(s, "rb").read() != open(d, "rb").read():
                shutil.copy2(s, d)
                n += 1
    for name in SITE_FILES:
        s, d = os.path.join(ROOT_DIR, name), os.path.join(STORE, name)
        if os.path.isdir(s):
            shutil.copytree(s, d, dirs_exist_ok=True)
        elif os.path.exists(s):
            shutil.copy2(s, d)
    return n


def publish(paths: list, message: str, push: bool = True) -> bool:
    """git add di `paths` in store/, commit se cambia qualcosa, push (con pull --rebase e 3 tentativi)."""
    _git("add", "--", *paths)
    if _git("diff", "--cached", "--quiet", check=False).returncode == 0:
        print("Nessuna modifica da salvare nel repo dei dati.")
        return False
    _git("commit", "-m", message)
    print(f"[OK] commit nel repo dei dati: {message}")
    if not push:
        return True
    for i in range(3):
        if _git("push", check=False).returncode == 0:
            print("[OK] push del repo dei dati")
            return True
        _git("pull", "--rebase", "--autostash", check=False)
        time.sleep(10)
    raise RuntimeError("push del repo dei dati non riuscito dopo 3 tentativi")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--etoro", action="store_true", help="solo il registro degli ordini eToro")
    ap.add_argument("--only", nargs="*", help="solo questi file (percorsi relativi a store/)")
    ap.add_argument("-m", "--message")
    ap.add_argument("--no-push", action="store_true")
    a = ap.parse_args()
    if not os.path.isdir(os.path.join(STORE, ".git")):
        sys.exit(f"store/ non e' il repo dei dati ({STORE}): vedi scripts/setup_store.ps1")
    day = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d")
    if a.etoro:
        paths, msg = ETORO_FILES, a.message or f"data: eToro demo {day}"
    elif a.only:
        paths, msg = a.only, a.message or f"data: {day}"
    else:
        print(f"sito: {copy_site()} file copiati in store/web")
        paths, msg = ["data", "web", "memory", *SITE_FILES], a.message or f"data: daily refresh {day}"
    publish(paths, msg, push=not a.no_push)


if __name__ == "__main__":
    main()
