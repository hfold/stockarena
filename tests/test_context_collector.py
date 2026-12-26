"""Test del collettore di contesto: formati di data e salvataggio mensile senza doppioni (offline)."""
import os
import tempfile
import unittest

import pandas as pd

from src.collect import context_collector as cc


class TestIsoDate(unittest.TestCase):
    def test_formati(self):
        # RFC822 di Google News: la 'T' di 'GMT' non deve farlo scambiare per ISO
        self.assertEqual(cc._iso("Mon, 26 Oct 2026 10:22:43 GMT"), "2026-10-26T10:22:43Z")
        self.assertEqual(cc._iso("2026-10-26T10:22:43-04:00"), "2026-10-26T14:22:43Z")   # ISO con fuso
        self.assertEqual(cc._iso("20261026T101500Z"), "2026-10-26T10:15:00Z")            # GDELT
        self.assertEqual(cc._iso(0), "1970-01-01T00:00:00Z")                              # epoch yahoo
        self.assertIsNone(cc._iso(""))
        self.assertIsNone(cc._iso("non una data"))


class TestFresh(unittest.TestCase):
    def test_solo_notizie_recenti(self):
        rows = [{"id": "a", "published": "2026-10-25T10:00:00Z"},     # 1 giorno prima: tenuta
                {"id": "b", "published": "2026-10-18T00:00:00Z"},     # 8 giorni prima: scartata
                {"id": "c", "published": "2005-09-10T07:49:43Z"},     # home page datata anni fa: scartata
                {"id": "d", "published": None}]                       # senza data: scartata
        kept = cc._fresh(rows, "2026-10-26T12:00:00Z")
        self.assertEqual([r["id"] for r in kept], ["a"])


class TestFilings(unittest.TestCase):
    def test_finestra_ultima_giornata_di_borsa(self):
        self.assertEqual(str(cc.prev_session_start("2026-10-27").date()), "2026-10-26")   # mar -> lun
        self.assertEqual(str(cc.prev_session_start("2026-10-26").date()), "2026-10-23")   # lun -> ven
        self.assertEqual(str(cc.prev_session_start("2026-10-25").date()), "2026-10-23")   # dom -> ven

    def test_8k_rilevanti_e_risultati(self):
        rows = [{"source": "edgar", "ticker": "AAA", "published": "2026-10-26T20:01:00Z", "extra": "2.02,9.01"},
                {"source": "edgar", "ticker": "BBB", "published": "2026-10-26T10:00:00Z", "extra": "5.02"},
                {"source": "edgar", "ticker": "CCC", "published": "2026-10-26T10:00:00Z", "extra": "2.03,9.01"},  # debito: no
                {"source": "edgar", "ticker": "DDD", "published": "2026-10-22T10:00:00Z", "extra": "2.02"},       # vecchio
                {"source": "yahoo", "ticker": "EEE", "published": "2026-10-26T10:00:00Z", "extra": None}]
        self.assertEqual(cc.results_tickers(rows, "2026-10-27"), ["AAA"])
        self.assertEqual(cc.filing_tickers(rows, "2026-10-27"), ["AAA", "BBB"])


class TestAppendMonthly(unittest.TestCase):
    def _row(self, i, published):
        return {"id": i, "collected_at": "2026-11-01T00:00:00Z", "published": published, "source": "gnews",
                "category": "macro", "sector": None, "ticker": None, "title": f"t{i}", "publisher": "p",
                "url": f"u{i}", "extra": None}

    def test_mese_di_pubblicazione_e_niente_doppioni(self):
        with tempfile.TemporaryDirectory() as tmp:
            old = cc.NEWS_DIR
            cc.NEWS_DIR = tmp
            try:
                rows = [self._row("a", "2026-10-31T23:00:00Z"), self._row("b", "2026-11-01T08:00:00Z"),
                        self._row("c", None)]                     # senza data -> mese di raccolta
                self.assertEqual(cc._append_monthly(rows), (3, 3))
                self.assertEqual(sorted(os.listdir(tmp)), ["news_2026-10.csv", "news_2026-11.csv"])
                # seconda raccolta con un doppione e una notizia nuova: salva solo la nuova
                added, seen = cc._append_monthly([self._row("a", "2026-10-31T23:00:00Z"),
                                                  self._row("d", "2026-11-02T09:00:00Z")])
                self.assertEqual((added, seen), (1, 2))
                ott = pd.read_csv(os.path.join(tmp, "news_2026-10.csv"))
                nov = pd.read_csv(os.path.join(tmp, "news_2026-11.csv"))
                self.assertEqual(list(ott["id"]), ["a"])
                self.assertEqual(sorted(nov["id"]), ["b", "c", "d"])
            finally:
                cc.NEWS_DIR = old


if __name__ == "__main__":
    unittest.main()
