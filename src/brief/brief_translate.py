"""
brief_translate.py — Sintesi del giorno (pagina NEWS, "Il punto sul mercato") anche in ITALIANO (18/12/2026, chiesto
dall'utente: il sito e' bilingue, la sintesi era solo in inglese).

Una chiamata in piu' DOPO la verifica (si traduce il testo gia' controllato) con lo stesso modello (gpt-oss-120b):
~1-2k token in entrata e in uscita, circa $0.001 al giorno. Si traducono i testi scritti dal modello (titolo, cosa ha
mosso il mercato, macro, rischi, opportunita', portafogli) e quelli scritti dal codice (fase di mercato, settori,
rispetto al passato, nomi del quadro dei rischi e dei casi simili).

CONTROLLO: ogni testo tradotto deve avere ESATTAMENTE gli stessi numeri dell'originale (la prova del 18/12 li teneva
tutti, ma un numero sbagliato in una pagina di mercato e' peggio di una frase in inglese): se cambiano, quella voce
resta in inglese. Risultato in out["it"] = {percorso: testo} ("moved.0.text", "phase.lines.2"): la pagina in italiano
li sovrappone all'originale, quella in inglese non cambia.
"""
import json
import re

from src import llm

LISTS = ("moved", "macro", "risks", "opportunities", "portfolios", "since", "week", "day", "themes", "watch")

PROMPT = """Translate each value of this JSON from English to Italian, for the daily market recap of an Italian \
investing website. Return a JSON object with the SAME keys and the Italian text as values.
Rules:
- Keep EXACTLY every number, sign, percent, date and decimal POINT as written (8.3% stays 8.3%, never 8,3%).
- Keep tickers (SPY, XLK, SMH...), portfolio names in capitals (e.g. SMART DIP, SECTOR REBOUND UPSIDE) and \
"pt" unchanged.
- Glossary: ECB -> BCE, Fed -> Fed, Bank of England -> Banca d'Inghilterra, BOJ/BoJ -> Banca del Giappone, \
Treasury yields -> rendimenti dei Treasury, high-yield spread -> spread high yield, 200-day average -> media a \
200 giorni, 12M high -> massimo a 12 mesi, mega-caps -> mega-cap, rally -> rally, sell-off -> vendite, crude/WTI crude -> petrolio WTI, equal-weight -> a pesi uguali, sleeves -> portafogli, moderation/moderating (of inflation, prices, growth) -> \
rallentamento/rallenta, preferred inflation gauge -> indice d'inflazione di riferimento.
- Natural Italian financial-news style, correct gender and agreement; do not add or remove facts.

"""


def collect(brief: dict) -> dict:
    """{percorso: testo inglese} dei testi da tradurre."""
    out = {}

    def put(path, v):
        if isinstance(v, str) and v.strip() and re.search(r"[A-Za-z]{3}", v):
            out[path] = v

    put("headline", brief.get("headline"))
    for k in LISTS:
        for i, x in enumerate(brief.get(k) or []):
            if isinstance(x, str):
                put(f"{k}.{i}", x)
            elif isinstance(x, dict):
                for f in ("lead", "text", "theme"):
                    put(f"{k}.{i}.{f}", x.get(f))
    ph = brief.get("phase") or {}
    put("phase.label", ph.get("label"))
    for i, x in enumerate(ph.get("lines") or []):
        put(f"phase.lines.{i}", x)
    for i, x in enumerate((brief.get("sectors") or {}).get("lines") or []):
        put(f"sectors.lines.{i}", x)
    h = brief.get("history") or {}
    put("history.summary", h.get("summary"))
    put("history.note", h.get("note"))
    for i, x in enumerate(h.get("rare") or []):
        put(f"history.rare.{i}", x)
    for i, x in enumerate(brief.get("analogs") or []):
        if isinstance(x, dict):
            put(f"analogs.{i}.what", x.get("what"))
    for i, x in enumerate(brief.get("risk_rows") or []):
        if isinstance(x, dict):
            put(f"risk_rows.{i}.name", x.get("name"))
    return out


def _numbers(s: str) -> list:
    s = str(s).replace("‑", "-").replace("−", "-")
    return sorted(re.findall(r"\d+(?:\.\d+)?", s))


def check(src: dict, tr: dict) -> tuple:
    """(traduzioni tenute, percorsi scartati): si tiene una voce solo se ha gli stessi numeri dell'originale."""
    keep, bad = {}, []
    for k, en in src.items():
        it = tr.get(k) if isinstance(tr, dict) else None
        if isinstance(it, str) and it.strip() and _numbers(it) != _numbers(en):
            # decimali con la VIRGOLA all'italiana (1,6% invece di 1.6%) malgrado il prompt: il 19/12 cosi' erano
            # rimasti in inglese tutti e soli i 16 testi con decimali. Si riportano al punto come nel resto del sito,
            # solo se cosi' i numeri tornano (una virgola delle migliaia, "1,000", resta com'e').
            fix = re.sub(r"(?<=\d),(?=\d)", ".", it)
            if _numbers(fix) == _numbers(en):
                it = fix
        if isinstance(it, str) and it.strip() and _numbers(it) == _numbers(en):
            keep[k] = it.strip()
        else:
            bad.append(k)
    return keep, bad


def translate(brief: dict) -> dict:
    """{percorso: testo italiano}; {} se il modello non risponde. Non solleva."""
    try:
        src = collect(brief)
        if not src:
            return {}
        meta = {}
        res = llm.chat_json([{"role": "user", "content": PROMPT + json.dumps(src, ensure_ascii=False)}], tier="large",
                            effort="low", max_tokens=12000, tries=3, meta=meta)
        keep, bad = check(src, res or {})
        u = meta.get("usage") or {}
        print(f"  brief in italiano: {len(keep)}/{len(src)} testi tradotti ({meta.get('model')}, "
              f"{u.get('prompt_tokens')}+{u.get('completion_tokens')} token)"
              + (f"; restano in inglese (numeri diversi o mancanti): {bad[:8]}" if bad else ""))
        return keep
    except Exception as e:
        print(f"  brief in italiano non riuscito ({type(e).__name__}: {e})")
        return {}


def main():
    """Traduce la sintesi gia' salvata di un giorno (data/briefs/<giorno>.json e la pagina web/daily/<giorno>.json)."""
    import argparse
    import os
    from src.brief.daily_brief import BRIEF_DIR, DAILY_DIR, _plain
    ap = argparse.ArgumentParser()
    ap.add_argument("--day", required=True)
    a = ap.parse_args()
    bp, dp = os.path.join(BRIEF_DIR, f"{a.day}.json"), os.path.join(DAILY_DIR, f"{a.day}.json")
    out = json.load(open(bp, encoding="utf-8"))
    out["it"] = translate(out.get("brief") or {})
    json.dump(out, open(bp, "w", encoding="utf-8"), ensure_ascii=False, indent=1, default=_plain)
    if os.path.exists(dp):
        snap = json.load(open(dp, encoding="utf-8"))
        if (snap.get("brief") or {}).get("day") == out.get("day"):
            snap["brief"]["it"] = out["it"]
            json.dump(snap, open(dp, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"), default=_plain)


if __name__ == "__main__":
    main()
