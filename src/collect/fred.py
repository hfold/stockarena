"""Serie FRED (Fed di St. Louis) per la raccolta del contesto e le fasi macro.

Con FRED_API_KEY (gratuita, fredaccount.stlouisfed.org) si usa l'API api.stlouisfed.org; senza, il CSV pubblico
fred.stlouisfed.org/graph/fredgraph.csv, che dal 10/12/2026 non risponde piu' (ogni serie aspettava il tempo
massimo: ~1 ora persa a giro).

Se il server non risponde (errore di rete, non un 4xx su una serie) le chiamate successive dello stesso giro
falliscono subito: chi chiama tiene i dati gia' salvati invece di aspettare serie per serie.
"""
import datetime as dt
import json
import time
import urllib.error
import urllib.parse
import urllib.request

import pandas as pd

from src.paths import secret

API = "https://api.stlouisfed.org/fred/series/observations"
CSV = "https://fred.stlouisfed.org/graph/fredgraph.csv"
UA = {"User-Agent": "stock-research"}
TIMEOUT = 30
_down = None            # motivo per cui il server non risponde in questo giro (None = finora ok)


class FredDown(RuntimeError):
    pass


def _key() -> str | None:
    return secret("FRED_API_KEY") or None


def _open(url: str) -> bytes:
    global _down
    if _down:
        raise FredDown(f"FRED non risponde ({_down}): serie saltata")
    for k in range(2):
        try:
            return urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=TIMEOUT).read()
        except urllib.error.HTTPError as e:
            if e.code == 429 and k == 0:          # limite 120 richieste/minuto: una pausa e si riprova
                time.sleep(20)
                continue
            if e.code < 500:
                raise                              # serie sbagliata o chiave rifiutata: non e' il server giu'
            _down = f"HTTP {e.code}"
        except Exception as e:                     # timeout, connessione rifiutata, DNS
            _down = type(e).__name__
        break
    raise FredDown(f"FRED non risponde ({_down})")


def series(sid: str, start: str | None = None) -> pd.Series:
    """Serie FRED come Series float indicizzata per data (valori mancanti '.' tolti)."""
    key = _key()
    if key:
        q = {"series_id": sid, "api_key": key, "file_type": "json"}
        if start:
            q["observation_start"] = start
        obs = json.loads(_open(API + "?" + urllib.parse.urlencode(q)))["observations"]
        d = pd.DataFrame(obs, columns=["date", "value"])
    else:
        url = f"{CSV}?id={sid}" + (f"&cosd={start}" if start else "")
        d = pd.read_csv(__import__("io").BytesIO(_open(url)))
        d.columns = ["date", "value"]
    s = pd.to_numeric(d["value"], errors="coerce")
    s.index = pd.to_datetime(d["date"])
    s.name = sid
    return s.dropna()


def is_down() -> str | None:
    return _down


if __name__ == "__main__":
    t = time.time()
    s = series("DFF", (dt.date.today() - dt.timedelta(days=30)).isoformat())
    print(f"DFF: {len(s)} valori, ultimo {s.index.max().date()} = {s.iloc[-1]} "
          f"({'API' if _key() else 'CSV'}, {time.time() - t:.1f}s)")
