import unittest

import numpy as np
import pandas as pd

from src.research import signal_card as SC


def _series(rets, start=100.0):
    idx = pd.bdate_range("2026-01-01", periods=len(rets) + 1)
    return pd.Series(start * np.cumprod(np.r_[1.0, 1 + np.asarray(rets)]), index=idx)


class PriceStats(unittest.TestCase):
    def test_beta_and_own_drop(self):
        rng = np.random.default_rng(0)
        e = rng.normal(0, 0.01, 300)
        etf = _series(e)
        stock = _series(2 * e)                       # beta 2, correlazione 1
        p = SC.price_stats(stock, etf)
        self.assertAlmostEqual(p["corr"], 1.0, places=2)
        self.assertAlmostEqual(p["beta"], 2.0, places=1)
        # il calo proprio di un titolo che e' solo beta x ETF e' piccolo (resta solo l'effetto del composto)
        self.assertLess(abs(p["resid_1m"]), 2.0)

    def test_own_drop_detected(self):
        rng = np.random.default_rng(1)
        e = rng.normal(0, 0.01, 300)
        s = e.copy()
        s[-21:] -= 0.01                              # un punto al giorno di calo proprio nell'ultimo mese
        p = SC.price_stats(_series(s), _series(e))
        self.assertLess(p["resid_1m"], -10)


class Targets(unittest.TestCase):
    def test_target_cut(self):
        h = pd.DataFrame({"date": [f"2026-11-{d:02d}" for d in range(1, 23)], "target_price": [100.0] * 2 + [90.0] * 20,
                          "n_analysts": 10, "upside": 0.5})
        t = SC.target_change(h, "2026-11-22", n=20)
        self.assertEqual(t["target_chg"], -10.0)
        self.assertEqual(t["upside"], 50.0)

    def test_empty(self):
        self.assertEqual(SC.target_change(pd.DataFrame(columns=["date", "target_price", "n_analysts", "upside"]), "2026-11-22"), {})


class Earnings(unittest.TestCase):
    def test_announced_in_window(self):
        d = pd.DataFrame({"date": ["2026-10-20", "2026-12-30"], "kind": ["past", "next"]})
        e = SC.next_earnings(d, "2026-12-15", hold=21)
        self.assertEqual(e["date"], "2026-12-30")
        self.assertFalse(e["estimated"])
        self.assertTrue(e["in_window"])

    def test_estimated_outside(self):
        d = pd.DataFrame({"date": ["2026-10-29"], "kind": ["past"]})
        e = SC.next_earnings(d, "2026-12-15", hold=21)
        self.assertTrue(e["estimated"])
        self.assertEqual(e["date"], "2027-01-28")
        self.assertFalse(e["in_window"])


class Checks(unittest.TestCase):
    def test_blocks_and_warnings(self):
        c = {"etf": "XLF", "date": "2026-12-15",
             "prices": {"corr": 0.1, "resid_1m": -15.0},
             "target": {"target_chg": -8.0, "target_from": "2026-11-12"},
             "factors": {"rank": 490, "quality_p": 5.0, "smart_bonus": 0.0},
             "business": {"dilution": 7.0, "audit": [("4.02", "2026-06-01")], "verdict": "exclude"},
             "earnings": {"date": "2026-12-30", "estimated": False, "in_window": True},
             "news": [{"d": "2026-12-14", "title": "x"}], "themes": []}
        got = {(lv, it) for lv, it, _ in SC.checks(c, 500)}
        for x in [("warn", "B"), ("warn", "C"), ("warn", "D"), ("warn", "E"), ("warn", "F"), ("warn", "G")]:
            self.assertIn(x, got)
        self.assertNotIn(("block", "F"), got)          # 25/12: revisore e riemissioni non bloccano piu'
        self.assertFalse([1 for lv, it, t in SC.checks(c, 500) if lv == "block"])     # 25/12: E e' un avviso fuori da QUALITY
        e_q = [lv for lv, it, t in SC.checks(c, 500, "quality") if it == "E"]
        self.assertEqual(e_q, ["block", "block"])      # in QUALITY punteggio e qualita' in fondo restano blocchi
        self.assertNotIn(("info", "C"), got)          # notizie recenti: nessun avviso di copertura

    def test_auditor_and_restatement(self):
        # 25/12: cambio di revisore = informazione; riemissione nei 12 mesi = avviso, piu' vecchia = informazione; mai blocco
        c = {"etf": "XLK", "date": "2026-10-30", "target": {}, "factors": {"rank": 100, "quality_p": 50.0}, "earnings": {},
             "news": [{"d": "2026-10-29", "title": "x"}], "themes": [], "prices": {},
             "business": {"audit": [("4.01", "2025-09-11"), ("4.02", "2026-02-27"), ("4.02", "2024-11-05")]}}
        got = [(lv, it) for lv, it, _ in SC.checks(c, 500)]
        self.assertEqual(sorted(x for x in got if x[1] == "F"), [("info", "F"), ("info", "F"), ("warn", "F")])

    def test_ai_shareholder_crash_is_not_a_defect(self):
        c = {"etf": "XLI", "date": "2026-11-06", "target": {}, "business": {}, "news": [{"d": "2026-11-06", "title": "x"}],
             "themes": [], "earnings": {}, "prices": {"ret_1m": -35.0}, "factors": {"rank": 50, "quality_p": 60.0},
             "release": [{"day": "2026-11-06", "text": "capital_return +1"}]}
        got = {(lv, it) for lv, it, _ in SC.checks(c, 500, "aievents")}
        self.assertIn(("info", "P"), got)
        self.assertFalse(any(lv in ("warn", "block") for lv, it in got if it == "P"))

    def test_momentum_pullback_profile(self):
        # stessa scheda, tesi diversa: il settore non conta, conta lo storno; il calo dopo i conti e' informazione
        base = {"etf": "XLK", "date": "2026-10-30", "target": {}, "factors": {"rank": 100, "quality_p": 80.0},
                "business": {}, "news": [{"d": "2026-10-29", "title": "x"}], "themes": [],
                "earnings": {"date": "2027-01-28", "estimated": True, "in_window": True, "last": "2026-10-28"}}
        dip = dict(base, prices={"corr": 0.1, "resid_1m": -20.0, "from_high": -30.0, "ret_1m": -24.0, "ret_12m": 60.0})
        got = {(lv, it) for lv, it, _ in SC.checks(dip, 500, "contrarian_aggr")}
        self.assertNotIn(("warn", "B"), got)
        self.assertNotIn(("warn", "C"), got)
        self.assertIn(("info", "P"), got)
        self.assertIn(("info", "R"), got)
        self.assertIn(("info", "G"), got)              # in 2 mesi i conti ci sono quasi sempre
        flat = dict(base, prices={"from_high": -3.0, "ret_1m": 5.0, "ret_12m": -5.0})
        got = {(lv, it) for lv, it, _ in SC.checks(flat, 500, "contrarian_aggr")}
        self.assertIn(("warn", "P"), got)              # nessuno storno vero
        self.assertIn(("warn", "T"), got)              # trend a 12 mesi negativo
        got = {(lv, it) for lv, it, _ in SC.checks(dip, 500)}   # profilo SECTOR REBOUND: B e C contano
        self.assertIn(("warn", "B"), got)
        self.assertIn(("warn", "C"), got)

    def test_quality_profile(self):
        # QUALITY: patrimonio negativo, prezzo in caduta e valore estremo sono avvisi; il settore non conta
        c = {"etf": "XLP", "date": "2026-10-30", "target": {}, "business": {}, "news": [{"d": "2026-10-29", "title": "x"}],
             "themes": [], "earnings": {"in_window": True, "date": "2027-01-28", "estimated": True, "last": "2026-10-29"},
             "prices": {"corr": 0.1, "resid_1m": -20.0, "ret_3m": -18.0, "ret_1m": -5.0},
             "factors": {"rank": 50, "quality_p": 99.0, "value_p": 5.0, "growth_p": 40.0}, "equity": {"equity": -2.2e9, "end": "2026-09-30"}}
        got = {(lv, it) for lv, it, _ in SC.checks(c, 500, "quality")}
        self.assertTrue({("warn", "Q"), ("warn", "W"), ("warn", "V"), ("info", "R"), ("info", "G")} <= got)
        self.assertNotIn(("warn", "B"), got)
        self.assertNotIn(("warn", "C"), got)
        c["equity"] = {"equity": 5e9, "end": "2026-09-30"}
        self.assertNotIn(("warn", "Q"), {(lv, it) for lv, it, _ in SC.checks(c, 500, "quality")})

    def test_post_earning_profile(self):
        # SMART POST EARNING: buyback minuscolo = da verificare; conti venduti dal mercato = avviso; dirigente che compra = a favore
        c = {"etf": "XLV", "date": "2026-10-29", "target": {}, "business": {}, "news": [{"d": "2026-10-29", "title": "x"}],
             "themes": [], "earnings": {"in_window": False, "last": "2026-10-28"}, "prices": {"corr": 0.1, "resid_1m": -20.0},
             "factors": {"rank": 50, "quality_p": 60.0, "smart_bonus": 5.0},
             "smart": {"insider_buys": [], "buybacks": [{"filed": "2026-10-29", "musd": 1.0, "pct_mcap": 0.0}]},
             "reaction": {"earn": "2026-10-28", "ret": -8.0, "spy": 0.5, "rel": -8.5}}
        got = {(lv, it) for lv, it, _ in SC.checks(c, 500, "postearning")}
        self.assertTrue({("warn", "S"), ("warn", "K")} <= got)
        self.assertNotIn(("warn", "B"), got)
        c["smart"] = {"insider_buys": [{"who": "CEO", "filed": "2026-10-29", "usd": 2e6}], "buybacks": []}
        c["reaction"] = {"earn": "2026-10-28", "ret": 3.0, "spy": 0.5, "rel": 2.5}
        got = {(lv, it) for lv, it, _ in SC.checks(c, 500, "postearning")}
        self.assertIn(("plus", "S"), got)
        self.assertIn(("info", "K"), got)
        c["smart"] = {"insider_buys": [], "buybacks": []}
        self.assertIn(("warn", "S"), {(lv, it) for lv, it, _ in SC.checks(c, 500, "postearning")})

    def test_sector_momentum_value_profile(self):
        # SECTOR MOMENTUM VALUE: il settore conta (B, C) e prezzo in caduta o crescita minima = trappola del valore
        c = {"etf": "XLE", "date": "2026-10-30", "target": {}, "business": {}, "news": [{"d": "2026-10-29", "title": "x"}],
             "themes": [], "earnings": {"in_window": True, "date": "2026-11-05", "estimated": False},
             "prices": {"corr": 0.2, "resid_1m": -16.0, "ret_3m": -20.0}, "factors": {"rank": 50, "quality_p": 40.0, "growth_p": 5.0}}
        got = [(lv, it) for lv, it, _ in SC.checks(c, 500, "regime")]
        self.assertTrue({("warn", "B"), ("info", "C"), ("info", "G")} <= set(got))
        self.assertNotIn(("warn", "C"), got)           # 25/12: il calo proprio senza causa nelle notizie non e' un difetto
        self.assertEqual(got.count(("warn", "Y")), 2)
        c["prices"], c["factors"]["growth_p"] = {"corr": 0.8, "resid_1m": -2.0, "ret_3m": -5.0}, 50.0
        self.assertFalse({("warn", "Y"), ("warn", "B"), ("warn", "C")} & {(lv, it) for lv, it, _ in SC.checks(c, 500, "regime")})

    def test_sector_momentum_dip_profile(self):
        # SECTOR MOMENTUM DIP: settore conta, patrimonio negativo = avviso, storno e calo sui conti solo informazione
        c = {"etf": "XLV", "date": "2026-10-30", "target": {}, "business": {}, "news": [{"d": "2026-10-29", "title": "x"}],
             "themes": [], "earnings": {"in_window": False, "last": "2026-10-29"},
             "prices": {"corr": 0.3, "resid_1m": -12.0, "ret_1m": -6.0, "from_high": -11.0},
             "factors": {"rank": 50, "quality_p": 90.0}, "equity": {"equity": -1e9, "end": "2026-09-30"}}
        got = {(lv, it) for lv, it, _ in SC.checks(c, 500, "regime_dip")}
        self.assertTrue({("warn", "B"), ("info", "C"), ("warn", "Q"), ("info", "P"), ("info", "R")} <= got)
        self.assertNotIn(("warn", "C"), got)

    def test_strong_momentum_profile(self):
        # STRONG MOMENTUM: il settore non conta; trend in rottura, corsa verticale e prezzo oltre il target = avvisi
        c = {"etf": "XLK", "date": "2026-11-30", "target": {"upside": -3.0}, "business": {}, "news": [{"d": "2026-11-29", "title": "x"}],
             "themes": [], "earnings": {"in_window": True, "date": "2027-01-28", "estimated": True, "last": "2026-11-25"},
             "prices": {"corr": 0.1, "resid_1m": -25.0, "from_high": -24.0, "ret_1m": -18.0, "ret_3m": 70.0, "ret_12m": 120.0},
             "factors": {"rank": 20, "quality_p": 60.0}}
        got = {(lv, it) for lv, it, _ in SC.checks(c, 500, "aggressive")}
        self.assertTrue({("warn", "M"), ("warn", "X"), ("warn", "U"), ("info", "R"), ("info", "G")} <= got)
        self.assertFalse({("warn", "B"), ("warn", "C")} & got)
        c["prices"], c["target"] = {"from_high": -4.0, "ret_1m": 6.0, "ret_3m": 20.0, "ret_12m": 80.0}, {"upside": 15.0}
        got = {(lv, it) for lv, it, _ in SC.checks(c, 500, "aggressive")}
        self.assertIn(("info", "M"), got)
        self.assertFalse({("warn", "M"), ("warn", "X"), ("warn", "U")} & got)

    def test_contrarian_profile(self):
        # CONTRARIAN: il settore non conta (niente B), il calo proprio e' solo informazione; patrimonio negativo = avviso
        c = {"etf": "XLF", "date": "2026-11-30", "target": {}, "business": {}, "news": [{"d": "2026-11-29", "title": "x"}],
             "themes": [], "earnings": {"in_window": True, "date": "2027-01-28", "estimated": True, "last": "2026-11-25"},
             "prices": {"corr": 0.1, "resid_1m": -14.0, "from_high": -22.0, "ret_1m": -9.0, "ret_3m": -18.0, "ret_12m": -5.0},
             "factors": {"rank": 120, "quality_p": 60.0}, "equity": {"equity": -2e9, "end": "2026-09-30"}}
        got = {(lv, it) for lv, it, _ in SC.checks(c, 500, "contrarian")}
        self.assertTrue({("info", "Z"), ("info", "C"), ("warn", "Q"), ("info", "R"), ("info", "G")} <= got)
        self.assertFalse({("warn", "B"), ("warn", "C"), ("warn", "G")} & got)
        c["equity"] = {"equity": 5e9, "end": "2026-09-30"}
        got = {(lv, it) for lv, it, _ in SC.checks(c, 500, "contrarian")}
        self.assertFalse([x for x in got if x[0] in ("warn", "block")])

    def test_ai_shareholder_profile(self):
        # AI SHAREHOLDER: buyback minuscolo e notizia gia' nel prezzo = avvisi, risultati nelle 10 sedute = avviso, settore no
        c = {"etf": "XLF", "date": "2026-11-06", "target": {}, "business": {}, "news": [{"d": "2026-11-06", "title": "x"}],
             "themes": [], "earnings": {"in_window": True, "date": "2026-11-12", "estimated": False},
             "prices": {"corr": 0.1, "resid_1m": -20.0}, "factors": {"rank": 50, "quality_p": 60.0},
             "release": [{"day": "2026-11-06", "text": "capital_return +1"}],
             "smart": {"insider_buys": [], "buybacks": [{"filed": "2026-11-05", "musd": 5.0, "pct_mcap": 0.1}]},
             "reaction": {"earn": "2026-11-04", "ret": 10.0, "spy": 0.5, "rel": 9.5}}
        got = {(lv, it) for lv, it, _ in SC.checks(c, 500, "aievents")}
        self.assertTrue({("info", "A"), ("warn", "S"), ("warn", "K"), ("warn", "G")} <= got)
        self.assertFalse({("warn", "B"), ("warn", "C")} & got)
        c["release"], c["reaction"]["rel"] = [], 1.0
        got = {(lv, it) for lv, it, _ in SC.checks(c, 500, "aievents")}
        self.assertIn(("warn", "A"), got)
        self.assertIn(("info", "K"), got)

    def test_clean_card(self):
        c = {"etf": "XLE", "date": "2026-12-15", "prices": {"corr": 0.8, "resid_1m": -2.0}, "target": {"target_chg": -1.0, "target_from": "x"},
             "factors": {"rank": 100, "quality_p": 50.0, "smart_bonus": 6.0}, "business": {}, "earnings": {"in_window": False},
             "news": [{"d": "2026-12-14", "title": "x"}], "themes": []}
        got = SC.checks(c, 500)
        self.assertEqual([(lv, it) for lv, it, _ in got], [("plus", "I")])


class Pairs(unittest.TestCase):
    def test_same_driver(self):
        rng = np.random.default_rng(2)
        a = rng.normal(0, 0.01, 100)
        px = pd.DataFrame({"A": _series(a), "B": _series(a + rng.normal(0, 0.001, 100)), "C": _series(rng.normal(0, 0.01, 100))})
        p = SC.pair_corr(px, ["A", "B", "C"])
        self.assertEqual((p[0]["a"], p[0]["b"]), ("A", "B"))
        self.assertTrue(p[0]["same_driver"])


if __name__ == "__main__":
    unittest.main()
