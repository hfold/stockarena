"""Date dei risultati (29/12/2026): una "prossima" data superata e' sempre da riscaricare (is_stale guarda il contenuto,
non la data del file) e update() riscarica solo quei titoli, lasciando gli altri come sono."""
import os
import tempfile
import unittest

import pandas as pd

from src.collect import earnings


class TestEarningsStale(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.old = (earnings.CACHE, earnings._fetch, earnings.refresh, earnings._save)
        earnings.CACHE = os.path.join(self.dir, "earnings_dates.csv")
        earnings._save = lambda df: df.to_csv(earnings.CACHE, index=False)   # niente registro storico nei test
        self.fetched, self.full = [], []

    def tearDown(self):
        earnings.CACHE, earnings._fetch, earnings.refresh, earnings._save = self.old

    def _write(self, nxt):
        rows = [{"ticker": f"T{i}", "date": d, "kind": "next"} for i, d in enumerate(nxt)]
        rows += [{"ticker": f"T{i}", "date": "2026-07-01", "kind": "past"} for i in range(len(nxt))]
        pd.DataFrame(rows).to_csv(earnings.CACHE, index=False)

    def _fake_fetch(self, answer=True):
        def f(tk):
            self.fetched.append(tk)
            return [{"ticker": tk, "date": "2026-10-28", "kind": "past"},
                    {"ticker": tk, "date": "2027-01-27", "kind": "next"}] if answer else []
        earnings._fetch = f
        earnings.refresh = lambda verbose=True: self.full.append(1) or 1

    # ── is_stale ──
    def test_missing_file(self):
        self.assertTrue(earnings.is_stale(today="2026-12-29"))

    def test_future_dates_fresh(self):
        self._write(["2027-01-20"] * 50)
        self.assertFalse(earnings.is_stale(today="2026-12-29"))

    def test_one_passed_is_stale(self):
        self._write(["2026-12-20"] + ["2027-01-20"] * 40)
        self.assertTrue(earnings.is_stale(today="2026-12-29"))

    def test_reporting_today_not_passed(self):
        self._write(["2026-12-29"] * 3)
        self.assertFalse(earnings.is_stale(today="2026-12-29"))

    def test_fresh_file_with_old_content_is_stale(self):
        # file appena scritto (come in un clone nuovo su GitHub) ma con date superate
        self._write(["2026-11-05"] * 20)
        os.utime(earnings.CACHE, None)
        self.assertTrue(earnings.is_stale(today="2026-12-29"))

    # ── update ──
    def test_update_only_passed(self):
        self._write(["2026-10-28", "2027-01-20", "2026-12-01"])
        self._fake_fetch()
        self.assertEqual(earnings.update(today="2026-12-29", verbose=False), 2)
        self.assertEqual(sorted(self.fetched), ["T0", "T2"])
        d = pd.read_csv(earnings.CACHE)
        nx = d[d["kind"] == "next"].set_index("ticker")["date"]
        self.assertEqual(nx.to_dict(), {"T0": "2027-01-27", "T1": "2027-01-20", "T2": "2027-01-27"})
        # le passate degli altri titoli restano
        self.assertIn("2026-07-01", d.loc[d["ticker"] == "T1", "date"].tolist())
        self.assertFalse(self.full)

    def test_update_nothing_to_do(self):
        self._write(["2027-01-20"] * 5)
        self._fake_fetch()
        self.assertEqual(earnings.update(today="2026-12-29", verbose=False), 0)
        self.assertEqual(self.fetched, [])

    def test_update_no_answer_keeps_rows_and_retries(self):
        self._write(["2026-10-28", "2027-01-20"])
        self._fake_fetch(answer=False)
        earnings.update(today="2026-12-29", verbose=False)
        d = pd.read_csv(earnings.CACHE)
        self.assertEqual(len(d), 4)
        self.assertEqual(earnings.passed_next(today="2026-12-29"), ["T0"])

    def test_update_ticker_without_next_is_retried(self):
        self._write(["2027-01-20"])
        pd.concat([pd.read_csv(earnings.CACHE),
                   pd.DataFrame([{"ticker": "NEW", "date": "2026-11-01", "kind": "past"}])]).to_csv(earnings.CACHE, index=False)
        self.assertEqual(earnings.passed_next(today="2026-12-29"), ["NEW"])

    def test_update_full_when_many_passed(self):
        self._write(["2026-10-28"] * (earnings.FULL_REFRESH_PASSED + 1))
        self._fake_fetch()
        earnings.update(today="2026-12-29", verbose=False)
        self.assertEqual(self.full, [1])
        self.assertEqual(self.fetched, [])

    def test_update_full_when_missing(self):
        self._fake_fetch()
        earnings.update(today="2026-12-29", verbose=False)
        self.assertEqual(self.full, [1])


if __name__ == "__main__":
    unittest.main()
