"""
nyse_calendar.py — Sedute di borsa NYSE ATTESE, per accorgersi quando ne MANCA una (17/11/2026).

Serve SOLO a dire "l'ultima seduta che doveva esserci e' X": se il price cache non ce l'ha, i segnali per
l'apertura sono calcolati su prezzi vecchi e il sito lo deve dire (web/data_status.json). Non decide cosa
scaricare: price_cache ed EDGAR continuano a ragionare solo sui weekend.

Calendario dalla libreria exchange_calendars (XNYS): festivi, chiusure straordinarie e chiusure anticipate
calcolati dalle regole ufficiali, sempre un anno avanti senza toccare nulla (deciso con l'utente il 17/11:
niente liste scritte a mano). Verificato: coincide con le sedute del price cache 2025-2026.
"""
import functools

import pandas as pd

CLOSE_MARGIN = pd.Timedelta(minutes=30)     # come price_cache._last_close: margine per il consolidamento di Yahoo


@functools.lru_cache(maxsize=1)
def _cal():
    import exchange_calendars as xc
    return xc.get_calendar("XNYS")


def _day(d) -> pd.Timestamp:
    d = pd.Timestamp(d)
    return (d.tz_convert(None) if d.tzinfo else d).normalize()


def is_session(day) -> bool:
    return bool(_cal().is_session(_day(day)))


def prev_session(day) -> pd.Timestamp:
    """Ultima seduta STRETTAMENTE prima di `day`."""
    d = _day(day)
    return _cal().previous_session(d) if _cal().is_session(d) else _cal().date_to_session(d, direction="previous")


def next_session(day) -> pd.Timestamp:
    """Prima seduta STRETTAMENTE dopo `day`."""
    d = _day(day)
    return _cal().next_session(d) if _cal().is_session(d) else _cal().date_to_session(d, direction="next")


def expected_session(now=None) -> pd.Timestamp:
    """Ultima seduta gia' CHIUSA (+30 minuti) a `now` (default: adesso; naive = UTC). Tiene conto delle chiusure
    anticipate (13:00 ET il venerdi' dopo Thanksgiving e la vigilia di Natale)."""
    now = pd.Timestamp.now(tz="UTC") if now is None else pd.Timestamp(now)
    if now.tzinfo is None:
        now = now.tz_localize("UTC")
    today = now.tz_convert("America/New_York").normalize().tz_localize(None)
    s = today if is_session(today) else prev_session(today)
    while _cal().session_close(s) + CLOSE_MARGIN > now:
        s = prev_session(s)
    return s


def sessions_between(after, upto) -> list:
    """Sedute in (after, upto]: quelle che mancano a un cache fermo ad `after`."""
    a, u = _day(after), _day(upto)
    if u <= a:
        return []
    return [s for s in _cal().sessions_in_range(a, u) if s > a]


def session_hours(day):
    """(apertura, chiusura) in UTC della seduta `day`, None se non e' seduta. Ora legale e chiusure anticipate incluse."""
    d = _day(day)
    if not _cal().is_session(d):
        return None
    return _cal().session_open(d), _cal().session_close(d)


def upcoming(day, n: int = 15) -> list:
    """Le sedute da `day` (compresa, se e' seduta) in avanti, in UTC: apertura e 'ready' (chiusura + 30 minuti): le scrive
    data_status.json, cosi' il SITO sa da solo quale seduta doveva gia' esserci anche se i giri smettono di
    aggiornarlo (24/11: un giro bloccato per giorni lasciava il banner a 'ok' sulla seduta vecchia)."""
    s = _day(day) if is_session(day) else next_session(day)
    out = []
    for _ in range(n):
        out.append({"s": s.strftime("%Y-%m-%d"),
                    "open": _cal().session_open(s).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "ready": (_cal().session_close(s) + CLOSE_MARGIN).strftime("%Y-%m-%dT%H:%M:%SZ")})
        s = next_session(s)
    return out
