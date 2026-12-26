"""
smart_dip_portfolio.py — Portafoglio SMART MONEY DIP (ribilancio mensile, banda d'isteresi).

Compra i titoli con un segnale smart money FORTE (smart_bonus >= 7: insider, buyback, politici) che
sono in STORNO: rendimento dell'ultimo mese <= 0. Top-5 per score, banda top-5/top-15.
L'idea: un acquisto informato su un titolo appena sceso e' un ingresso a prezzo migliore, e
sull'orizzonte di un mese i titoli tendono a invertire il movimento recente (storni che rimbalzano,
vincitori che ricadono: emerso nei test sui settori).

NIENTE filtri fondamentali (a differenza di SMART MONEY TOP-5): sul forward test, con lo storno i
filtri value/upside/momentum/growth restringevano la lista a 5-6 titoli senza migliorare nulla.
Senza filtri lo storno funziona con QUALSIASI ordinamento (score +15.4%, momentum +18.7%, bonus
+16.9%, value +11.4%, quality +10.3%, piu' bastonati +13.6%), mentre senza storno quasi tutto perde:
e' lo storno l'ingrediente che conta. Score: beta 0.17, DD -1.8%, correlazione ~0.3 con SMART MONEY
TOP-5. CAVEAT: 2 ribilanci.

Riusa il motore di rebuild_rebal (stesso schedule open X+1, cuscinetto di cash, banda, salto delle
sedute con smart_bonus immaturo) con dip_days=21. Forward test dal 2026-09-01, idempotente.

Uso:  python -m src.portfolio.smart_dip_portfolio
"""
import json

from src.paths import data
from src.portfolio.rebuild_rebal import rebuild
from src.portfolio.perf import real_pct

PID = "smartdip"
SMART_MIN = 7             # segnale forte: smart_bonus >= 7 (come SMART MONEY TOP-5)
DIP_DAYS = 21             # storno: rendimento sull'ultimo mese di borsa <= 0
SPEC = {"all": {"smartmoney": SMART_MIN}}   # solo il segnale, nessun filtro fondamentale


def main():
    st = rebuild(PID, spec=SPEC, dip_days=DIP_DAYS)
    with open(data(f"portfolio_state_{PID}.json"), "w") as f:
        json.dump(st, f, indent=2)
    print(f"[{PID}] ricostruito: {len(st['history'])} sedute, {len(st['positions'])} posizioni, "
          f"cash EUR{st['cash']:.0f}, rendimento {real_pct(st) or 0.0:+.2f}% (REAL)")


if __name__ == "__main__":
    main()
