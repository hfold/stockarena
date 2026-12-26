import unittest

from src.portfolio.account import simulate, trade_stats


def h(date, *xs):
    return {"date": date, "holdings": [{"ticker": t, "buy_price": bp, "price": px, "shares": 1} for t, bp, px in xs]}


class TestAccount(unittest.TestCase):
    def test_quota_dinamica(self):
        opens = {("A", "d3"): 12.0, ("A", "d4"): 13.0, ("B", "d4"): 22.0}
        hist = [h("d1"),
                h("d2", ("A", 10.0, 11.0)),                       # A entra: 50% di 100k
                h("d3", ("A", 10.0, 12.0), ("B", 20.0, 21.0)),     # B entra: A riportato al 25% all'apertura
                h("d4")]                                          # escono entrambi all'apertura
        r = simulate(hist, lambda t, d: opens.get((t, d)), capital=100.0)
        rows = {x["date"]: x for x in r["rows"]}
        self.assertAlmostEqual(rows["d1"]["equity"], 100.0)
        self.assertAlmostEqual(rows["d2"]["invested"], 55.0)       # 5 azioni a 11
        self.assertAlmostEqual(rows["d2"]["equity"], 105.0)
        # d3: patrimonio all'apertura 50 + 5*12 = 110 -> 27.5 a testa
        a = next(x for x in rows["d3"]["holdings"] if x["ticker"] == "A")
        self.assertAlmostEqual(a["shares"], 27.5 / 12)
        b = next(x for x in rows["d3"]["holdings"] if x["ticker"] == "B")
        self.assertAlmostEqual(b["shares"], 27.5 / 20)
        fin = rows["d4"]["equity"]
        self.assertEqual(rows["d4"]["invested"], 0)
        self.assertAlmostEqual(sum(t["pnl"] for t in r["trades"]), fin - 100.0)
        self.assertAlmostEqual(rows["d4"]["realized"], fin - 100.0)
        self.assertEqual([t["out"] for t in r["trades"]], ["d4", "d4"])

    def test_aperta_e_statistiche(self):
        r = simulate([h("d1", ("A", 10.0, 9.0))], lambda t, d: None, capital=100.0)
        self.assertEqual(r["trades"], [{"ticker": "A", "in": "d1", "out": None, "pnl": -5.0}])
        s = trade_stats([{"ret": 10.0, "bret": 2.0}, {"ret": -4.0, "bret": -1.0, "open": True}, {"ret": None}])
        self.assertEqual(s, {"n": 2, "open": 1, "avg": 3.0, "bench": 0.5, "extra": 2.5, "win": 50, "beat": 50})


if __name__ == "__main__":
    unittest.main()
