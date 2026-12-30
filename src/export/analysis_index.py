"""
analysis_index.py — Indice delle schede di analisi (web/analysis/<TICKER>.json) per la vista ANALISI di Explorer.

Le schede sono scritte a mano (Claude) e stanno solo nel repository privato: l'indice evita a stocks.html di provare
500 file. Si rigenera dopo ogni scheda nuova o modificata:  python -m src.export.analysis_index
Per titolo: date della scheda, voto di Claude e i 5 criteri (valore e motivo), giudizio in una riga, evento chiave,
ultima decisione dei portafogli CLAUDE.
"""
import glob
import json
import os

from src.paths import web

OUT = web("analysis/index.json")


def entry(a: dict) -> dict:
    s = a.get("summary") or {}
    c = s.get("claude") or {}
    vd = sorted(c.get("verdicts") or [], key=lambda v: v.get("date", ""))
    last = vd[-1] if vd else None
    return {
        "written": a.get("written"), "asof": a.get("asof"),
        "score": c.get("score"),
        "why": {"en": c.get("en", ""), "it": c.get("it", "")} if c else None,
        "crit": {x["k"]: {"v": x.get("v"), "en": x.get("en", ""), "it": x.get("it", "")} for x in c.get("crit") or []},
        "event": s.get("event"),
        "verdict": {k: last.get(k) for k in ("date", "portfolio", "verdict")} if last else None,
    }


def build(folder: str = None) -> dict:
    folder = folder or os.path.dirname(OUT)
    out = {}
    for f in sorted(glob.glob(os.path.join(folder, "*.json"))):
        if os.path.basename(f) == "index.json":
            continue
        with open(f, encoding="utf-8") as fh:
            a = json.load(fh)
        if a.get("ticker"):
            out[a["ticker"]] = entry(a)
    return out


def main():
    idx = build()
    with open(OUT, "w", encoding="utf-8") as fh:
        json.dump({"stocks": idx}, fh, ensure_ascii=False, separators=(",", ":"))
    print(f"indice delle analisi: {len(idx)} schede -> {OUT}")


if __name__ == "__main__":
    main()
