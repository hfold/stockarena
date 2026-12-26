"""
post_earning_claude_portfolio.py — Portafoglio SMART POST EARNING CLAUDE (dal 19/10/2026, valutazioni a posteriori fino
al 25/12/2026).

Stessi segnali di SMART POST EARNING (post_earning_portfolio: il bonus smart money compare da 0 a >= 5 entro 3 sedute
dai risultati, senza aspetti negativi nei comunicati; si tiene finche' il segnale resta), ma ogni titolo passa prima
dalla valutazione di Claude (scheda src.research.signal_card --profile postearning: chi compra e quanto, come il mercato
ha preso i conti, notizie, macrotema; salvata in data/claude_evaluations.json con source "postearning"). Entra solo chi
ha COMPRA scritto prima dell'apertura della seduta dopo il segnale (o valutato a posteriori, backfill, per i segnali fino
al 23/12). Le uscite sono quelle del motore.

Parte dal 19/10, quando partono le notizie raccolte.

Uso:  python -m src.portfolio.post_earning_claude_portfolio
"""
import json

from src.paths import data
from src.portfolio.perf import real_pct
from src.portfolio import post_earning_portfolio as pe
from src.research import evaluations as EV

PID = "postearningclaude"
SOURCE = "postearning"
START = "2026-10-19"   # notizie raccolte da qui


def build_state() -> dict:
    return pe.build_state(allow=EV.approved(EV.load(), SOURCE), start=START)


def main():
    st = build_state()
    with open(data(f"portfolio_state_{PID}.json"), "w") as f:
        json.dump(st, f, indent=2)
    print(f"[{PID}] ricostruito: {len(st['history'])} sedute, posizioni {sorted(st['positions'])}, "
          f"giri {[(r['signal'], r['bought']) for r in st.get('rounds', [])]}, rendimento {real_pct(st) or 0.0:+.2f}% (REAL)")


if __name__ == "__main__":
    main()
