"""Test del news score senza rete: la risposta del modello viene ripulita (score fuori scala, ticker estranei)."""
import unittest
from unittest import mock

from src.brief import news_score as ns


class TestScoreBatch(unittest.TestCase):
    def test_pulizia_risposta(self):
        snap = {"day": "2026-10-27", "roles": {"AAA": {"held": ["core"]}, "BBB": {"reported": True}},
                "news": [{"ticker": "AAA", "title": "AAA wins big contract", "published": "2026-10-26T10:00:00Z",
                          "source": "yahoo", "publisher": "Reuters"}]}
        fake = {"scores": [{"ticker": "aaa", "score": 2, "key_event": "contract", "reason": "positive"},
                           {"ticker": "BBB", "score": 7, "key_event": "x", "reason": "y"},       # fuori scala
                           {"ticker": "ZZZ", "score": 1, "key_event": "x", "reason": "y"}]}      # non richiesto
        with mock.patch.object(ns.llm, "chat_json", return_value=fake):
            got = ns._score_batch(snap, ["AAA", "BBB"], {"AAA": "Aaa Inc"}, "small")
        self.assertEqual(got["AAA"]["score"], 2)
        self.assertIsNone(got["BBB"]["score"])
        self.assertNotIn("ZZZ", got)

    def test_8k_sempre_incluso_fuori_dal_tetto(self):
        news = [{"ticker": "EQT", "title": f"EQT news {i}", "published": f"2026-10-26T1{i}:00:00Z",
                 "source": "yahoo"} for i in range(10)]
        news.append({"ticker": "EQT", "title": "8-K - EQT Corp (0000033213) (Filer)",
                     "published": "2026-10-26T08:00:00Z", "source": "edgar"})
        got = ns._ticker_news({"day": "2026-10-27", "news": news}, "EQT")
        self.assertEqual(got[0]["source"], "edgar")
        self.assertEqual(len(got), ns.MAX_HEADLINES + 1)

    def test_risposta_non_valida(self):
        with mock.patch.object(ns.llm, "chat_json", return_value=None):
            self.assertIsNone(ns._score_batch({"day": "2026-10-27", "roles": {}, "news": []}, ["AAA"], {}, "small"))

    def test_notizie_vecchie_escluse(self):
        # martedi' 27: valgono le notizie pubblicate da lunedi' 26; quella del 20, raccolta oggi, no
        news = [{"ticker": "JNJ", "title": "JNJ old piece", "published": "2026-10-20T13:00:00Z", "source": "yahoo"},
                {"ticker": "JNJ", "title": "JNJ new piece", "published": "2026-10-26T13:00:00Z", "source": "yahoo"}]
        got = [n["title"] for n in ns._ticker_news({"day": "2026-10-27", "news": news}, "JNJ")]
        self.assertEqual(got, ["JNJ new piece"])
        # lunedi' 26: valgono da venerdi' 23 (weekend compreso)
        self.assertEqual(str(ns.cc.prev_session_start("2026-10-26").date()), "2026-10-23")


class TestAspects(unittest.TestCase):
    """Metodo a aspetti (29/10): aggregazione per aspetto e regola di ingresso dei portafogli AI."""
    def test_fatto_ripetuto_conta_una_volta(self):
        # FFIV 28/10: beat in tre notizie, titolo in calo in due -> utili +1, ricavi +1, titolo -1
        grid = [{"id": 1}, {"id": 2, "revenue": 1, "stock_reaction": -1},
                {"id": 3, "earnings": 1, "revenue": 1, "stock_reaction": -1},
                {"id": 4, "earnings": 1, "revenue": 1}, {"id": 5, "revenue": 1}]
        self.assertEqual(ns.aggregate(grid), {"earnings": 1, "revenue": 1, "stock_reaction": -1})

    def test_conflitto_in_parita_e_zero(self):
        self.assertEqual(ns.aggregate([{"guidance": 1}, {"guidance": -1}]), {"guidance": 0})
        self.assertEqual(ns.aggregate([{"guidance": 1}, {"guidance": -1}, {"guidance": 1}]), {"guidance": 1})

    def test_valori_fuori_scala_ignorati(self):
        self.assertEqual(ns.aggregate([{"earnings": 2}, {"earnings": "x"}, {"revenue": 1}]), {"revenue": 1})

    def test_regola_di_ingresso(self):
        self.assertEqual(ns.verdict({"earnings": 1, "revenue": 1, "stock_reaction": -1}), (1, False))  # FFIV
        self.assertEqual(ns.verdict({"earnings": 1, "revenue": 1}), (2, True))
        self.assertEqual(ns.verdict({"earnings": 0, "revenue": 0}), (0, False))   # niente di positivo
        self.assertEqual(ns.verdict({}), (None, False))                          # nessun fatto


if __name__ == "__main__":
    unittest.main()
