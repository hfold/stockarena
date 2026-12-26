import unittest

from src.export.export_releases import _patterns


class TestNomeNelTitolo(unittest.TestCase):
    def test_nome_ticker_e_parole_generiche(self):
        p = _patterns("ALB", "Albemarle Corporation")
        self.assertTrue(p.search("Albemarle to Keep Kemerton Lithium Plant Idled"))
        self.assertTrue(p.search("Why Is ALB Down 12.8%?"))
        self.assertFalse(p.search("5 Oversold Dividend Stocks To Buy for 2027"))
        a = _patterns("AXP", "American Express")
        self.assertTrue(a.search("American Express vs. Mastercard"))
        self.assertFalse(a.search("American Airlines cuts its outlook"))   # "American" da solo non basta

    def test_trattino_e_ticker_corti(self):
        self.assertTrue(_patterns("BF-B", "Brown–Forman").search("Why Brown Forman Stock Matters Now"))
        v = _patterns("V", "Visa Inc.")
        self.assertTrue(v.search("How Investors Are Reacting To Visa (V) AI Payments"))
        self.assertFalse(_patterns("ALL", "Allstate").search("Stocks rise across all sectors"))


if __name__ == "__main__":
    unittest.main()
