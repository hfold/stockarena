"""Fondamentali EDGAR (src/collect/refresh_fundamentals.py): correzioni del 04/12/2026."""
import datetime
import os
import tempfile
import unittest
from unittest import mock

import pandas as pd

from src.collect import refresh_fundamentals as rf


def p(start, end, val, form="10-Q", filed="2026-11-05"):
    return {"start": start, "end": end, "val": val, "form": form, "filed": filed}


# utile netto come ED: annuale 2025 nel 10-K, 9 mesi 2025 e 2026 nei 10-Q, e la tabella "pay versus performance"
# del DEF 14A con lo STESSO periodo dell'annuale ma in milioni dichiarati come dollari
NI = [p("2025-01-01", "2025-12-31", 2.023e9, "10-K", "2026-02-20"),
      p("2025-01-01", "2025-09-30", 1.726e9, filed="2025-11-05"),
      p("2026-01-01", "2026-09-30", 1.998e9),
      p("2025-01-01", "2025-12-31", 2023.0, "DEF 14A", "2026-04-10")]


class TestUtileTTM(unittest.TestCase):
    def test_def14a_non_sovrascrive_il_10k(self):
        facts = rf._facts({"NetIncomeLoss": {"units": {"USD": NI}}}, "netincome")
        self.assertAlmostEqual(rf._ttm(facts), 2.023e9 + 1.998e9 - 1.726e9)

    def test_confronto_con_la_stessa_durata(self):
        # una utility che nel 10-Q mette anche i "12 mesi al 30/9": non e' l'anno fiscale ne' il YTD di confronto
        pts = [x for x in NI if x["form"] != "DEF 14A"] + [p("2024-10-01", "2025-09-30", 2.5e9, filed="2025-11-05"),
                                                           p("2025-10-01", "2026-09-30", 2.3e9)]
        self.assertAlmostEqual(rf._ttm(pts), 2.023e9 + 1.998e9 - 1.726e9)
        # 2025 = l'annuale del 10-K (non i 12 mesi al 30/9); 2026 = i 9 mesi annualizzati (anno in corso, come prima)
        self.assertEqual(rf._annual_series(pts), {2025: 2.023e9, 2026: 1.998e9 * 365 / 272})


class TestEPS(unittest.TestCase):
    def test_eps_morto_scartato(self):
        # HSY: EarningsPerShareDiluted fermo al 2010, bilanci fino al 2026 -> niente P/E (non quello del 2009)
        old = [p("2009-01-01", "2009-12-31", 1.97, "10-K", "2010-02-19"),
               p("2010-01-01", "2010-03-31", 0.65, filed="2010-05-12")]
        self.assertIsNone(rf._fresh_ttm(old, "2026-09-27"))

    def test_passivo_morto(self):
        # JCI: Liabilities fermo al 2016 -> la voce non e' viva, fundamentals() usa attivo - patrimonio
        lia = [{"end": "2016-06-24", "val": 7.228e9, "form": "10-Q"}]
        self.assertFalse(rf._alive(lia, "2026-09-30"))
        self.assertTrue(rf._alive(lia, None))                      # senza ultimo bilancio non si giudica
        self.assertTrue(rf._alive([{"end": "2025-12-31", "val": 1}], "2026-09-30"))   # solo annuale (JBHT)
        self.assertFalse(rf._alive(None, "2026-09-30"))

    def test_eps_solo_annuale_resta_vivo(self):
        # come WEC/GD: EPS nel solo 10-K di dicembre, ultimo bilancio a settembre -> vale
        eps = [p("2025-01-01", "2025-12-31", 4.1, "10-K", "2026-02-20")]
        self.assertEqual(rf._fresh_ttm(eps, "2026-09-30"), 4.1)
        self.assertIsNone(rf._fresh_ttm(None, "2026-09-30"))


FULL = {"ticker": "X", "revenue_ttm": 1e10, "netincome_ttm": 1e9, "eps_ttm": 3.0, "equity": 5e9, "assets": 2e10,
        "liabilities": 1.5e10, "roe": 0.2, "debt_to_equity": 3.0, "last_period": "2026-09-30",
        "eps_last_end": "2026-09-30", "rev_hist": '{"2023": 1, "2024": 2, "2025": 3}',
        "ni_hist": '{"2023": 1, "2024": 2, "2025": 3}'}


class TestDiagnosi(unittest.TestCase):
    def bad(self, **kw):
        return {g["metric"]: g["reason"] for g in rf.diagnose({**FULL, **kw}) if not g["ok"]}

    def test_tutto_calcolato(self):
        self.assertEqual(rf.diagnose(FULL), [])

    def test_eps_assente_o_fermo(self):
        self.assertIn("nessuna voce EPS", self.bad(eps_ttm=None, eps_last_end=None)["eps_ttm"])   # V, BRK-B
        self.assertIn("ferma al 2010-05-12", self.bad(eps_ttm=float("nan"), eps_last_end="2010-05-12")["eps_ttm"])  # HSY
        self.assertIn("non calcolabile", self.bad(eps_ttm=None, eps_last_end="2026-06-30")["eps_ttm"])

    def test_patrimonio_negativo_e_legittimo(self):
        # MCD: equity < 0 -> ROE e debt/equity mancano per definizione, non e' un buco da segnalare
        g = rf.diagnose({**FULL, "equity": -3e9, "roe": None, "debt_to_equity": None})
        self.assertEqual({x["metric"] for x in g}, {"roe", "debt_to_equity"})
        self.assertTrue(all(x["ok"] for x in g))
        self.assertIn("roe", self.bad(roe=None))            # con patrimonio positivo invece si'

    def test_storia_corta(self):
        # KEYS: utili dal 2013 ma nessun ricavo annuale -> da guardare
        self.assertIn("0 anni contro 3", self.bad(rev_hist="{}")["rev_hist"])
        # HONA (spin-off): 2 anni di ricavi E di utili -> societa' nuova, legittimo
        g = rf.diagnose({**FULL, "rev_hist": '{"2025": 1, "2026": 2}', "ni_hist": '{"2025": 1, "2026": 2}'})
        self.assertEqual([(x["metric"], x["ok"]) for x in g], [("rev_hist", True)])

    def test_gaps_solo_da_guardare(self):
        df = pd.DataFrame([{**FULL, "ticker": "HSY", "eps_ttm": None, "eps_last_end": "2010-05-12"},
                           {**FULL, "ticker": "MCD", "equity": -3e9, "roe": None, "debt_to_equity": None}])
        self.assertEqual([(g["ticker"], g["metric"]) for g in rf.gaps(df)], [("HSY", "eps_ttm")])
        # testo inglese per il sito e il comando /gaps del bot Telegram
        self.assertIn("EPS tag stops at 2010-05-12", rf.gaps(df)[0]["en"])
        self.assertEqual(rf.gaps(df, tickers=["MCD"]), [])


class TestRicavi(unittest.TestCase):
    def test_voce_morta_scartata(self):
        # come DD: 'Revenues' fermo al 2018 (DowDuPont, piu' grande), la voce viva e' piu' piccola
        g = {"Revenues": {"units": {"USD": [p("2018-01-01", "2018-12-31", 85e9, "10-K", "2019-02-11")]}},
             "RevenueFromContractWithCustomerExcludingAssessedTax": {"units": {"USD": [
                 p("2024-01-01", "2024-12-31", 12e9, "10-K", "2025-02-11"),
                 p("2025-01-01", "2025-12-31", 13e9, "10-K", "2026-02-11")]}}}
        ttm, hist = rf._best_revenue(g)
        self.assertEqual(ttm, 13e9)
        self.assertEqual(hist, {2024: 12e9, 2025: 13e9})

    def test_voce_solo_annuale_resta_viva(self):
        # come FISV: i ricavi totali solo nel 10-K (fermi a dicembre), una voce parziale anche nei 10-Q
        g = {"Revenues": {"units": {"USD": [p("2024-01-01", "2024-12-31", 20.5e9, "10-K", "2025-02-11"),
                                            p("2025-01-01", "2025-12-31", 21.2e9, "10-K", "2026-02-11")]}},
             "RevenueFromContractWithCustomerExcludingAssessedTax": {"units": {"USD": [
                 p("2025-01-01", "2025-12-31", 15.0e9, "10-K", "2026-02-11"),
                 p("2025-01-01", "2025-09-30", 11.0e9, filed="2025-11-04"),
                 p("2026-01-01", "2026-09-30", 11.6e9)]}}}
        ttm, hist = rf._best_revenue(g)
        self.assertEqual(ttm, 21.2e9)
        self.assertEqual(hist, {2024: 20.5e9, 2025: 21.2e9})

    def test_tra_voci_vive_vince_la_piu_grande(self):
        # REIT: RevenueFromContract... quasi a zero, gli affitti in OperatingLeaseLeaseIncome
        g = {"RevenueFromContractWithCustomerExcludingAssessedTax": {"units": {"USD": [
                 p("2025-01-01", "2025-12-31", 1e6, "10-K", "2026-02-11")]}},
             "OperatingLeaseLeaseIncome": {"units": {"USD": [p("2025-01-01", "2025-12-31", 1.6e9, "10-K", "2026-02-11")]}}}
        self.assertEqual(rf._best_revenue(g)[0], 1.6e9)


class TestBilanciInRitardo(unittest.TestCase):
    def test_trimestrale_depositata_ma_non_nei_dati(self):
        with tempfile.TemporaryDirectory() as tmp:
            fe, fl = os.path.join(tmp, "fe.csv"), os.path.join(tmp, "filings_edgar.csv")
            pd.DataFrame({"ticker": ["DUK", "GE", "NEW"], "last_filed": ["2026-05-05", "2026-10-20", "2026-11-28"]}
                         ).to_csv(fe, index=False)
            pd.DataFrame({"ticker": ["DUK", "DUK", "GE", "NEW", "XX"],
                          "form": ["10-Q", "10-Q", "10-Q", "10-Q", "10-K/A"],
                          "date": ["2026-08-04", "2026-11-05", "2026-10-20", "2026-11-30", "2026-09-01"]}
                         ).to_csv(fl, index=False)
            with mock.patch.object(rf, "CACHE", fe), mock.patch.object(rf, "data", lambda n: os.path.join(tmp, n)):
                lag = rf.lagging(datetime.date(2026, 12, 4))
        # DUK in ritardo; GE aggiornato; NEW depositato da meno di 7 giorni (EDGAR ha ancora tempo)
        self.assertEqual(lag, [{"ticker": "DUK", "filed": "2026-11-05", "data_until": "2026-05-05"}])

    def test_senza_colonna_niente_avvisi(self):
        with tempfile.TemporaryDirectory() as tmp:
            fe = os.path.join(tmp, "fe.csv")
            pd.DataFrame({"ticker": ["DUK"], "roe": [0.1]}).to_csv(fe, index=False)
            with mock.patch.object(rf, "CACHE", fe):
                self.assertEqual(rf.lagging(), [])


if __name__ == "__main__":
    unittest.main()
