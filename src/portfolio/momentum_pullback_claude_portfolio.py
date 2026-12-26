"""
momentum_pullback_claude_portfolio.py — Portafoglio MOMENTUM PULLBACK CLAUDE (dal 2/11/2026, forward test vero dal 24/12/2026).

Stessi ribilanci di MOMENTUM PULLBACK (contrarian_aggressive_portfolio: a inizio mese i 5 titoli con momentum >= 70
in storno a 3 mesi, i piu' sani per value+quality, al massimo 1 per settore, tenuti 2 mesi), ma ogni titolo passa prima
dalla valutazione di Claude (scheda src.research.signal_card con possesso 42 sedute + notizie + macrotema, salvata in
data/claude_evaluations.json con source "contrarian_aggr"). Si compra solo chi ha COMPRA scritto prima dell'apertura
del ribilancio (o valutato a posteriori, backfill, per i ribilanci del 2/11 e dell'1/12); gli altri posti restano vuoti.

Parte dal primo ribilancio dopo il 19/10, quando partono le notizie raccolte (signal 30/10 -> acquisto 2/11).

Uso:  python -m src.portfolio.momentum_pullback_claude_portfolio
"""
import json

from src.paths import data
from src.portfolio.perf import real_pct
from src.portfolio import contrarian_aggressive_portfolio as ca
from src.research import evaluations as EV

PID = "momentumpullbackclaude"
SOURCE = "contrarian_aggr"
START = "2026-11-01"   # primo inizio mese dopo il 19/10 (notizie raccolte): ribilancio del 2/11


def build_state() -> dict:
    ev = EV.load()
    return ca.build_state(allow=EV.approved(ev, SOURCE), start=START, sell=EV.rejected(ev, SOURCE))


def main():
    st = build_state()
    with open(data(f"portfolio_state_{PID}.json"), "w") as f:
        json.dump(st, f, indent=2)
    print(f"[{PID}] ricostruito: {len(st['history'])} sedute, posizioni {sorted(st['positions'])}, "
          f"ribilanci {[(r['signal'], r['bought']) for r in st.get('rounds', [])]}, rendimento {real_pct(st) or 0.0:+.2f}% (REAL)")


if __name__ == "__main__":
    main()
