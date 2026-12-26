"""Giornate con 8-K senza voto (release_score.incomplete_days): il giro le rifa' invece di lasciarle bucate."""
import unittest

import pandas as pd

from src.brief import release_score as rs


def fake_window(d):
    w = {"2026-11-21": ["A", "B"], "2026-12-08": ["LOW", "SYF", "TMUS", "X"], "2026-12-09": ["GPC"],
         "2026-12-05": []}
    if d == "bad":
        raise OSError("archivio non leggibile")
    return pd.DataFrame({"ticker": w.get(d, [])})


HIST = pd.DataFrame({"day": ["2026-12-08", "2026-12-09"], "ticker": ["X", "GPC"]})


class ReleaseGapsTest(unittest.TestCase):
    def test_day_never_scored_is_a_gap(self):
        self.assertEqual(rs.incomplete_days(["2026-11-21"], HIST, fake_window), ["2026-11-21"])

    def test_partially_scored_day_is_a_gap(self):
        self.assertEqual(rs.incomplete_days(["2026-12-08"], HIST, fake_window), ["2026-12-08"])

    def test_complete_and_empty_days_are_not(self):
        self.assertEqual(rs.incomplete_days(["2026-12-09", "2026-12-05"], HIST, fake_window), [])

    def test_unreadable_window_is_skipped_not_fatal(self):
        self.assertEqual(rs.incomplete_days(["bad", "2026-11-21"], HIST, fake_window), ["2026-11-21"])

    def test_window_after_the_previous_page(self):
        """21/12: la pagina del lunedi' (stessa seduta del sabato) prende solo gli 8-K del weekend, non quelli del
        venerdi' gia' votati per la pagina del sabato."""
        pages = ["2026-12-18", "2026-12-19", "2026-12-21"]
        self.assertEqual(rs.window_start("2026-12-21", pages), "2026-12-19")
        self.assertEqual(rs.window_start("2026-12-19", pages), "2026-12-18")
        self.assertEqual(rs.window_start("2026-12-22", pages), "2026-12-21")
        # senza la pagina del lunedi' (vecchio archivio): martedi' dal lunedi', come prima
        self.assertEqual(rs.window_start("2026-12-22", ["2026-12-19"]), "2026-12-21")
        self.assertEqual(rs.window_start("2026-12-21", []), "2026-12-18")

    def test_empty_history(self):
        self.assertEqual(rs.incomplete_days(["2026-12-09"], pd.DataFrame(), fake_window), ["2026-12-09"])


if __name__ == "__main__":
    unittest.main()
