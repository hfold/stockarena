import json
import os
import tempfile
import unittest

import pandas as pd

from src.rank import criteria_checks as CC


class TestCriteriaChecks(unittest.TestCase):
    def test_debt_unread(self):
        diag = {"YUM": {"int": 500e6, "debt": 0.0, "debt_prev": 0.0, "fin": False},     # il caso del 17/12
                "SNDK": {"int": 73e6, "debt": 0.0, "debt_prev": 2e9, "fin": False},     # debito ripagato davvero
                "JPM": {"int": 6e9, "debt": 0.0, "debt_prev": 0.0, "fin": True},        # banca: non conta
                "TINY": {"int": 10e6, "debt": 0.0, "debt_prev": 0.0, "fin": False},     # interessi trascurabili
                "KO": {"int": 900e6, "debt": 40e9, "debt_prev": 38e9, "fin": False}}
        self.assertEqual(CC.debt_unread(diag), [{"t": "YUM", "int": 500}])

    def test_cash_misplaced(self):
        diag = {"FLEX": {"fin": False, "cash_inv": [2017, 2018, 2019, 2020]},   # crediti ceduti con una voce sua
                "NFLX": {"fin": False, "cash_inv": []},                         # spendeva davvero (investimenti in uscita)
                "ONE": {"fin": False, "cash_inv": [2020]},                      # un anno solo: non basta
                "JPM": {"fin": True, "cash_inv": [2019, 2020, 2021]}}           # banca: la cassa segue i prestiti
        self.assertEqual(CC.cash_misplaced(diag), [{"t": "FLEX", "years": [2017, 2018, 2019, 2020]}])

    def test_short_history(self):
        today = pd.Timestamp("2026-12-17")
        added = {"BLK": "2011-04-04", "GEV": "2024-04-02", "OLD": "1957-03-04"}
        out = CC.short_history({"BLK": 4, "GEV": 2, "OLD": 10}, added, today)
        self.assertEqual(out, [{"t": "BLK", "added": "2011-04-04", "years": 4}])     # GEV e' nuova: giusto che manchi

    def test_message_always_sent(self):
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "cc.json")
            ok = CC.run({}, {}, "2026-12-17", pd.Timestamp("2026-12-17"), p)
            self.assertTrue(ok["ok"])
            self.assertIn("No problems", ok["text"])
            bad = CC.run({"YUM": {"int": 500e6, "debt": 0.0, "debt_prev": 0.0, "fin": False}}, {}, "2026-12-17",
                         pd.Timestamp("2026-12-17"), p)
            self.assertFalse(bad["ok"])
            self.assertIn("DEBT NOT READ", bad["text"])
            self.assertIn("YUM", bad["text"])
            with open(p, encoding="utf-8") as f:
                self.assertEqual(json.load(f)["debt_unread"][0]["t"], "YUM")


if __name__ == "__main__":
    unittest.main()
