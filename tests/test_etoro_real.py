import os
import unittest
from unittest import mock

from src.execute import etoro_real as R


class TestEtoroReal(unittest.TestCase):
    def test_body_no_leverage_and_stop(self):
        b = R.open_body(1001, 536.004, stop=625)
        self.assertEqual(b["leverage"], 1)
        self.assertEqual(b["transaction"], "buy")
        self.assertEqual(b["amount"], 536.0)
        self.assertEqual(b["stopLossRate"], 625.0)
        self.assertNotIn("symbol", b)          # la documentazione rifiuta symbol + instrumentId insieme
        self.assertNotIn("stopLossRate", R.open_body(1001, 100))

    def test_check_buy_refusals(self):
        R.check_buy(536, 1073.78)
        with self.assertRaises(R.Refused):
            R.check_buy(1100, 1073.78)        # oltre la cassa
        with self.assertRaises(R.Refused):
            R.check_buy(R.MAX_ORDER_USD + 1, None)
        with self.assertRaises(R.Refused):
            R.check_buy(0.5, 1000)
        with self.assertRaises(R.Refused):
            R.check_buy(500, 1000, stop=730, price=722)

    def test_never_on_github(self):
        with mock.patch.dict(os.environ, {"GITHUB_ACTIONS": "true"}):
            with self.assertRaises(SystemExit):
                R.buy("META", 100)

    def test_dry_run_sends_nothing(self):
        with mock.patch.dict(os.environ, {"GITHUB_ACTIONS": ""}), \
             mock.patch.object(R.demo, "instrument_id", return_value=1001), \
             mock.patch.object(R, "_call", side_effect=AssertionError("nessuna chiamata in prova a vuoto")):
            out = R.buy("META", 536, stop=625, confirm=False, day="2027-01-04")
        self.assertTrue(out["dry"])

    def test_request_id_stable(self):
        self.assertEqual(R._rid("2027-01-04", "META", "buy"), R._rid("2027-01-04", "META", "buy"))
        self.assertNotEqual(R._rid("2027-01-04", "META", "buy"), R._rid("2027-01-05", "META", "buy"))

    def test_plan_from_picks(self):
        picks = {"trades": [{"ticker": "META", "buy_date": "2027-01-04", "amount": 536},
                            {"ticker": "MSCI", "buy_date": "2027-01-04", "amount": 536},
                            {"ticker": "VLO", "buy_date": "2026-12-01", "amount": 100, "sell_date": "2027-01-04"}]}
        with mock.patch("src.portfolio.etoro_plan_portfolio.load_picks", return_value=picks), \
             mock.patch.object(R, "_ledger", return_value={"MSCI": {}, "VLO": {}}):
            out = R.plan("2027-01-04")
        self.assertEqual(out, [("buy", "META", 536.0), ("close", "VLO", None)])


if __name__ == "__main__":
    unittest.main()
