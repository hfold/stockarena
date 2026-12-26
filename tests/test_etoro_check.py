import unittest

from src.execute.etoro_check import site_spans, match_span, classify


def pt(d, *tks):
    return {"date": d, "holdings": [{"ticker": t, "buy_price": 10.0} for t in tks]}


class TestEtoroCheck(unittest.TestCase):
    def setUp(self):
        self.spans = site_spans([pt("2026-11-02", "A"), pt("2026-11-03", "A", "B"), pt("2026-11-04", "B"),
                                 pt("2026-12-16", "B", "A"), pt("2026-12-17", "B", "A")])

    def test_spans(self):
        self.assertEqual([(s["in"], s["out"]) for s in self.spans["A"]],
                         [("2026-11-02", "2026-11-04"), ("2026-12-16", None)])
        self.assertEqual([(s["in"], s["out"]) for s in self.spans["B"]], [("2026-11-03", None)])

    def test_match_and_classify(self):
        a = self.spans["A"]
        self.assertEqual(classify("2026-12-16", match_span(a, "2026-12-16")), "ALLINEATA")
        self.assertEqual(classify("2026-12-17", match_span(a, "2026-12-17")), "RITARDO")
        self.assertEqual(classify("2026-12-01", match_span(self.spans["B"], "2026-12-01")), "AVVIO")
        self.assertEqual(classify("2026-12-01", match_span(a, "2026-12-01")), "FUORI")   # il sito era fuori


if __name__ == "__main__":
    unittest.main()
