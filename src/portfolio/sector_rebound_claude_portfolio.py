"""
sector_rebound_claude_portfolio.py — Portafoglio SECTOR REBOUND CLAUDE (event-driven, dal 19/10/2026, quando partono le notizie; forward test vero dal 24/12/2026).

Stessi giri di SECTOR REBOUND UPSIDE (sector_rebound_portfolio: ETF di settore in ipervenduto, i 3 titoli del settore con
l'upside piu' alto, uscita insieme quando l'RSI14 dell'ETF torna sopra 50 o dopo 21 sedute), ma ogni candidato passa
prima dalla valutazione di Claude (checklist della scheda src.research.signal_card + lettura delle notizie, salvata in
data/claude_evaluations.json da src.research.evaluations). Si compra solo chi ha COMPRA scritto PRIMA dell'apertura
d'ingresso; ATTENDI, SCARTA, nessuna valutazione o valutazione in ritardo = quel posto del giro resta vuoto.

Serve a misurare se il giudizio aggiunge qualcosa alla scelta automatica: sul sito si confronta con SECTOR REBOUND
UPSIDE, e la sezione VALUTAZIONI mostra per ogni titolo cosa e' stato deciso e come e' andato il giro (anche gli scartati).

Uso:  python -m src.portfolio.sector_rebound_claude_portfolio
"""
import json

from src.paths import data
from src.portfolio.perf import real_pct
from src.portfolio import sector_rebound_portfolio as srp
from src.research import evaluations as EV

PID = "sectorreboundclaude"
START = "2026-10-19"   # primo giorno con le notizie raccolte (stessi giri del motore da qui); giri dal 22/10 al 15/12 valutati a posteriori (backfill)


def build_state() -> dict:
    return srp.build_state(allow=EV.approved(EV.load()), start=START)


def main():
    st = build_state()
    with open(data(f"portfolio_state_{PID}.json"), "w") as f:
        json.dump(st, f, indent=2)
    print(f"[{PID}] ricostruito: {len(st['history'])} sedute, posizioni {sorted(st['positions'])}, "
          f"giri {len(st.get('rounds', []))}, rendimento {real_pct(st) or 0.0:+.2f}% (REAL)")


if __name__ == "__main__":
    main()
