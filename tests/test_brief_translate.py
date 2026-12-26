"""Sintesi del giorno in italiano (18/12/2026): testi raccolti per percorso, voce tenuta solo con gli stessi numeri."""
import unittest
from unittest import mock

from src.brief import brief_translate as bt


class TestTraduzione(unittest.TestCase):
    B = {"headline": "Tech rally, SMH up 8.3%", "moved": [{"lead": "Oil", "text": "XLE +2.6% on Iran"}],
         "phase": {"label": "Pullback", "lines": ["SPY -7.7% from its 12M high"]}, "risk_rows": [{"name": "VIX", "value": 20}],
         "big_moves": {"own_up": [{"ticker": "JBL"}]}}

    def test_percorsi(self):
        src = bt.collect(self.B)
        self.assertEqual(set(src), {"headline", "moved.0.lead", "moved.0.text", "phase.label", "phase.lines.0", "risk_rows.0.name"})

    def test_numeri_diversi_restano_in_inglese(self):
        src = {"a": "SMH up 8.3%", "b": "XLE +2.6%", "c": "SPY -7.7% from its 12M high"}
        keep, bad = bt.check(src, {"a": "SMH +8.3%", "b": "XLE +2.8%", "c": "SPY -7.7% dal massimo a 12M"})
        self.assertEqual(set(keep), {"a", "c"})
        self.assertEqual(bad, ["b"])

    def test_decimali_con_la_virgola(self):
        """19/12: il modello aveva scritto 1,6% invece di 1.6%: testi scartati. Ora si riportano al punto."""
        src = {"headline": "QQQ up 1.6% as XLC surges 2.6%", "a": "Revenue of 1,000 million, up 3.5%"}
        keep, bad = bt.check(src, {"headline": "QQQ +1,6% e XLC +2,6%", "a": "Ricavi di 1,000 milioni, +3,5%"})
        self.assertEqual(keep["headline"], "QQQ +1.6% e XLC +2.6%")
        self.assertEqual(bad, ["a"])               # migliaia con la virgola + decimale: non torna, resta in inglese
        keep, bad = bt.check({"x": "rose 2.4%"}, {"x": "salito del 4,2%"})
        self.assertEqual(bad, ["x"])                # numero davvero diverso: scartato come prima

    def test_modello_assente(self):
        with mock.patch.object(bt.llm, "chat_json", return_value=None):
            self.assertEqual(bt.translate(self.B), {})


if __name__ == "__main__":
    unittest.main()
