"""Piano ETORO (etoro_plan_portfolio, 26/12): i 3 migliori di MOMENTUM PULLBACK da 1/6, SECTOR REBOUND max 3 da 1/3,
$1 per ordine, niente acquisti in ritardo alla partenza."""
import unittest

from src.portfolio import etoro_plan_portfolio as EP


def _h(d, tks, px=10.0, bp=None):
    return {"date": d, "bench": 100.0, "bench_ticker": "SPY",
            "holdings": [{"ticker": t, "price": px, "buy_price": (bp or {}).get(t, px)} for t in tks]}


class TestEtoroPlan(unittest.TestCase):
    def setUp(self):
        days = ["2027-01-01", "2027-01-04", "2027-01-05", "2027-01-06"]
        mp_bought = ["A", "B", "C", "D"]
        self.mp = {"rounds": [{"signal": "2026-12-31", "entry": "2027-01-04", "candidates": mp_bought + ["E"], "bought": mp_bought}],
                   "history": [_h(days[0], ["Z"]), _h(days[1], ["Z"] + mp_bought), _h(days[2], ["Z"] + mp_bought),
                               _h(days[3], ["Z", "A", "B", "C"])]}
        sr = ["P", "Q", "R", "S"]
        self.sr = {"rounds": [{"signal": "2027-01-01", "entry": "2027-01-05", "bought": sr}],
                   "history": [_h(days[0], ["OLD"]), _h(days[1], ["OLD"]), _h(days[2], ["OLD"] + sr), _h(days[3], ["OLD"] + sr)]}
        self.vq = {"2026-12-31": {"A": 150, "B": 120, "C": 190, "D": 180}}

    def test_rules(self):
        st = EP.simulate({"mp": self.mp, "sr": self.sr}, lambda t, d: None, start="2027-01-04", vq=self.vq)
        pos = st["positions"]
        # MOMENTUM PULLBACK: i 3 migliori per value+qualita' (C, D, A), non B; Z era gia' tenuto prima: non si compra
        self.assertEqual(sorted(t for t in pos if pos[t]["via"] == ["MOMENTUM PULLBACK CLAUDE"]), ["A", "C"])   # D venduto il 6/1
        self.assertNotIn("Z", pos)
        # SECTOR REBOUND: al massimo 3 posizioni, nell'ordine del giro (P, Q, R; S saltato); OLD gia' aperto: non si compra
        self.assertEqual(sorted(t for t in pos if pos[t]["via"] == ["SECTOR REBOUND CLAUDE"]), ["P", "Q", "R"])
        rows = {r["date"]: r for r in st["account"]["rows"]}
        first = {h["ticker"]: h for h in rows["2027-01-04"]["holdings"]}
        self.assertAlmostEqual(first["C"]["shares"] * 10.0, 1000 / 6 - EP.FEE, places=6)     # 1/6 del conto, meno $1
        p = {h["ticker"]: h for h in rows["2027-01-05"]["holdings"]}["P"]
        self.assertAlmostEqual(p["shares"] * 10.0, 1000 / 3 - EP.FEE, places=6)                # 1/3 del conto, meno $1
        # 3 + 3 acquisti e 1 vendita = 7 ordini da $1, prezzi fermi: il conto perde $7
        self.assertAlmostEqual(rows["2027-01-06"]["equity"], EP.CAPITAL - 7 * EP.FEE, places=6)
        self.assertEqual(pos["A"]["amount"], round((1000 - 2 * EP.FEE) / 6, 2))     # terzo acquisto: conto gia meno 2 commissioni


if __name__ == "__main__":
    unittest.main()
