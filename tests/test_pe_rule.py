"""P/E dagli utili (04/12/2026, src/rank/factor_ranking.py): EPS mancante o incoerente -> capitalizzazione / utile."""
import unittest
from unittest import mock

import numpy as np
import pandas as pd

from src.rank import factor_ranking as fr


def frame():
    # OK: EPS coerente (P/E 20 vs cap/utile 20.4); V: EPS assente; BKNG: EPS di prima dello split (P/E 0.88)
    mkt = pd.DataFrame({"ticker": ["OK", "V", "BKNG"], "price": [100.0, 430.0, 148.0],
                        "marketCap": [1.02e11, 8.0e11, 4.8e11]})
    fund = pd.DataFrame({"ticker": ["OK", "V", "BKNG"], "eps_ttm": [5.0, np.nan, 168.0],
                         "netincome_ttm": [5.0e9, 2.35e10, 3.13e10], "equity": [2e10, 4e10, -4e9],
                         "revenue_ttm": [5e10, 4e10, 2.6e10], "roe": [0.25, 0.5, np.nan], "roa": [0.1] * 3,
                         "profit_margin": [0.1] * 3, "debt_to_equity": [1.0, 1.0, np.nan],
                         "rev_hist": ["{}"] * 3, "ni_hist": ["{}"] * 3})
    return mkt, fund


class TestPE(unittest.TestCase):
    def test_sostituito_solo_se_manca_o_incoerente(self):
        df = fr.compute_fundamental_factors(*frame()).set_index("ticker")
        self.assertAlmostEqual(df.at["OK", "trailingPE"], 20.0)                  # EPS dichiarato tenuto
        self.assertTrue(pd.isna(df.at["OK", "pe_note"]))
        self.assertAlmostEqual(df.at["V", "trailingPE"], 8.0e11 / 2.35e10)       # EPS mancante
        self.assertEqual(df.at["V", "pe_note"], "eps_missing")
        self.assertAlmostEqual(df.at["BKNG", "trailingPE"], 4.8e11 / 3.13e10)    # P/E 0.88 -> 15.3
        self.assertTrue(df.at["BKNG", "pe_note"].startswith("eps_off:0.0"))

    def test_regola_vecchia_per_lo_storico(self):
        with mock.patch.object(fr, "PE_FROM_EARNINGS", False):
            df = fr.compute_fundamental_factors(*frame()).set_index("ticker")
        self.assertTrue(pd.isna(df.at["V", "trailingPE"]))
        self.assertAlmostEqual(df.at["BKNG", "trailingPE"], 148.0 / 168.0)


if __name__ == "__main__":
    unittest.main()
