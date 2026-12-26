"""
strong_momentum_claude_portfolio.py — Portafoglio STRONG MOMENTUM CLAUDE (dal 2/11/2026, valutazioni a posteriori fino
al 25/12/2026).

Stessi ribilanci di STRONG MOMENTUM (rebuild_rebal, pid aggressive: a inizio mese i primi 5 per score fra i titoli con
momentum >= 70, qualita' >= 70, crescita >= 60, upside >= 30, basso rischio >= 20, max 3 per settore; tenuti finche'
restano fra i primi 15 e passano i filtri), ma ogni titolo NUOVO passa prima dalla valutazione di Claude (scheda
src.research.signal_card --profile aggressive + notizie + macrotema, salvata in data/claude_evaluations.json con source
"aggressive"). Si compra solo chi ha COMPRA scritto prima dell'apertura del ribilancio (o valutato a posteriori,
backfill, per i ribilanci del 2/11 e dell'1/12); gli altri posti restano vuoti.

Parte dal primo ribilancio dopo il 19/10, quando partono le notizie raccolte (segnale 30/10 -> acquisto 2/11).

Uso:  python -m src.portfolio.strong_momentum_claude_portfolio
"""
import json

from src.paths import data
from src.portfolio.perf import real_pct
from src.portfolio import rebuild_rebal as rr
from src.research import evaluations as EV

PID = "aggressiveclaude"
SOURCE = "aggressive"
START = "2026-11-01"   # primo inizio mese dopo il 19/10 (notizie raccolte): ribilancio del 2/11


def build_state() -> dict:
    return rr.rebuild(SOURCE, allow=EV.approved(EV.load(), SOURCE), start=START)


def main():
    st = build_state()
    with open(data(f"portfolio_state_{PID}.json"), "w") as f:
        json.dump(st, f, indent=2)
    print(f"[{PID}] ricostruito: {len(st['history'])} sedute, posizioni {sorted(st['positions'])}, "
          f"ribilanci {[(r['signal'], r['bought']) for r in st.get('rounds', [])]}, rendimento {real_pct(st) or 0.0:+.2f}% (REAL)")


if __name__ == "__main__":
    main()
