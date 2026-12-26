"""LONG TERM 10 e ALL: candidati, tenuta al ribilancio, calendario mensile e storico dei verdetti."""
import os
import tempfile
import unittest

import pandas as pd

from src.portfolio import longterm_portfolio as LT
from src.rank import stock_criteria as SC


def sig(rows):
    return pd.DataFrame(rows, columns=["ticker", "verdict", "diff", "quality_p"])


class TestLongTerm(unittest.TestCase):
    def test_candidati_closer_look_quality_e_sconto(self):
        s = sig([("A", "closer look", -0.2, 80), ("B", "closer look", -0.5, 75), ("C", "closer look", -0.9, 40),
                 ("D", "wait", -0.8, 90), ("E", "closer look", 0.0, 70), ("F", "possible trap", -0.7, 99)])
        self.assertEqual(LT.ordered(s), ["B", "A", "E"])

    def test_al_ribilancio_resta_chi_e_ancora_closer_look(self):
        rows = [(f"T{i:02d}", "closer look", -0.5 + i / 100, 90) for i in range(12)]
        s = sig(rows)
        held = LT.pick(s, [])
        self.assertEqual(held, [f"T{i:02d}" for i in range(10)])
        s2 = s.copy()
        s2.loc[s2.ticker == "T00", "verdict"] = "wait"          # diventato caro: esce
        s2.loc[s2.ticker == "T01", "quality_p"] = 10            # quality sotto soglia ma ancora closer look: resta
        s2.loc[s2.ticker == "T11", "diff"] = -0.99              # nuovo piu' scontato: entra nel posto libero
        after = LT.pick(s2, held)
        self.assertNotIn("T00", after)
        self.assertIn("T01", after)
        self.assertEqual(after[-1], "T11")
        self.assertEqual(len(after), LT.TOP_N)

    def test_titolo_senza_verdetto_esce(self):
        s = sig([("A", "closer look", -0.2, 80)])
        self.assertEqual(LT.pick(s, ["GONE", "A"]), ["A"])

    def test_all_prende_tutti_i_closer_look(self):
        s = sig([("A", "closer look", -0.2, 80), ("C", "closer look", -0.9, 40), ("D", "wait", -0.8, 90),
                 ("E", "closer look", 0.0, None)])
        self.assertEqual(LT.ordered(s, "longterm_all"), ["C", "A", "E"])
        rows = [(f"T{i:02d}", "closer look", -0.5 + i / 100, 10) for i in range(15)]
        self.assertEqual(len(LT.pick(sig(rows), [], "longterm_all")), 15)
        s2 = sig(rows[1:] + [("T00", "possible trap", -0.5, 10)])
        after = LT.pick(s2, [r[0] for r in rows], "longterm_all")
        self.assertNotIn("T00", after)
        self.assertEqual(len(after), 14)

    def test_ribilanci_partenza_e_ogni_mese(self):
        sessions = pd.bdate_range("2026-12-10", "2027-03-10")
        r = LT.rebalance_days(sessions, ["2026-12-11", "2026-12-31", "2027-01-29", "2027-02-26"])
        days = [(sessions[i].strftime("%Y-%m-%d"), s) for i, s in r]
        self.assertEqual(days, [("2026-12-14", "2026-12-11"), ("2027-01-01", "2026-12-31"),
                                ("2027-02-01", "2027-01-29"), ("2027-03-01", "2027-02-26")])

    def test_senza_segnale_la_partenza_aspetta(self):
        sessions = pd.bdate_range("2026-12-14", "2026-12-20")
        r = LT.rebalance_days(sessions, ["2026-12-15"])
        self.assertEqual([sessions[i].strftime("%Y-%m-%d") for i, _ in r], ["2026-12-16"])


class TestVerdictHistory(unittest.TestCase):
    def test_stessa_seduta_sostituita(self):
        res = lambda v: {"quality": {"v": "good"}, "price": {"v": "cheap", "diff": -0.4}, "verdict": v}
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "h", "v.csv")
            SC.record_verdicts({"A": res("closer look"), "B": res("wait")}, "2026-12-11", p)
            SC.record_verdicts({"A": res("closer look")}, "2026-12-14", p)
            SC.record_verdicts({"A": res("exclude")}, "2026-12-14", p)
            h = pd.read_csv(p)
            self.assertEqual(len(h), 3)
            self.assertEqual(h[h.date == "2026-12-14"].verdict.tolist(), ["exclude"])


if __name__ == "__main__":
    unittest.main()
