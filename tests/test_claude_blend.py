import unittest

from src.portfolio import claude_blend_portfolio as CB


def _st(rows):
    return {"history": [{"date": d, "holdings": [{"ticker": t, "price": p, "buy_price": bp} for t, p, bp in hs]}
                        for d, hs in rows]}


class MergeTest(unittest.TestCase):
    def test_union_and_single_position(self):
        a = _st([("2026-11-01", [("AAA", 10, 9)]),                 # prima della partenza: ignorata
                 ("2026-11-02", [("AAA", 11, 9)]),
                 ("2026-11-03", [("AAA", 12, 9), ("BBB", 20, 19)]),
                 ("2026-11-04", [("BBB", 21, 19)])])
        b = _st([("2026-11-02", []),
                 ("2026-11-03", [("BBB", 20, 19.5)]),               # stesso titolo: una posizione sola
                 ("2026-11-04", [("BBB", 21, 19.5), ("CCC", 5, 4)])])
        opens = {("AAA", "2026-11-02"): 10.5}
        st = CB.merge({"x": a, "y": b}, start="2026-11-02", open_px=lambda t, d: opens.get((t, d)))
        h = st["history"]
        self.assertEqual([r["date"] for r in h], ["2026-11-02", "2026-11-03", "2026-11-04"])
        # gia' tenuto alla partenza: entra all'apertura del primo giorno, non al prezzo del componente
        self.assertEqual(h[0]["holdings"][0]["buy_price"], 10.5)
        self.assertEqual([x["ticker"] for x in h[1]["holdings"]], ["AAA", "BBB"])
        bbb = next(x for x in h[1]["holdings"] if x["ticker"] == "BBB")
        self.assertEqual(bbb["buy_price"], 19)                       # il primo che lo compra
        self.assertEqual(sorted(bbb["via"]), ["x", "y"])
        self.assertEqual(sorted(st["positions"]), ["BBB", "CCC"])
        # conto: tutto investito in AAA il primo giorno, 100k / 10.5 azioni chiuse a 11
        self.assertAlmostEqual(h[0]["value"], 100000 / 10.5 * 11, places=1)
        self.assertAlmostEqual(h[-1]["cash"], 0.0, places=4)

    def test_rules_blend_mirrors_claude(self):
        # BEST 4 = i portafogli base controllati dai quattro CLAUDE, uno per uno
        self.assertEqual(len(CB.BLENDS["best4"]), len(CB.BLENDS["claudeblend"]))
        for (_, cname), (_, bname) in zip(CB.PARTS.values(), CB.RULES_PARTS.values()):
            self.assertTrue(cname.startswith(bname.replace("UPSIDE", "").strip()), (cname, bname))
        st = CB.merge({"quality": _st([("2026-11-02", [("AAA", 10, 10)])])}, start="2026-11-02")
        self.assertEqual(st["positions"]["AAA"]["via"], ["QUALITY"])


if __name__ == "__main__":
    unittest.main()
