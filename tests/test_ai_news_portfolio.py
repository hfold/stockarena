"""Test di AI NEWS senza rete: la seduta d'ingresso non e' mai un open precedente al momento dello score."""
import unittest

import pandas as pd

from src.portfolio import ai_news_portfolio as ai


class TestEntryIndex(unittest.TestCase):
    sedute = list(pd.to_datetime(["2026-10-23", "2026-10-26", "2026-10-27", "2026-10-28"]))

    def test_score_notturno_compra_all_open_dello_stesso_giorno(self):
        # cron all'01:15 UTC del 27: l'open del 27 (13:30 UTC) e' dopo -> si compra il 27
        self.assertEqual(ai._entry_index(self.sedute, "2026-10-27T01:15:00Z"), 2)

    def test_score_a_mercato_aperto_compra_la_seduta_dopo(self):
        # score calcolato alle 17:00 UTC del 26, a mercato gia' aperto -> si compra il 27, non il 26
        self.assertEqual(ai._entry_index(self.sedute, "2026-10-26T17:00:00Z"), 2)

    def test_seduta_non_ancora_nel_cache(self):
        self.assertIsNone(ai._entry_index(self.sedute, "2026-10-28T20:00:00Z"))


class TestRules(unittest.TestCase):
    roles = {"TXN": {"held": [], "mover": True}, "HAL": {"held": ["bigmovers"], "mover": True},
             "DOW": {"held": ["bigmovers"], "mover": False}}

    def test_ai_movers_qualsiasi_mover_detenuto_o_no(self):
        q = ai.CONFIGS["aimovers"]["qualifies"]
        self.assertTrue(q("TXN", self.roles, {}))     # mover non detenuto (driver growth)
        self.assertTrue(q("HAL", self.roles, {}))     # mover gia' detenuto
        self.assertFalse(q("DOW", self.roles, {}))    # detenuto ma non mover nell'ultima seduta


if __name__ == "__main__":
    unittest.main()
