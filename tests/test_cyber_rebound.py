"""CYBER REBOUND UPSIDE (02/01/2027): ingresso solo con XLK in ipervenduto e titolo sopra la media a 200 sedute, ordine per
upside, al massimo MAX_POS posti, uscita dopo HOLD sedute. Cache e ranking finti."""
import os
import tempfile
import unittest
from unittest import mock

import numpy as np
import pandas as pd

from src.portfolio import cyber_rebound_portfolio as cyb


class CyberReboundTest(unittest.TestCase):
    def setUp(self):
        n = 420
        idx = pd.bdate_range("2025-06-02", periods=n)
        self.idx = idx
        up = np.linspace(100, 200, n)
        px = {"SPY": up, "PANW": up, "CRWD": up, "FTNT": up, "OKTA": up, "GEN": up[::-1].copy(), "AKAM": up, "FFIV": up}
        xlk = np.linspace(100, 150, n)
        k = 300                                  # crollo di XLK: -3% al giorno, gia' il primo giorno RSI14 < 30
        self.sig = k
        for j in range(k, k + 7):
            xlk[j] = xlk[j - 1] * 0.97
        xlk[k + 7:] = xlk[k + 6] * np.linspace(1.01, 1.4, n - k - 7)   # poi risale: il segnale si spegne
        px["XLK"] = xlk
        self.cache = pd.DataFrame(px, index=idx)
        self.tmp = tempfile.mkdtemp()
        pd.DataFrame({"Symbol": cyb.UNIVERSE, "GICS Sector": "Information Technology"}).to_csv(
            os.path.join(self.tmp, "sp500_constituents.csv"), index=False)
        ups = {"PANW": 90, "CRWD": 80, "FTNT": 70, "OKTA": 60, "GEN": 99, "AKAM": 50, "FFIV": 40}
        rows = [{"date": d.strftime("%Y-%m-%d"), "ticker": t, "upside_p": u} for d in idx[250:] for t, u in ups.items()]
        pd.DataFrame(rows).to_csv(os.path.join(self.tmp, "ranking_history.csv"), index=False)

    def _run(self):
        with mock.patch.object(cyb.price_cache, "load", return_value=self.cache), \
             mock.patch.object(cyb.price_cache, "ensure_opens", return_value=None), \
             mock.patch.object(cyb.price_cache, "load_opens", return_value=None), \
             mock.patch.object(cyb.price_cache, "open_price", return_value=None), \
             mock.patch.object(cyb, "data", side_effect=lambda f: os.path.join(self.tmp, f)):
            return cyb.build_state(start=self.idx[260].strftime("%Y-%m-%d"))

    def test_rules(self):
        st = self._run()
        entry = self.idx[self.sig + 1].strftime("%Y-%m-%d")
        bought = [r["bought"][0] for r in st["rounds"]]
        # GEN ha l'upside piu' alto ma e' sotto la media a 200: escluso; poi i primi MAX_POS per upside
        self.assertEqual(bought, ["PANW", "CRWD", "FTNT", "OKTA", "AKAM"][:cyb.MAX_POS])
        self.assertTrue(all(r["entry"] == entry for r in st["rounds"]))
        # uscita all'open dopo HOLD sedute dall'ingresso
        ex = self.idx[self.sig + 1 + cyb.HOLD + 1].strftime("%Y-%m-%d")
        self.assertTrue(all(r["exit"] == ex for r in st["rounds"]))
        self.assertEqual(st["positions"], {})


if __name__ == "__main__":
    unittest.main()
