"""
test_big_movers.py — Il filtro "fine segnale smart money".

Un calo di score causato dallo SCADERE di un segnale bullish (buyback/insider/politico uscito
dalla finestra 3 mesi -> smart_bonus da >0 a 0) non e' un movimento di mercato ma il
decadimento MECCANICO del bonus: il prezzo non ha fatto nulla, e' solo passato il tempo.
Inquina l'event study (si misura "cosa succede dopo un balzo" e questi non sono balzi veri),
quindi va escluso. NON vanno esclusi i cali con bonus che va NEGATIVO (short spike = segnale
bearish nuovo) ne' i cali per altri fattori (prezzo sceso davvero).

Nessuna rete: la ranking_history e' iniettata.

Uso:  python -m unittest tests.test_big_movers -v
"""
import unittest

import pandas as pd

from src.rank import big_movers


def _hist(righe):
    """ranking_history da righe (date, ticker, score_100, smart_bonus, + profili a 50)."""
    cols = ["value_p", "quality_p", "momentum_p", "lowrisk_p", "growth_p", "upside_p"]
    out = []
    for date, tk, score, bonus, rank in righe:
        r = {"date": date, "ticker": tk, "rank": rank, "score_100": score,
             "smart_bonus": bonus}
        for c in cols:
            r[c] = 50.0
        out.append(r)
    return pd.DataFrame(out)


class TestBonusScadutoTolto(unittest.TestCase):
    """compute() toglie dalla variazione di score la parte dovuta a un bonus BULLISH che scade.
    Il balzo "pulito" misura solo profili+prezzo; un calo tutto-bonus sparisce (sotto soglia)."""

    def test_bonus_scaduto_evento_sparisce(self):
        """smart_bonus 7 -> 0 con score che cala di 7: delta pulito -7-(-7)=0 -> sotto soglia."""
        h = _hist([
            ("2026-09-17", "GILD", 42, 7.0, 100), ("2026-09-17", "AAA", 50, 0.0, 200),
            ("2026-09-18", "GILD", 35, 0.0, 150), ("2026-09-18", "AAA", 50, 0.0, 200),
        ])
        mv = big_movers.compute(h)
        tickers = list(mv["ticker"]) if len(mv) else []
        self.assertNotIn("GILD", tickers,
                         "calo tutto da bonus scaduto (7->0) -> delta pulito 0, non e' un mover")

    def test_calo_misto_resta_al_netto_del_bonus(self):
        """score -10 di cui -3 bonus (7->4) e -7 mercato: delta pulito -10-(-3)=-7 -> resta,
        e il delta registrato e' -7 (il movimento reale), non -10."""
        h = _hist([
            ("2026-09-17", "EEE", 50, 7.0, 100), ("2026-09-17", "AAA", 50, 0.0, 200),
            ("2026-09-18", "EEE", 40, 4.0, 180), ("2026-09-18", "AAA", 50, 0.0, 200),
        ])
        mv = big_movers.compute(h)
        row = mv[mv["ticker"] == "EEE"]
        self.assertEqual(len(row), 1, "il calo reale di -7 resta un big mover")
        self.assertEqual(int(row.iloc[0]["delta"]), -7,
                         "delta registrato = movimento reale (-7), non -10 (bonus tolto)")

    def test_short_spike_tenuto(self):
        """smart_bonus 0 -> -5 (short interest esploso = segnale bearish NUOVO, non scadenza):
        NON si tocca. score 50->44 (delta -6): resta -6, non viene ripulito."""
        h = _hist([
            ("2026-09-17", "BBB", 50, 0.0, 100), ("2026-09-17", "AAA", 50, 0.0, 200),
            ("2026-09-18", "BBB", 44, -5.0, 150), ("2026-09-18", "AAA", 50, 0.0, 200),
        ])
        mv = big_movers.compute(h)
        row = mv[mv["ticker"] == "BBB"]
        self.assertEqual(len(row), 1, "short spike e' un segnale reale, resta un big mover")
        self.assertEqual(int(row.iloc[0]["delta"]), -6,
                         "bonus che va negativo (short) NON si tocca: delta resta -6")

    def test_calo_altro_driver_tenuto(self):
        """Un calo di score per un fattore NON smart money (bonus fermo) e' un movimento reale."""
        h = _hist([
            ("2026-09-17", "CCC", 50, 0.0, 100), ("2026-09-17", "AAA", 50, 0.0, 200),
            ("2026-09-18", "CCC", 42, 0.0, 180), ("2026-09-18", "AAA", 50, 0.0, 200),
        ])
        mv = big_movers.compute(h)
        self.assertIn("CCC", list(mv["ticker"]) if len(mv) else [])

    def test_balzo_positivo_smart_money_tenuto(self):
        """Un BALZO positivo guidato dallo smart money (bonus 0->7, SALE) e' un segnale reale,
        non si tocca: il bonus che cresce e' informazione vera."""
        h = _hist([
            ("2026-09-17", "DDD", 50, 0.0, 200), ("2026-09-17", "AAA", 50, 0.0, 100),
            ("2026-09-18", "DDD", 57, 7.0, 150), ("2026-09-18", "AAA", 50, 0.0, 100),
        ])
        mv = big_movers.compute(h)
        row = mv[mv["ticker"] == "DDD"]
        self.assertEqual(len(row), 1)
        self.assertEqual(int(row.iloc[0]["delta"]), 7, "bonus che sale non si tocca: delta +7")


if __name__ == "__main__":
    unittest.main(verbosity=2)
