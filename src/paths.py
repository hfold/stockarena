"""
paths.py — Path canonici del progetto, calcolati dalla posizione di questo file.

Tutti i moduli importano da qui invece di ricalcolare os.path.dirname(__file__):
un solo posto sa dov'e' la root, data/ e web/. Robusto a dove sta il modulo
(src/collect/, src/rank/, ...) e alla working directory da cui lo lanci.
"""
import os

# questo file e' in <root>/src/paths.py -> la root e' due livelli sopra
ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(ROOT_DIR, "data")   # dati/output generati
WEB_DIR = os.path.join(ROOT_DIR, "web")     # frontend + json
KEY_FILE = os.path.join(ROOT_DIR, "key.env")  # segreto (fuori da data/, per .gitignore)


def secret(name: str) -> str | None:
    """Valore di una chiave: prima l'ambiente (secret su GitHub), poi key.env in locale (righe NOME = 'valore')."""
    v = os.environ.get(name)
    if v:
        return v.strip()
    try:
        with open(KEY_FILE, encoding="utf-8") as f:
            for line in f:
                k, sep, val = line.partition("=")
                if sep and k.strip() == name:
                    val = val.split("#")[0].strip().strip("'\"")
                    return val or None
    except OSError:
        pass
    return None


def edgar_ua() -> str:
    """User-Agent per EDGAR/FINRA: la SEC chiede un contatto ("email nome-progetto"). Da EDGAR_UA (secret su GitHub,
    key.env in locale), mai scritto nel codice (26/12, repo pubblico). Senza, un UA generico: EDGAR puo' rifiutarlo."""
    ua = secret("EDGAR_UA")
    if not ua:
        print("[WARN] EDGAR_UA mancante (es. EDGAR_UA = 'tuo@email stock-research' in key.env): EDGAR puo' rispondere 403")
        return "stock-research"
    return ua


def data(name: str) -> str:
    """Path di un file dentro data/."""
    return os.path.join(DATA_DIR, name)


def web(name: str) -> str:
    """Path di un file dentro web/."""
    return os.path.join(WEB_DIR, name)
