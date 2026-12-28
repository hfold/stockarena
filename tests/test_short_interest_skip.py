"""Short interest FINRA: si scaricano i ~500 titoli solo quando FINRA ha pubblicato una data nuova (27/12)."""
import os
import tempfile
import unittest
from unittest import mock

import pandas as pd

from src.collect import short_interest as si


class ShortInterestSkip(unittest.TestCase):
    def _hist(self, d):
        p = os.path.join(d, "si.csv")
        pd.DataFrame({"ticker": ["AAPL"], "date": ["2026-12-15"], "short_qty": [1], "days_to_cover": [1.0],
                      "change_pct": [0.0]}).to_csv(p, index=False)
        return p

    def test_niente_di_nuovo_non_scarica(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(si, "OUT", self._hist(d)), \
                mock.patch.object(si, "_post", return_value=b"") as post, \
                mock.patch.object(si, "fetch_ticker") as ft:
            si.main(since="2026-10-28")
        self.assertEqual(post.call_count, 1)
        ft.assert_not_called()
        self.assertIn('"GTE", "fieldName": "settlementDate", "fieldValue": "2026-12-16"',
                      str(post.call_args).replace("'", '"'))

    def test_data_nuova_scarica_tutto(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(si, "OUT", self._hist(d)), \
                mock.patch.object(si, "_post", return_value=b'"settlementDate","symbolCode"\n"2026-12-31","AAPL"'), \
                mock.patch.object(si, "fetch_ticker", return_value=[]) as ft, \
                mock.patch.object(si.pd, "read_csv", wraps=pd.read_csv):
            with mock.patch.object(si, "CONSTITUENTS", os.path.join(d, "c.csv")):
                pd.DataFrame({"Symbol": ["AAPL", "BRK.B"]}).to_csv(si.CONSTITUENTS, index=False)
                si.main(since="2026-10-28")
        self.assertEqual(sorted(c.args[0] for c in ft.call_args_list), ["AAPL", "BRK-B"])

    def test_richiesta_fallita_scarica_tutto(self):
        with mock.patch.object(si, "_post", side_effect=TimeoutError()):
            self.assertTrue(si.new_date_published("2026-12-15"))


if __name__ == "__main__":
    unittest.main()
