"""Indice EDGAR di un giorno, con RISERVA sull'indice trimestrale (10/12/2026).

Dal 7/12/2026 la SEC non ha piu' generato gli indici giornalieri (daily-index/form.YYYYMMDD.idx: 403), mentre
l'indice trimestrale full-index/QTR?/form.idx continuava ad aggiornarsi ogni sera con le stesse righe (stessi
conteggi del giornaliero sul 4/12: 1085 Form 4). Senza riserva il crawler si fermava, il checkpoint restava al
6/12 e il controllo finale bloccava l'intero giro (prezzi e portafogli compresi).

day_index(day, get) restituisce il testo dell'indice del giorno nel formato del giornaliero (data YYYYMMDD), cosi'
i chiamanti non cambiano il parsing:
  - dal giornaliero se c'e';
  - altrimenti dalle righe del trimestrale con quella data, se il trimestrale copre gia' il giorno
    ("Last Data Received" >= giorno): un giorno coperto ma senza righe e' un festivo -> testo vuoto;
  - None se nessuno dei due copre il giorno (davvero non ancora pubblicato).
`get(url) -> bytes` e' la funzione HTTP del chiamante (ognuno ha il suo User-Agent EDGAR)."""
import datetime
import re

_DAILY = "https://www.sec.gov/Archives/edgar/daily-index/{y}/QTR{q}/form.{d:%Y%m%d}.idx"
_FULL = "https://www.sec.gov/Archives/edgar/full-index/{y}/QTR{q}/form.idx"
_ROW = re.compile(r"^(\S+\s+.+?\s+\d+\s+)(\d{4})-(\d{2})-(\d{2})(\s+\S+.*)$")
_cache: dict = {}      # (anno, trimestre) -> (ultimo giorno coperto, {giorno: [righe]}) ; None se non scaricabile


def _quarter(day: datetime.date) -> int:
    return (day.month - 1) // 3 + 1


def parse_full(txt: str) -> tuple:
    """(ultimo giorno coperto, {giorno: [righe in formato giornaliero]}) dal testo di full-index/form.idx."""
    m = re.search(r"Last Data Received:\s*([A-Za-z]+ \d{1,2}, \d{4})", txt)
    last = datetime.datetime.strptime(m.group(1), "%B %d, %Y").date() if m else None
    days: dict = {}
    for line in txt.splitlines():
        r = _ROW.match(line)
        if r:
            d = datetime.date(int(r.group(2)), int(r.group(3)), int(r.group(4)))
            days.setdefault(d, []).append(f"{r.group(1)}{r.group(2)}{r.group(3)}{r.group(4)}{r.group(5)}")
    return last, days


def _full(day: datetime.date, get):
    k = (day.year, _quarter(day))
    if k not in _cache:
        try:
            _cache[k] = parse_full(get(_FULL.format(y=day.year, q=k[1])).decode("latin1"))
        except Exception as e:
            print(f"  EDGAR: indice trimestrale {k[0]} QTR{k[1]} non disponibile ({e})")
            _cache[k] = None
    return _cache[k]


def day_index(day: datetime.date, get) -> str | None:
    day = day.date() if hasattr(day, "date") and callable(day.date) else day
    try:
        return get(_DAILY.format(y=day.year, q=_quarter(day), d=day)).decode("latin1")
    except Exception:
        pass
    full = _full(day, get)
    if not full or not full[0] or full[0] < day:
        return None
    rows = full[1].get(day, [])
    print(f"  EDGAR {day}: indice giornaliero assente, uso il trimestrale ({len(rows)} depositi)")
    return "\n".join(rows)
