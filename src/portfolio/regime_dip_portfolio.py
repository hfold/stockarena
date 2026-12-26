"""
regime_dip_portfolio.py — Portafoglio SECTOR MOMENTUM DIP (ribilancio mensile).

Compra gli STORNI dei titoli solidi dentro i 3 settori col MOMENTUM 12-1 piu' alto: in ogni settore, tra
i titoli scesi nell'ultimo mese (pullback), i piu' SOLIDI per QUALITY. L'idea: un titolo di qualita' che
ha appena stornato dentro un settore in trend tende a riprendere il settore (sull'orizzonte di un mese
i titoli tendono a invertire il movimento recente, emerso in tutti i test sugli storni).

  SETTORI: i 3 settori GICS per momentum 12-1 (vedi regime_portfolio.top_mom_sectors). Sostituisce il
           vecchio filtro regime >= 67, che sul backtest 2022-2026 non prevedeva quali settori battono
           gli altri.
  SELEZIONE: ribilancio MENSILE. In OGNI settore top-3, tra i titoli con rendimento ultimo mese <= 0 e
           lowrisk_p >= 20 (dal 07/11: fuori i piu' volatili, vedi LOWRISK_MIN), i
           PER_SECTOR=3 con QUALITY_P piu' alta: fino a 9 titoli, sempre distribuiti sui 3 settori. Al
           ribilancio si vende chi non e' piu' selezionato (ha recuperato lo storno, il settore e' uscito
           dai top-3 o altri titoli piu' solidi l'hanno superato), si comprano i nuovi, si tiene chi resta.
           Forward test: +8.9% (come la versione regime, +9.0%).
  ESECUZIONE: segnale all'ultima seduta del mese precedente, acquisto all'open del 1o del mese nuovo
           (open X+1), IDENTICO agli altri.
  PESO:    equal-weight fisso POSITION_EUR per titolo.

Motore comune: regime_portfolio.build_sector_state. Forward test dal 2026-09-01, idempotente.

Uso:  python -m src.portfolio.regime_dip_portfolio
"""
import json

import pandas as pd

from src.paths import data
from src.portfolio.regime_portfolio import build_sector_state, START
from src.portfolio.perf import real_pct

PID = "regime_dip"
PULLBACK_DAYS = 21        # storno: rendimento sull'ultimo mese di borsa <= 0
PER_SECTOR = 3            # titoli per settore -> fino a 9
# SOGLIA MINIMA DI RISCHIO (07/11, deciso con l'utente): fuori i titoli con lowrisk_p < 20 (il 20% piu' volatile).
# Forward test 2/9-6/11 (3 ribilanci): REAL da -2.8% a +5.2%, volatilita' da 25% a 16%, max DD da -11.6% a -6.2%;
# la soglia migliora a ogni livello provato (10-30), con 3 come con 2 titoli per settore. Correlazione con la versione
# senza soglia 0.83: stessa idea, senza WDC/STX/MU/TPL. Da 25 in su il portafoglio diventa un altro difensivo
# (correlazione ~0.5 con MINVAR/QUALITY/SMART DEFENSIVE). Provati e scartati: 1 o 2 titoli per settore (peggio a
# ogni soglia), top-5 settori x 1 (-11%), tutti i settori con momentum > 0 (un portafoglio difensivo in piu').
LOWRISK_MIN = 20


def pick_dip_quality(sub: pd.DataFrame, i: int, px, n: int = PER_SECTOR) -> list:
    """Nel settore: titoli in storno a 1 mese e non tra i piu' volatili (lowrisk_p >= LOWRISK_MIN), i PER_SECTOR
    con quality_p piu' alta."""
    dip = []
    for _, r in sub.iterrows():
        a, b = px(r["ticker"], i - PULLBACK_DAYS), px(r["ticker"], i)
        if a and b and b <= a and pd.notna(r["quality_p"]) and pd.notna(r["lowrisk_p"]) \
                and r["lowrisk_p"] >= LOWRISK_MIN:
            dip.append((r["ticker"], r["quality_p"]))
    dip.sort(key=lambda x: -x[1])
    return [t for t, _ in dip[:n]]


def build_state(allow=None, start: str = START) -> dict:
    return build_sector_state(pick_dip_quality, start, allow)


def main():
    st = build_state()
    with open(data(f"portfolio_state_{PID}.json"), "w") as f:
        json.dump(st, f, indent=2)
    perf = real_pct(st) or 0.0
    print(f"[{PID}] stato ricostruito: {len(st['history'])} sedute, "
          f"{len(st['positions'])} posizioni aperte, rendimento {perf:+.2f}% (REAL)")


if __name__ == "__main__":
    main()
