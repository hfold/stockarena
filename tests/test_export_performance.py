"""Vista PERFORMANCE della pagina STOCKS: indicatori da una serie di prezzi, classi e pagine degli ETF."""
import os
import re
import unittest

import numpy as np
import pandas as pd

from src.export import export_performance as EP
from src.portfolio import sector_etf_portfolio as SE
from src.paths import WEB_DIR


class TestMetrics(unittest.TestCase):
    def test_rendimenti_e_rischio(self):
        idx = pd.bdate_range("2023-01-02", periods=800)
        p = pd.Series(100 * 1.001 ** np.arange(800), index=idx)
        m = EP.metrics(p, spy_r1y=0.10)
        self.assertAlmostEqual(m["r1d"], 0.001, places=4)
        self.assertAlmostEqual(m["r1y"], 1.001 ** 252 - 1, places=3)
        self.assertAlmostEqual(m["vs_spy"], m["r1y"] - 0.10, places=4)
        self.assertEqual(m["mdd"], 0.0)                  # sempre in salita: nessuna perdita dal massimo
        self.assertEqual(m["from_high"], 0.0)
        self.assertGreater(m["ma200"], 0)
        self.assertEqual(m["rsi"], 100.0)
        self.assertIsNotNone(m["ytd"])

    def test_storia_corta(self):
        p = pd.Series([10.0, 11.0, 12.0], index=pd.bdate_range("2026-12-01", periods=3))
        m = EP.metrics(p)
        self.assertAlmostEqual(m["r1d"], 12 / 11 - 1, places=4)
        self.assertIsNone(m["r1y"]); self.assertIsNone(m["vol"]); self.assertIsNone(m["ma200"]); self.assertIsNone(m["vs_spy"])


class TestEtf(unittest.TestCase):
    def test_ogni_etf_ha_una_classe(self):
        self.assertEqual(set(SE.OTHER_ETF_LABEL), set(SE.ETF_CLASS))
        self.assertTrue(set(SE.ETF_CLASS.values()) <= set(EP.CLASSES))

    def test_ogni_etf_ha_una_pagina(self):
        """Il clic su un ETF in STOCKS apre stock.html, che lo manda alla vista ETF di REGIME: deve essere in ETF_PAGES."""
        html = open(os.path.join(WEB_DIR, "stock.html"), encoding="utf-8").read()
        pages = set(re.findall(r'"([A-Z]+)"', re.search(r"ETF_PAGES=new Set\(\[(.*?)\]\)", html).group(1)))
        self.assertTrue(set(EP.etf_info()) <= pages, set(EP.etf_info()) - pages)


if __name__ == "__main__":
    unittest.main()
