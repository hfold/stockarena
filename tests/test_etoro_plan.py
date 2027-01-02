"""Piano ETORO (30/12/2026): il conto e' il registro delle scelte (data/etoro_picks.json): acquisto e vendita
all'apertura delle date indicate, valutazione alla chiusura, $1 per ordine."""
import unittest

import pandas as pd

from src.portfolio import etoro_plan_portfolio as EP


class TestEtoroPlan(unittest.TestCase):
    def setUp(self):
        idx = pd.to_datetime(["2027-01-04", "2027-01-05", "2027-01-06", "2027-01-07"])
        self.cache = pd.DataFrame({"AAA": [10.0, 11.0, 12.0, 12.0], "BBB": [20.0, 20.0, 18.0, 18.0],
                                   "SPY": [100.0, 101.0, 102.0, 103.0]}, index=idx)
        self.opens = {("AAA", "2027-01-04"): 10.0, ("AAA", "2027-01-06"): 12.0, ("BBB", "2027-01-05"): 20.0}

    def _sim(self, trades, capital=1000):
        return EP.simulate({"capital": capital, "trades": trades}, self.cache, lambda t, d: self.opens.get((t, d)))

    def test_buy_hold_sell(self):
        st = self._sim([{"ticker": "AAA", "source": "quality", "buy_date": "2027-01-04", "amount": 501, "sell_date": "2027-01-06"},
                        {"ticker": "BBB", "source": "contrarian_aggr", "buy_date": "2027-01-05", "amount": 201}])
        A = st["account"]
        # AAA: 500 euro di azioni a 10 (50 azioni), vendute a 12 -> 600 - 1 di commissione; BBB: 10 azioni a 20, chiusura 18
        self.assertAlmostEqual(A["rows"][-1]["cash"], 1000 - 501 + 599 - 201, places=6)
        self.assertEqual(sorted(st["positions"]), ["BBB"])
        self.assertEqual(st["positions"]["BBB"]["via"], ["MOMENTUM PULLBACK"])
        self.assertAlmostEqual(A["rows"][-1]["equity"], 1000 - 501 + 599 - 201 + 10 * 18, places=6)
        closed = [t for t in A["trades"] if t["out"]]
        self.assertEqual(len(closed), 1)
        self.assertAlmostEqual(closed[0]["pnl"], 50 * 2 - 2, places=6)

    def test_amount_capped_by_cash(self):
        st = self._sim([{"ticker": "AAA", "buy_date": "2027-01-04", "amount": 5000}], capital=1000)
        self.assertAlmostEqual(st["positions"]["AAA"]["shares"], 999 / 10.0, places=6)

    def test_waiting_picks_not_bought(self):
        # in attesa (02/01/2027): decise ma non comprate, il conto resta in cassa
        st = EP.simulate({"capital": 1000, "trades": [], "waiting": [{"ticker": "AAA", "amount": 500, "entry_it": "x"}]},
                         self.cache, lambda t, d: self.opens.get((t, d)))
        self.assertEqual(st["positions"], {})
        self.assertEqual(st["history"][-1]["value"], 1000)

    def test_empty_register(self):
        st = self._sim([])
        self.assertEqual(st["positions"], {})
        self.assertEqual(st["history"][-1]["value"], 1000)


if __name__ == "__main__":
    unittest.main()
