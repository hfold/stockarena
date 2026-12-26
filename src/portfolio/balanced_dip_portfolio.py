"""
balanced_dip_portfolio.py — Portafoglio BALANCED DIP (ribilancio mensile, banda d'isteresi).

I titoli SENZA punti deboli (tutti e 6 i fattori >= 40) comprati in STORNO: rendimento dell'ultimo
mese <= 0. Top-5 per CALO del mese (i piu' scontati prima, dal 12/11; prima per score), banda top-5/top-15. Stessa idea di SECTOR MOMENTUM DIP e SMART MONEY DIP:
sull'orizzonte di un mese i titoli tendono a invertire il movimento recente, e uno storno su un titolo
solido e' un ingresso a prezzo migliore.

Sul forward test (2 ribilanci): +6.9% con DD -2.0% e beta ~0.4, contro +0.8% senza storno. Lo storno
migliora con ogni finestra provata (2 settimane-3 mesi) e con ogni cap di settore; 1 mese e' al centro
della zona che funziona ed e' la stessa finestra degli altri DIP. Filtro sul regime di settore SCARTATO:
peggiora in tutte le combinazioni. Per stile e' vicino al gruppo DEFENSIVE (corr ~0.7 con CONTRARIAN,
~0.5 con MIN VARIANCE/SMART DEF/QUALITY).

ORDINE (12/11, deciso con l'utente): per rendimento dell'ultimo mese, dal piu' negativo, invece che per score.
Forward test 1/9-11/11 (3 ribilanci): +3.5% -> +12.0%, vol 18.5% -> 19.5%, DD -6.7% -> -6.1%, corr SPY 0.70 -> 0.59,
corr 0.89 con la versione per score. Per VALUE invece +0.9%. La differenza viene quasi tutta da ottobre; il 30/10
i candidati erano solo 6.

Riusa il motore di rebuild_rebal (schedule open X+1, cuscinetto di cash, banda). Forward test dal
2026-09-01, idempotente.

Uso:  python -m src.portfolio.balanced_dip_portfolio
"""
import json

from src.paths import data
from src.portfolio.rebuild_rebal import rebuild
from src.portfolio.perf import real_pct

PID = "balanced_dip"
FLOOR = 40                # tutti i fattori >= 40 (a 30 rende simile, ma la lista e' piu' larga e varia)
DIP_DAYS = 21             # storno: rendimento sull'ultimo mese di borsa <= 0
SPEC = {"all": {k: FLOOR for k in ("value", "quality", "momentum", "lowrisk", "growth", "upside")}}
ORDER = "dip"             # top 5 per calo del mese (i piu' scontati), non per score


def main():
    st = rebuild(PID, spec=SPEC, dip_days=DIP_DAYS, order=ORDER)
    with open(data(f"portfolio_state_{PID}.json"), "w") as f:
        json.dump(st, f, indent=2)
    print(f"[{PID}] ricostruito: {len(st['history'])} sedute, {len(st['positions'])} posizioni, "
          f"cash EUR{st['cash']:.0f}, rendimento {real_pct(st) or 0.0:+.2f}% (REAL)")


if __name__ == "__main__":
    main()
