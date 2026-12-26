"""Settimana in arrivo (edizione weekend): niente societa' che hanno GIA' depositato i risultati (21/12/2026: Yahoo dava
ancora Micron e General Mills il 23/12, uscite il 17)."""
import unittest

import pandas as pd

from src.brief import brief_facts as bf


class TestRisultatiRecenti(unittest.TestCase):
    def test_8k_202_recente(self):
        f = pd.DataFrame({"ticker": ["MU", "GIS", "AAA", "BBB", "CCC"],
                          "form": ["8-K", "8-K", "8-K", "10-Q", "8-K"],
                          "items": ["2.02,9.01", "5.02,9.01", "2.02", None, "2.02"],
                          "date": ["2026-12-17", "2026-12-17", "2026-09-30", "2026-12-17", "2026-12-21"]})
        # MU: risultati il 17; GIS: 8-K non di risultati; AAA: troppo vecchio; BBB: 10-Q; CCC: dopo la seduta
        self.assertEqual(bf._recent_reporters("2026-12-18", f), {"MU"})


if __name__ == "__main__":
    unittest.main()
