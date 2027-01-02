"""Candele del grafico della pagina titolo (01/01/2027): rapporti apertura/massimo/minimo sulla chiusura
(price_cache._hlo_frame) ed export in punti base (export_prices._hlo_payload)."""
import unittest

import numpy as np
import pandas as pd

from src.export import export_prices
from src.rank import price_cache


def _yf(rows: dict) -> pd.DataFrame:
    """Finto yf.download multi-ticker: {ticker: [(open, high, low, close), ...]}."""
    idx = pd.date_range("2026-12-28", periods=len(next(iter(rows.values()))), freq="B")
    cols = {}
    for f, k in (("Open", 0), ("High", 1), ("Low", 2), ("Close", 3)):
        for tk, vals in rows.items():
            cols[(f, tk)] = [v[k] for v in vals]
    return pd.DataFrame(cols, index=idx)


class TestHloFrame(unittest.TestCase):
    def test_ratios_on_close(self):
        f = price_cache._hlo_frame(_yf({"AAA": [(99, 102, 98, 100), (100, 101, 95, 96)]}), ["AAA"])
        self.assertAlmostEqual(f["AAA.o"].iloc[0], 0.99)
        self.assertAlmostEqual(f["AAA.h"].iloc[0], 1.02)
        self.assertAlmostEqual(f["AAA.l"].iloc[1], 95 / 96, places=5)

    def test_high_and_low_contain_open_and_close(self):
        # Yahoo a volte da' il massimo sotto la chiusura (aggiustamenti): si allarga
        f = price_cache._hlo_frame(_yf({"AAA": [(101, 100.5, 99, 100)]}), ["AAA"])
        self.assertAlmostEqual(f["AAA.h"].iloc[0], 1.01)
        self.assertLessEqual(f["AAA.l"].iloc[0], 1.0)

    def test_volume_kept_when_present(self):
        px = _yf({"AAA": [(99, 102, 98, 100)]})
        px[("Volume", "AAA")] = [5_000_000]
        f = price_cache._hlo_frame(px, ["AAA"])
        self.assertEqual(f["AAA.v"].iloc[0], 5_000_000)

    def test_absurd_ratios_become_empty(self):
        f = price_cache._hlo_frame(_yf({"AAA": [(300, 310, 290, 100), (99, 101, 98, 100)]}), ["AAA"])
        self.assertEqual(len(f), 1)                          # la seduta assurda resta vuota e si scarta
        self.assertAlmostEqual(f["AAA.o"].iloc[0], 0.99)


class TestHloPayload(unittest.TestCase):
    def test_basis_points_aligned_with_close(self):
        idx = pd.date_range("2026-12-28", periods=3, freq="B")
        hlo = pd.DataFrame({"AAA.o": [0.99, np.nan, 1.0035], "AAA.h": [1.02, np.nan, 1.01], "AAA.l": [0.98, np.nan, 0.995]},
                           index=idx)
        o, h, l = export_prices._hlo_payload(hlo, "AAA", idx)
        self.assertEqual(o, [-100, None, 35])
        self.assertEqual(h[0], 200)
        self.assertEqual(l[2], -50)

    def test_volume_in_thousands(self):
        idx = pd.date_range("2026-12-28", periods=3, freq="B")
        hlo = pd.DataFrame({"AAA.v": [1_234_567, np.nan, 900]}, index=idx)
        self.assertEqual(export_prices._vol_payload(hlo, "AAA", idx), [1235, None, 1])

    def test_missing_ticker(self):
        self.assertIsNone(export_prices._hlo_payload(pd.DataFrame(), "AAA", pd.DatetimeIndex([])))


if __name__ == "__main__":
    unittest.main()
