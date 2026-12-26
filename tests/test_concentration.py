import unittest

import numpy as np
import pandas as pd

from src.macro import concentration as c


class TestSegnali(unittest.TestCase):
    def test_riarmo(self):
        idx = pd.bdate_range("2020-01-01", periods=8)
        r = pd.Series([40, 25, 20, 45, 55, 28, 80, 40], index=idx)
        ev = c.events(r)
        # 25: primo sotto 30; 20 non conta (non riarmato); 55 riarma; 28 nuovo segnale; 80 sopra 75; 40 riarma l'alto
        self.assertEqual(ev, [(idx[1], "low"), (idx[5], "low"), (idx[6], "high")])

    def test_fascia_curva(self):
        self.assertEqual(c.band(-0.3), "flat")
        self.assertEqual(c.band(0.5), "mid")
        self.assertEqual(c.band(2.0), "steep")
        self.assertIsNone(c.band(np.nan))

    def test_giunzione(self):
        idx = pd.bdate_range("2010-01-01", periods=10)
        hist = pd.DataFrame({"SPY": np.arange(10, 20.0), "RSP": 10.0}, index=idx)
        cache = pd.DataFrame({"SPY": np.arange(16, 20.0) * 2, "RSP": 10.0}, index=idx[6:])
        R = c.long_ratio(cache, hist)
        self.assertEqual(len(R), 10)
        self.assertAlmostEqual(R.iloc[6], 3.2)                    # dal cache
        self.assertAlmostEqual(R.iloc[5], 1.5 * 2)                # storico riscalato x2 alla giunzione

    def test_segnale_attivo_e_statistiche(self):
        idx = pd.bdate_range("2005-01-01", periods=900)
        rng = np.random.default_rng(1)
        ratio = np.exp(np.cumsum(rng.normal(0, 0.004, 900)))
        ratio[-20:] = ratio[-21] * np.exp(-np.arange(1, 21) * 0.01)   # crollo finale: RSI sotto 30
        hist = pd.DataFrame({"SPY": ratio, "RSP": 1.0}, index=idx)
        curve = pd.Series(0.2, index=idx)
        s = c.signal(None, days=300, hist=hist, curve=curve)
        self.assertEqual(s["active"]["kind"], "low")
        self.assertEqual(s["band"], "flat")
        self.assertLess(s["rsi"], 30)
        st = s["stats"]["low_flat"]
        self.assertLessEqual(st["hit"], st["n"])
        self.assertIsNone(s["active"]["fwd"])                       # i 6 mesi dopo non sono ancora passati
        self.assertTrue(all(e["fwd"] is None or isinstance(e["fwd"], float) for e in s["events"]))
        self.assertEqual(len(s["rsi_daily"]), 300)


if __name__ == "__main__":
    unittest.main()
