"""
ai_shareholder_claude_portfolio.py — Portafoglio AI SHAREHOLDER CLAUDE (dal 26/10/2026, valutazioni a posteriori fino al 25/12/2026).

Stessi segnali di AI SHAREHOLDER (ai_news_portfolio, aievents: un 8-K fuori dalla trimestrale senza aspetti negativi e con
un +1 su capitale restituito, guidance o utili, tenuto 10 sedute), ma ogni titolo passa prima dalla valutazione di Claude
(scheda src.research.signal_card --profile aievents: cosa annuncia il comunicato, quanto pesa il buyback sulla
capitalizzazione, quanto il prezzo l'ha gia' preso, risultati nelle 10 sedute, notizie, macrotema; salvata in
data/claude_evaluations.json con source "aievents"). Il segnale e' la seduta prima dell'ingresso: entra solo chi ha COMPRA
scritto prima dell'apertura in cui si compra (o valutato a posteriori, backfill, per i segnali fino al 24/12). Il rinnovo
di chi e' gia' dentro (un nuovo comunicato nelle 10 sedute) non si rivaluta; le uscite sono quelle del motore.

Uso:  python -m src.portfolio.ai_shareholder_claude_portfolio
"""
import json

from src.paths import data
from src.portfolio.perf import real_pct
from src.portfolio import ai_news_portfolio as an
from src.research import evaluations as EV

PID = "aieventsclaude"
SOURCE = "aievents"
START = "2026-10-26"   # come AI SHAREHOLDER (primo giorno coi comunicati letti)


def build_state() -> dict:
    return an.build_state("aievents", allow=EV.approved(EV.load(), SOURCE), start=START)


def main():
    st = build_state()
    with open(data(f"portfolio_state_{PID}.json"), "w") as f:
        json.dump(st, f, indent=2)
    print(f"[{PID}] ricostruito: {len(st['history'])} sedute, posizioni {sorted(st['positions'])}, "
          f"giri {[(r['signal'], r['bought']) for r in st.get('rounds', [])]}, rendimento {real_pct(st) or 0.0:+.2f}% (REAL)")


if __name__ == "__main__":
    main()
