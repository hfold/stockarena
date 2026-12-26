"""Finestra dei titoli del brief: dalla chiusura della seduta prima alle 06:00 New York della seduta dopo.
Il giro in ritardo del 10/12 (15:49 UTC, seduta del 9) usava il CPI del 10 come causa della seduta del 9."""
import unittest

import pandas as pd

from src.brief import brief_facts as bf

IDX = pd.to_datetime(["2026-12-04", "2026-12-07", "2026-12-08", "2026-12-09"])
E = pd.DataFrame({"SPY": [1.0, 1.0, 1.0, 1.0]}, index=IDX)


def item(title, published):
    return {"title": title, "published": published, "category": "markets", "source": "yahoo"}


class HeadlineWindowTest(unittest.TestCase):
    def test_cutoff_is_next_session_6am_new_york(self):
        self.assertEqual(bf.headline_cutoff("2026-12-09"), pd.Timestamp("2026-12-10 11:00", tz="UTC"))

    def test_friday_cutoff_is_monday(self):
        self.assertEqual(bf.headline_cutoff("2026-12-04"), pd.Timestamp("2026-12-07 11:00", tz="UTC"))

    def test_next_session_news_excluded(self):
        news = [item("Fed hikes rates, stocks slip", "2026-12-09T19:30:00Z"),
                item("Stock futures fall overnight after Fed hike", "2026-12-10T03:00:00Z"),
                item("Stocks fall as CPI fuels bets on more Fed hikes", "2026-12-10T14:00:00Z")]
        titles = [h["title"] for h in bf.market_headlines(news, "2026-12-09", e=E)]
        self.assertIn("Fed hikes rates, stocks slip", titles)
        self.assertIn("Stock futures fall overnight after Fed hike", titles)
        self.assertNotIn("Stocks fall as CPI fuels bets on more Fed hikes", titles)

    def test_explicit_until_overrides(self):
        news = [item("Stocks fall as CPI fuels bets on more Fed hikes", "2026-12-10T14:00:00Z")]
        out = bf.market_headlines(news, "2026-12-09", e=E, until="2026-12-11T00:00:00Z")
        self.assertEqual(len(out), 1)


if __name__ == "__main__":
    unittest.main()
