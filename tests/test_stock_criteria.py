import unittest

import numpy as np
import pandas as pd

from src.rank import stock_criteria as SC


def _company(years=range(2015, 2025), ni=100.0, int_tag="InterestExpense", capex_tag="PaymentsToAcquirePropertyPlantAndEquipment"):
    """Bilanci finti: ricavi 1000 in crescita, utile operativo 150, utile netto ni, cassa 160, capex 40."""
    rows = []
    for i, y in enumerate(years):
        s, e = f"{y}-01-01", f"{y}-12-31"
        flow = {"Revenues": 1000 * 1.03 ** i, "OperatingIncomeLoss": 150 * 1.03 ** i, "NetIncomeLoss": ni,
                "NetCashProvidedByUsedInOperatingActivities": 160.0, capex_tag: 40.0,
                "DepreciationDepletionAndAmortization": 30.0, "ShareBasedCompensation": 5.0,
                int_tag: 10.0, "PaymentsOfDividends": 20.0,
                "WeightedAverageNumberOfDilutedSharesOutstanding": 100.0 * 0.99 ** i}
        for t, v in flow.items():
            rows.append({"tag": t, "unit": "USD", "start": s, "end": e, "val": v, "filed": f"{y + 1}-02-15"})
        inst = {"Assets": 1000.0, "CashAndCashEquivalentsAtCarryingValue": 100.0, "LiabilitiesCurrent": 200.0,
                "StockholdersEquity": 600.0, "LongTermDebt": 200.0, "Goodwill": 50.0}
        for t, v in inst.items():
            rows.append({"tag": t, "unit": "USD", "start": None, "end": e, "val": v, "filed": f"{y + 1}-02-15"})
    return pd.DataFrame(rows)


class TestStockCriteria(unittest.TestCase):
    def _run(self, d, mcap=1500.0, sector="Industrials"):
        return SC.evaluate("X", d, 15.0, mcap, 0.055, None, [], sector)

    def test_steady_company(self):
        r = self._run(_company())
        c = {x["k"]: x for x in r["c"]}
        self.assertEqual(r["n"], 10)
        self.assertEqual(r["profile"], "steady")
        self.assertTrue(c[1]["ok"])                    # nessuna perdita, ricavi in crescita
        self.assertTrue(c[2]["ok"])                    # ~25% sul capitale tangibile
        self.assertTrue(c[4]["ok"])                    # cassa libera positiva
        self.assertTrue(c[7]["ok"])                    # azioni in calo
        self.assertTrue(c[9]["ok"])                    # debito netto 100 su FCF 120, interessi coperti
        self.assertIsNone(c[6]["ok"])                  # niente prezzi
        # 10: cassa del proprietario 160 - 30 - 5 + interessi 10 x 0.79 = 132.9; dimostra (niente perdite, rendimento
        # 100/800 = 12.5%) -> crescita min(cassa 0%, ricavi 3%) / 3 = 0% -> 132.9 / 5.5% - debito netto 100 = 2316;
        # conveniente sotto il 70% = 1621 -> mcap 1500 "cheap"
        self.assertTrue(c[10]["ok"])
        self.assertEqual(r["quality"]["v"], "excellent")
        self.assertEqual(r["price"]["v"], "cheap")
        self.assertEqual(r["verdict"], "closer look")
        dear = self._run(_company(), mcap=3000.0)
        self.assertFalse(dear["c"][9]["ok"])
        self.assertEqual(dear["price"]["v"], "expensive")
        self.assertEqual(dear["verdict"], "wait")

    def test_loss_on_operating_income(self):
        # perdita netta in un anno (svalutazione fuori gestione) con utile operativo positivo: la crescita resta
        # dimostrata; una perdita operativa oltre l'1% dei ricavi la toglie, una sotto l'1% no
        def run(tag, val):
            d = _company()
            m = (d["tag"] == tag) & (d["end"] == "2022-12-31")
            d.loc[m, "val"] = val
            A = SC._annual(SC._latest(d), SC._fy_ends(d))
            fys = list(A["ni"].index[-10:])
            return SC.value(A, SC._instant(SC._latest(d), fys), fys, 0.055)["proven"]
        self.assertTrue(run("NetIncomeLoss", -50.0))
        self.assertFalse(run("OperatingIncomeLoss", -50.0))         # -4% dei ricavi
        self.assertTrue(run("OperatingIncomeLoss", -5.0))           # -0.4% dei ricavi

    def test_buybacks_vs_value_at_the_time(self):
        # riacquisti 50 l'anno, prezzo fermo: valore di allora ~ 125 / 5.5% = 2273, fascia 1.5x = 3409
        d = _company()
        extra = [{"tag": "PaymentsForRepurchaseOfCommonStock", "unit": "USD", "start": f"{y}-01-01", "end": f"{y}-12-31",
                  "val": 50.0, "filed": f"{y + 1}-02-15"} for y in range(2015, 2025)]
        d = pd.concat([d, pd.DataFrame(extra)], ignore_index=True)
        px = pd.Series(10.0, index=pd.bdate_range("2015-01-01", "2024-12-31"))
        fair = SC.evaluate("X", d, 10.0, 1500.0, 0.055, px, [], "Industrials")["c"][6]
        self.assertTrue(fair["ok"])
        self.assertIn("100% of buybacks at fair prices", fair["v"])
        dear = SC.evaluate("X", d, 10.0, 6000.0, 0.055, px, [], "Industrials")["c"][6]
        self.assertIsNone(dear["ok"])                  # tutto sopra la fascia: senza esito, non "no"
        self.assertIn("0% of buybacks", dear["v"])

    def test_losses_and_dilution(self):
        d = _company()
        d.loc[(d["tag"].isin(["NetIncomeLoss", "OperatingIncomeLoss"])) & (d["end"] == "2020-12-31"), "val"] = -50.0
        sh = d["tag"] == "WeightedAverageNumberOfDilutedSharesOutstanding"
        d.loc[sh, "val"] = [100.0 * 1.05 ** i for i in range(sh.sum())]
        r = self._run(d)
        c = {x["k"]: x for x in r["c"]}
        self.assertFalse(c[1]["ok"])
        self.assertFalse(c[7]["ok"])
        self.assertTrue(any(w.startswith("Dilution") for w in r["warn"]))

    def test_criterion1_on_operating_income(self):
        # criterio 1 dal 16/12: perdita netta con utile operativo positivo = non e' un anno in perdita;
        # per una banca conta l'utile netto
        d = _company()
        d.loc[(d["tag"] == "NetIncomeLoss") & (d["end"] == "2020-12-31"), "val"] = -50.0
        c1 = self._run(d)["c"][0]
        self.assertTrue(c1["ok"])
        px = pd.Series(10.0, index=pd.bdate_range("2015-01-01", "2024-12-31"))
        bank = SC.evaluate("X", d, 10.0, 1500.0, 0.055, px, [], "Financials", sub="Diversified Banks")["c"][0]
        self.assertFalse(bank["ok"])

    def test_ttm_in_quarterly_reports_ignored(self):
        # chi mette i 12 mesi mobili nei 10-Q (AMZN): contano solo le chiusure d'esercizio viste in un 10-K
        d = _company(); d["form"] = "10-K"
        ttm = [{"tag": "NetIncomeLoss", "unit": "USD", "start": f"{y - 1}-07-01", "end": f"{y}-06-30", "val": -500.0,
                "filed": f"{y}-08-01", "form": "10-Q"} for y in range(2016, 2025)]
        r = self._run(pd.concat([d, pd.DataFrame(ttm)], ignore_index=True))
        self.assertEqual(r["n"], 10)
        self.assertTrue(r["c"][0]["ok"])               # le perdite dei 12 mesi mobili non sono esercizi

    def test_market_caps_from_long_prices(self):
        # prezzi mensili piatti a 10, azioni in calo dell'1%/anno, dividendi 20: capitalizzazione di allora
        # = oggi x azioni(allora)/azioni(oggi) x dividendi staccati da allora
        d = _company()
        A = SC._annual(SC._latest(d))
        px = pd.Series(10.0, index=pd.date_range("2014-01-31", "2025-06-30", freq="ME"))
        caps = SC.market_caps(A, px, 1500.0)
        f0 = min(caps)
        self.assertEqual(f0.year, 2015)
        self.assertGreater(caps[f0][1], 1500.0 / 0.99 ** 9)    # azioni di allora piu' numerose + dividendi
        self.assertLess(caps[f0][1], 1500.0 / 0.99 ** 9 * 1.2)

    def test_alternative_tags(self):
        # interessi e capex sotto tag alternativi: stessi risultati del tag principale
        a = self._run(_company())
        b = self._run(_company(int_tag="InterestExpenseNonoperating", capex_tag="PaymentsToAcquireProductiveAssets"))
        self.assertEqual([x["ok"] for x in a["c"]], [x["ok"] for x in b["c"]])
        self.assertEqual(a["c"][8]["d"], b["c"][8]["d"])

    def test_financials_not_measured(self):
        d = _company()
        d = d[d["tag"] != "OperatingIncomeLoss"]
        c = {x["k"]: x for x in self._run(d, sector="Financials")["c"]}
        for k in (2, 5, 9):
            self.assertIsNone(c[k]["ok"])

    def test_stress_test_on_debt(self):
        # utile operativo crollato dell'80% in un anno: con debito netto e interessi alti la prova di resistenza boccia
        d = _company()
        d.loc[(d["tag"] == "OperatingIncomeLoss") & (d["end"] == "2018-12-31"), "val"] = 30.0
        d.loc[d["tag"] == "InterestExpense", "val"] = 30.0
        c9 = self._run(d)["c"][8]
        self.assertFalse(c9["ok"])
        self.assertIn("stress test", c9["d"])
        self.assertTrue(self._run(_company())["c"][8]["ok"])

    def test_bank_by_sub_industry(self):
        # una banca con utile operativo dichiarato: riconosciuta dal sottosettore, valutata sull'utile, crescita zero
        r = SC.evaluate("X", _company(), 15.0, 1500.0, 0.055, None, [], "Financials", sub="Diversified Banks")
        c = {x["k"]: x for x in r["c"]}
        for k in (2, 4, 5, 9):
            self.assertIsNone(c[k]["ok"])
        self.assertEqual(r["price"]["g"], 0.0)
        self.assertIn("net income", c[10]["d"])      # 100 / 5.5% = 1818, conveniente sotto 1273 -> 1500 in linea
        self.assertEqual(r["price"]["v"], "in line")

    def test_too_short(self):
        self.assertIsNone(self._run(_company(years=range(2023, 2025))))


def _retag(d, old, new_rows):
    """Toglie la voce `old` e mette al suo posto le voci {tag: valore} di new_rows, agli stessi fine esercizio."""
    base = d[d["tag"] == old]
    extra = [{**r, "tag": t, "val": v} for _, r in base.iterrows() for t, v in new_rows.items()]
    return pd.concat([d[d["tag"] != old], pd.DataFrame(extra)], ignore_index=True)


class TestDebtAndRules(unittest.TestCase):
    """Regole del 17/12: debito dalle voci alternative (YUM, ORCL, REIT), banche sul patrimonio, debito oltre il
    valore = caro, qualita' gia' decisa con pochi criteri, messaggio del criterio 3 sul capitale negativo."""

    def _run(self, d, mcap=1500.0, sector="Industrials", sub=""):
        return SC.evaluate("X", d, 15.0, mcap, 0.055, None, [], sector, sub=sub)

    def test_debt_from_alternative_tags(self):
        # stesso debito 200 sotto voci diverse: stesso fair value e stessa diagnosi
        ref = self._run(_company())
        for rows in ({"LongTermDebtAndCapitalLeaseObligations": 200.0},          # YUM, KO
                     {"LongTermNotesPayable": 200.0},                            # ORCL
                     {"DebtAndCapitalLeaseObligations": 200.0},                  # totale (CMCSA)
                     {"SeniorNotes": 150.0, "SecuredDebt": 50.0},                # pezzi (DLR, BXP)
                     {"NotesPayable": 200.0, "UnsecuredDebt": 150.0}):           # NotesPayable e' gia' il totale (MAA)
            r = self._run(_retag(_company(), "LongTermDebt", rows))
            self.assertEqual(r["price"]["fv"], ref["price"]["fv"], rows)
            self.assertEqual(r["diag"]["debt"], 200.0, rows)

    def test_debt_not_read_inflates_value(self):
        d = _company()
        r = self._run(d[d["tag"] != "LongTermDebt"])
        self.assertEqual(r["diag"]["debt"], 0.0)
        self.assertEqual(r["price"]["fv"], self._run(_company())["price"]["fv"] + 200.0)

    def test_bank_return_on_equity_only(self):
        # obbligazioni 5000 contro patrimonio 600: per una banca il rendimento e' 100/600, per un'industria 100/5600
        d = _company()
        d.loc[d["tag"] == "LongTermDebt", "val"] = 5000.0
        bank = {x["k"]: x for x in self._run(d, sector="Financials", sub="Diversified Banks")["c"]}
        self.assertTrue(bank[3]["ok"])
        self.assertIn("equity, 10-year", bank[3]["th"])
        ind = {x["k"]: x for x in self._run(d)["c"]}
        self.assertFalse(ind[3]["ok"])

    def test_debt_above_value_is_expensive(self):
        # debito netto 4900 contro un valore dell'attivita' ~2400: ai soci non resta niente -> caro, non "n/a"
        d = _company()
        d.loc[d["tag"] == "LongTermDebt", "val"] = 5000.0
        r = self._run(d)
        self.assertEqual(r["price"]["v"], "expensive")
        self.assertFalse(r["c"][9]["ok"])
        self.assertNotEqual(r["verdict"], "n/a")

    def test_quality_decided_with_few_criteria(self):
        # banca con 3 criteri misurati ma il 3 gia' non superato (30/600 = 5%): fails, non n/a (BEN, L, RKT)
        d = _company(ni=30.0)
        d = d[d["tag"] != "WeightedAverageNumberOfDilutedSharesOutstanding"]
        r = self._run(d, sector="Financials", sub="Diversified Banks")
        self.assertLess(r["quality"]["measured"], 4)
        self.assertIn(3, r["quality"]["no"])
        self.assertEqual(r["quality"]["v"], "fails")

    def _value(self, d):
        A = SC._annual(SC._latest(d), SC._fy_ends(d))
        fys = list(A["ni"].index[-10:])
        return SC.value(A, SC._instant(SC._latest(d), fys), fys, 0.055)

    def test_cycle_base_from_margin(self):
        # ciclica cresciuta (MU): un anno in perdita -> non dimostra; base = margine mediano x ricavi medi 5 anni,
        # non la mediana della cassa (che tratterebbe l'azienda come quella piccola di 10 anni fa)
        d = _company()
        d.loc[(d["tag"] == "OperatingIncomeLoss") & (d["end"] == "2020-12-31"), "val"] = -100.0
        for i, y in enumerate(range(2015, 2025)):                 # ricavi e cassa raddoppiano ogni 3 anni circa
            for t in ("Revenues", "NetCashProvidedByUsedInOperatingActivities"):
                m = (d["tag"] == t) & (d["end"] == f"{y}-12-31")
                d.loc[m, "val"] = d.loc[m, "val"] * 1.25 ** i
        V = self._value(d)
        self.assertFalse(V["proven"])
        self.assertEqual(V["kind"], "margin")
        self.assertAlmostEqual(V["base"], V["mg_med"] * V["rev5"])
        self.assertGreater(V["base"], float(V["flows"].median()))   # piu' della mediana della cassa

    def test_cycle_base_keeps_cash_median_if_margin_negative(self):
        # APA: margine mediano negativo ma mediana della cassa positiva -> resta la mediana della cassa
        d = _company()
        d.loc[(d["tag"] == "OperatingIncomeLoss") & (d["end"] == "2020-12-31"), "val"] = -100.0
        cfo = d["tag"] == "NetCashProvidedByUsedInOperatingActivities"
        # cassa del proprietario = flusso operativo - 27.1: +400 su ricavi 10000 (+4%) e -10 su ricavi 50 (-20%)
        d.loc[cfo, "val"] = [427.1] * 5 + [17.1] * 5
        rev = d["tag"] == "Revenues"
        d.loc[rev, "val"] = [10000.0] * 5 + [50.0] * 5
        V = self._value(d)
        self.assertLess(V["mg_med"], 0)
        self.assertEqual(V["kind"], "cycle")
        self.assertEqual(V["base"], float(V["flows"].median()))

    def test_negative_capital_message(self):
        # patrimonio negativo e debito che non basta a compensarlo (VRSN): non "meno di 5 anni di dati"
        d = _company()
        d.loc[d["tag"] == "StockholdersEquity", "val"] = -1000.0
        c3 = self._run(d)["c"][2]
        self.assertIsNone(c3["ok"])
        self.assertIn("not positive in 10 of 10 years", c3["d"])


class TestCriteriaIndex(unittest.TestCase):
    def test_write_index(self):
        import json, os, tempfile
        out = {"BBB": {"quality": {"v": "good"}, "price": {"v": "cheap", "diff": -0.31}, "verdict": "closer look",
                       "profile": "steady"},
               "AAA": {"quality": {"v": "fails"}, "price": {"v": "n/a"}, "verdict": "exclude"}}
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "idx.json")
            self.assertEqual(SC.write_index(out, "2026-12-15", p), 2)
            with open(p, encoding="utf-8") as f:
                j = json.load(f)
        self.assertEqual(j["asof"], "2026-12-15")
        self.assertEqual(list(j["stocks"]), ["AAA", "BBB"])
        self.assertEqual(j["stocks"]["BBB"], {"q": "good", "p": "cheap", "d": -0.31, "v": "closer look", "pr": "steady"})
        self.assertIsNone(j["stocks"]["AAA"]["d"])


if __name__ == "__main__":
    unittest.main()
