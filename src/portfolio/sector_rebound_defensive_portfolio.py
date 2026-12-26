"""
sector_rebound_defensive_portfolio.py — Portafoglio SECTOR REBOUND DEF (event-driven, forward test).

Gemello di SECTOR REBOUND UPSIDE (sector_rebound_portfolio, stesso motore e stesse regole): quando un ETF di settore
e' in ipervenduto forte (il segnale di ETF REBOUND) compra i 3 titoli di quel settore con il LOW-RISK piu' alto
(lowrisk_p: bassa volatilita' e drawdown contenuti) invece che con l'upside piu' alto. Escono insieme quando l'RSI14
dell'ETF torna sopra 50 o dopo 21 sedute; al massimo 15 posizioni, EUR2000 per titolo.

Forward test 2/9-12/11 (13/11, stessi 8 segnali): lowrisk +6.2% REAL, vol 9.5%, max DD -1.9%; upside +16.1%, vol 25.5%,
DD -3.3%; l'ETF stesso (ETF REBOUND) +4.5%, vol 12.6%. Rendimento per unita' di rischio simile all'upside, con un terzo
della volatilita', e meglio dell'ETF: i titoli calmi del settore che rimbalza. Comprano titoli diversi (upside: i piu'
scesi, CIEN/COHR/FLEX; lowrisk: AAPL/MSI/KMI/OKE) -> si completano. CAVEAT: 8 segnali; sui 6 anni (prezzi) i titoli
meno volatili del settore rendevano un po' MENO del settore (-0.8% per operazione): e' un'ipotesi del forward test.

Uso:  python -m src.portfolio.sector_rebound_defensive_portfolio
"""
import json

from src.paths import data
from src.portfolio.perf import real_pct
from src.portfolio import sector_rebound_portfolio as srp

PID = "sectorreboundlr"
PICK_COL = "lowrisk_p"


def build_state() -> dict:
    return srp.build_state(pick_col=PICK_COL)


def main():
    st = build_state()
    with open(data(f"portfolio_state_{PID}.json"), "w") as f:
        json.dump(st, f, indent=2)
    print(f"[{PID}] ricostruito: {len(st['history'])} sedute, posizioni {sorted(st['positions'])}, "
          f"giri aperti {st['episodes']}, rendimento {real_pct(st) or 0.0:+.2f}% (REAL)")


if __name__ == "__main__":
    main()
