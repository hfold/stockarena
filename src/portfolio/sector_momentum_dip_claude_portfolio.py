"""
sector_momentum_dip_claude_portfolio.py — Portafoglio SECTOR MOMENTUM DIP CLAUDE (dal 2/11/2026, valutazioni a posteriori fino al 25/12/2026).

Stessi ribilanci di SECTOR MOMENTUM DIP (regime_dip_portfolio: a inizio mese, nei 3 settori col momentum 12-1 piu' alto,
i 3 titoli piu' solidi per qualita' scesi nell'ultimo mese, tenuti finche' restano scelti), ma ogni titolo NUOVO passa prima
dalla valutazione di Claude (scheda src.research.signal_card --profile regime_dip: legame col settore, storno passeggero o no,
qualita' vera, calo sui conti, notizie, macrotema; salvata in data/claude_evaluations.json con source "regime_dip"). Si
compra solo chi ha COMPRA scritto prima dell'apertura del ribilancio (o valutato a posteriori, backfill, per i ribilanci
del 2/11 e dell'1/12); gli altri posti restano vuoti e al ribilancio dopo, se il titolo e' ancora scelto, si rivaluta.

Parte dal primo ribilancio dopo il 19/10, quando partono le notizie raccolte (segnale 30/10 -> acquisto 2/11).

Uso:  python -m src.portfolio.sector_momentum_dip_claude_portfolio
"""
import json

from src.paths import data
from src.portfolio.perf import real_pct
from src.portfolio import regime_dip_portfolio as rd
from src.research import evaluations as EV

PID = "regimedipclaude"
SOURCE = "regime_dip"
START = "2026-11-01"   # primo inizio mese dopo il 19/10 (notizie raccolte): ribilancio del 2/11


def build_state() -> dict:
    return rd.build_state(allow=EV.approved(EV.load(), SOURCE), start=START)


def main():
    st = build_state()
    with open(data(f"portfolio_state_{PID}.json"), "w") as f:
        json.dump(st, f, indent=2)
    print(f"[{PID}] ricostruito: {len(st['history'])} sedute, posizioni {sorted(st['positions'])}, "
          f"giri {[(r['signal'], r['bought']) for r in st.get('rounds', [])]}, rendimento {real_pct(st) or 0.0:+.2f}% (REAL)")


if __name__ == "__main__":
    main()
