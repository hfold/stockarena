"""Riserva sull'indice trimestrale EDGAR quando manca il giornaliero (src/collect/edgar_index.py)."""
import datetime
import unittest

from src.collect import edgar_index as ei

FULL = """Description:           Master Index of EDGAR Dissemination Feed by Form Type
Last Data Received:    December 9, 2026
Comments:              webmaster@sec.gov

Form Type   Company Name                                                  CIK         Date Filed  File Name
---------------------------------------------------------------------------------------------------------------------------------------------
4                ACME CORP                                                     1234        2026-12-07  edgar/data/1234/0001234-26-000001.txt
8-K              ACME CORP                                                     1234        2026-12-08  edgar/data/1234/0001234-26-000002.txt
4                OTHER INC                                                     99          2026-12-08  edgar/data/99/0000099-26-000003.txt
"""


class EdgarIndexTest(unittest.TestCase):
    def setUp(self):
        ei._cache.clear()
        self.calls = []

    def get(self, url):
        self.calls.append(url)
        if "daily-index" in url:
            raise OSError("403")
        return FULL.encode("latin1")

    def test_fallback_rows_in_daily_format(self):
        txt = ei.day_index(datetime.date(2026, 12, 8), self.get)
        lines = txt.splitlines()
        self.assertEqual(len(lines), 2)
        self.assertIn(" 20261208 ", lines[0])
        self.assertTrue(lines[0].startswith("8-K"))

    def test_covered_day_without_rows_is_empty_not_none(self):
        self.assertEqual(ei.day_index(datetime.date(2026, 12, 9), self.get), "")

    def test_day_after_last_received_is_none(self):
        self.assertIsNone(ei.day_index(datetime.date(2026, 12, 10), self.get))

    def test_quarterly_downloaded_once(self):
        ei.day_index(datetime.date(2026, 12, 7), self.get)
        ei.day_index(datetime.date(2026, 12, 8), self.get)
        self.assertEqual(sum("full-index" in u for u in self.calls), 1)

    def test_daily_wins_when_present(self):
        txt = ei.day_index(datetime.date(2026, 12, 4), lambda u: b"DAILY")
        self.assertEqual(txt, "DAILY")


if __name__ == "__main__":
    unittest.main()
