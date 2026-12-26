import os
import tempfile
import unittest
from unittest import mock

import numpy as np
import pandas as pd

from src.rank import factor_raw_history as frh


class TestFactorRawHistory(unittest.TestCase):
    def test_seduta_sostituita_e_infiniti_tolti(self):
        r = pd.DataFrame({"ticker": ["AAA", "BBB"], "GICS Sector": ["Energy", "Utilities"],
                          "trailingPE": [12.345678, np.inf], "upside": [0.2, None]})
        with tempfile.TemporaryDirectory() as d, mock.patch.object(frh, "DIR", d):
            frh.append(r, "2026-12-17", verbose=False)
            frh.append(r.assign(trailingPE=[20.0, 5.0]), "2026-12-17", verbose=False)   # rilancio: sostituisce
            frh.append(r, "2026-12-18", verbose=False)
            h = frh.load()
            self.assertEqual(len(h), 4)
            self.assertEqual(h[(h.date == "2026-12-17") & (h.ticker == "AAA")].trailingPE.item(), 20.0)
            self.assertTrue(pd.isna(h[(h.date == "2026-12-18") & (h.ticker == "BBB")].trailingPE.item()))
            self.assertEqual(h[(h.date == "2026-12-18") & (h.ticker == "AAA")].trailingPE.item(), 12.3457)
            self.assertEqual(list(h.columns[:3]), ["date", "ticker", "sector"])
            self.assertTrue(os.path.exists(os.path.join(d, "factor_raw_2026-12.csv")))
            self.assertEqual(len(frh.load(since="2026-12-18")), 2)


if __name__ == "__main__":
    unittest.main()
