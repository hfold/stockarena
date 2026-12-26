"""
sector_momentum_value_claude_portfolio.py — Portafoglio SECTOR MOMENTUM VALUE CLAUDE (dal 2/11/2026, valutazioni a posteriori fino al 25/12/2026).

Stessi ribilanci di SECTOR MOMENTUM VALUE (regime_portfolio: a inizio mese i 2 titoli piu' economici di ognuno dei 3
settori col momentum 12-1 piu' alto, tenuti finche' restano scelti), ma ogni titolo NUOVO passa prima dalla valutazione di
Claude (scheda src.research.signal_card --profile regime: legame col settore, calo proprio, trappola del valore, notizie,
macrotema; salvata in data/claude_evaluations.json con source "regime"). Si compra solo chi ha COMPRA scritto prima
dell'apertura del ribilancio (o valutato a posteriori, backfill, per i ribilanci del 2/11 e dell'1/12); gli altri posti
restano vuoti e al ribilancio dopo, se il titolo e' ancora scelto, si rivaluta.

Parte dal primo ribilancio dopo il 19/10, quando partono le notizie raccolte (segnale 30/10 -> acquisto 2/11).

Uso:  python -m src.portfolio.sector_momentum_value_claude_portfolio
"""
import json

from src.paths import data
from src.portfolio.perf import real_pct
from src.portfolio import regime_portfolio as rp
from src.research import evaluations as EV

PID = "regimeclaude"
SOURCE = "regime"
START = "2026-11-01"   # primo inizio mese dopo il 19/10 (notizie raccolte): ribilancio del 2/11


def build_state() -> dict:
    return rp.build_state(allow=EV.approved(EV.load(), SOURCE), start=START)


def main():
    st = build_state()
    with open(data(f"portfolio_state_{PID}.json"), "w") as f:
        json.dump(st, f, indent=2)
    print(f"[{PID}] ricostruito: {len(st['history'])} sedute, posizioni {sorted(st['positions'])}, "
          f"giri {[(r['signal'], r['bought']) for r in st.get('rounds', [])]}, rendimento {real_pct(st) or 0.0:+.2f}% (REAL)")


if __name__ == "__main__":
    main()
