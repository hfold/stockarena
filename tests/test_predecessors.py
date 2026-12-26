import unittest

import pandas as pd

from src.collect import predecessors as P


def _rows(vals):
    return pd.DataFrame([{"ticker": "X", "tag": t, "unit": "USD", "start": s, "end": e, "val": v, "fy": None, "fp": None,
                          "form": "10-Q", "filed": f, "accn": "a"} for t, s, e, v, f in vals])


class TestPredecessors(unittest.TestCase):
    def test_period_ni_quarters_and_tag_order(self):
        d = _rows([("NetIncomeLoss", "2025-04-01", "2025-06-30", 7.0, "2025-08-01"),
                   ("ProfitLoss", "2025-04-01", "2025-06-30", 7.5, "2025-08-01"),     # NetIncomeLoss ha la precedenza
                   ("ProfitLoss", "2025-01-01", "2025-03-31", 6.0, "2025-05-01"),
                   ("NetIncomeLoss", "2025-06-01", "2025-06-30", 1.0, "2025-08-01")])  # un mese: troppo breve
        s = P._period_ni(d)
        self.assertEqual(s[("2025-04-01", "2025-06-30")], 7.0)
        self.assertEqual(s[("2025-01-01", "2025-03-31")], 6.0)
        self.assertNotIn(("2025-06-01", "2025-06-30"), s.index)


if __name__ == "__main__":
    unittest.main()
