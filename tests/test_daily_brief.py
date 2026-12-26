"""Test del brief senza rete: pre-filtro delle notizie e formato dei numeri macro passati al modello."""
import unittest

from src.brief import daily_brief as db


def _n(title, cat="company", ticker=None, sector=None, published="2026-10-26T10:00:00Z"):
    return {"title": title, "category": cat, "ticker": ticker, "sector": sector, "published": published,
            "source": "yahoo"}


class TestPrefilter(unittest.TestCase):
    def test_rumore_via_riepiloghi_tenuti(self):
        news = [_n("Print Edition | Wall Street Journal", "markets"),
                _n("Netflix Stock: Should You Buy the Post-Earnings Dip?", ticker="NFLX"),
                _n("Top 3 Undervalued Stocks To Watch In October 2026", "sector", sector="Energy"),
                _n("Stocks Gain Before Tech Earnings as Oil Declines: Markets Wrap", "markets"),
                _n("Stock market today: Dow, S&P 500, Nasdaq rally", "markets")]
        kept = [n["title"] for n in db.prefilter(news)]
        self.assertEqual(kept, ["Stocks Gain Before Tech Earnings as Oil Declines: Markets Wrap",
                                "Stock market today: Dow, S&P 500, Nasdaq rally"])

    def test_tetto_per_titolo_tiene_le_piu_recenti(self):
        news = [_n(f"MSFT news {i}", ticker="MSFT", published=f"2026-10-2{i}T00:00:00Z") for i in range(6)]
        kept = [n["title"] for n in db.prefilter(news)]
        self.assertEqual(kept, ["MSFT news 5", "MSFT news 4", "MSFT news 3"])


class TestRelevance(unittest.TestCase):
    def test_nomina_la_societa(self):
        self.assertTrue(db.mentions("Johnson & Johnson Reveals Striking Cancer Trial Results", "JNJ"))
        self.assertTrue(db.mentions("ORIC Sinks 22% as J&J Presents Rival Prostate Cancer Data", "JNJ"))
        self.assertTrue(db.mentions("Nvidia, AMD and Broadcom consider investing", "NVDA"))
        self.assertFalse(db.mentions("Can Pfizer Stock Get Back To Where It Was?", "JNJ"))
        self.assertFalse(db.mentions("Why Petroleo Brasileiro SA Petrobras ADR Crashed Today", "NVDA"))

    def test_tetto_prima_le_notizie_sulla_societa(self):
        # 3 articoli generici PIU' RECENTI non devono spingere fuori la notizia sulla societa'
        news = [_n(f"Generic piece {i}", ticker="JNJ", published=f"2026-10-26T1{i}:00:00Z") for i in range(5)]
        news.append(_n("Johnson & Johnson Reveals Striking Cancer Trial Results", ticker="JNJ",
                       published="2026-10-26T08:00:00Z"))
        kept = [n["title"] for n in db.prefilter(news)]
        self.assertIn("Johnson & Johnson Reveals Striking Cancer Trial Results", kept)
        self.assertEqual(len(kept), db.MAX_PER_TICKER)

    def test_retire_non_scarta_i_cambi_al_vertice(self):
        self.assertFalse(db.NOISE.search("J&J CEO to retire next year"))
        self.assertTrue(db.NOISE.search("How Retirees Can Keep Up With Inflation"))


class TestMacroFormat(unittest.TestCase):
    def test_valori_espliciti_non_differenze(self):
        m = [{"label": "Treasury 2Y", "unit": "%", "value": 4.65, "chg_1m": -0.06, "chg_1y": 1.2,
              "date": "2026-10-22", "monthly": False}]
        txt = db._fmt_macro(m)
        self.assertIn("now 4.65%", txt)
        self.assertIn("1 month ago 4.71%", txt)          # 4.65 - (-0.06): era piu' alto -> e' sceso
        self.assertIn("1 year ago 3.45%", txt)


class TestFactCheckFixes(unittest.TestCase):
    """Le correzioni della verifica finiscono al posto giusto del brief (senza rete)."""
    def brief(self):
        return {"headline": "H", "macro": [{"lead": "L1", "text": "T1"}],
                "etf": [{"lead": "Defensives lag", "text": "XLU and XLP both down YTD"}], "portfolios": [],
                "news": {"macro": "M", "markets": "S&P 500 YTD gain of 55.6%", "geopolitics": "G",
                         "sectors": [{"sector": "Utilities", "text": "XLU down YTD"}]},
                "watch": ["Oil above $110"]}

    def test_punto_lead_e_testo(self):
        b = self.brief()
        pos = db._sentences(b)["etf1"][0]
        db._apply_fix(b, pos, {"lead": "Utilities lag, staples hold up", "text": "XLU +2.5% YTD, XLP +14.4%"})
        self.assertEqual(b["etf"][0], {"lead": "Utilities lag, staples hold up", "text": "XLU +2.5% YTD, XLP +14.4%"})

    def test_frasi_singole_e_settori(self):
        b = self.brief()
        s = db._sentences(b)
        db._apply_fix(b, s["news_markets"][0], {"text": "S&P 500 YTD +13.7%"})
        db._apply_fix(b, s["sector1"][0], {"text": "Utilities: XLU +2.5% YTD"})   # il prefisso "Settore:" si toglie
        self.assertEqual(b["news"]["markets"], "S&P 500 YTD +13.7%")
        self.assertEqual(b["news"]["sectors"][0], {"sector": "Utilities", "text": "XLU +2.5% YTD"})
        self.assertEqual(b["watch"], ["Oil above $110"])                          # non toccato

    def test_correzione_vuota_ignorata(self):
        b = self.brief()
        self.assertIsNone(db._apply_fix(b, ("headline",), {"text": ""}))
        self.assertEqual(b["headline"], "H")


if __name__ == "__main__":
    unittest.main()
