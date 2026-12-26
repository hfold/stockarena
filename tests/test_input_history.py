"""
test_input_history.py — Storico degli ingressi del ranking (data/history/, 04/12/2026).

Copre: composizione con entrate/uscite ripercorribile a una data, dati di mercato per seduta con i prezzi di fine
anno ricomposti, fondamentali salvati solo quando cambiano, rilancio della stessa seduta che sostituisce invece di
duplicare, prezzi passati riscritti raggruppati per fattore (split = una riga), date dei risultati viste una volta,
pesi dei politici a una data (solo depositi fino a quel giorno). Niente rete: tutto in una cartella temporanea.
"""
import json
import os
import tempfile
import unittest
import unittest.mock as mock

import numpy as np
import pandas as pd

from src.collect import input_history as ih


def _const(*syms, sector="Industrials"):
    return pd.DataFrame([{"Symbol": s, "Security": s + " Inc", "GICS Sector": sector, "GICS Sub-Industry": "x",
                          "Headquarters Location": "NY", "Date added": "2000-01-01", "CIK": "1", "Founded": "1900"}
                         for s in syms])


def _raw(px: dict, upside=0.1):
    return pd.DataFrame([{"ticker": t, "marketCap": p * 1e9, "price": p, "target_price": p * (1 + upside),
                          "n_analysts": 10, "upside": upside, "momentum_12m": 0.1, "momentum_6m": 0.05,
                          "mom_ewma": 0.02, "volatility": 0.2, "max_drawdown": -0.1,
                          "price_by_year": json.dumps({"2024": 50.0, "2025": 60.0, "2026": p}),
                          "fetched_at": "2026-12-04"} for t, p in px.items()])


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = self.tmp.name
        self.p = [mock.patch.object(ih, "DIR", d)] + [
            mock.patch.object(ih, k, os.path.join(d, f)) for k, f in (
                ("MEMBERSHIP", "m.csv"), ("PRICE_BY_YEAR", "pby.csv"), ("FUND_CHANGES", "f.csv"),
                ("POL_WEIGHTS", "w.csv"), ("REVISIONS", "r.csv"), ("EARNINGS", "e.csv"),
                ("ERRORS", "errors.json"), ("LOST", "lost.csv"))]
        for p in self.p:
            p.start()

    def tearDown(self):
        for p in self.p:
            p.stop()
        self.tmp.cleanup()


class TestComposizione(Base):
    def test_entrate_uscite_e_cambi(self):
        ih.record_membership(_const("AAA", "BBB"), "2026-12-01")
        ih.record_membership(_const("AAA", "CCC"), "2026-12-02")             # esce BBB, entra CCC
        c3 = _const("AAA", "CCC")
        c3.loc[0, "GICS Sector"] = "Energy"
        ih.record_membership(c3, "2026-12-03")                                # AAA cambia settore
        log = pd.read_csv(ih.MEMBERSHIP)
        self.assertEqual(log.groupby("event").size().to_dict(), {"start": 2, "in": 1, "out": 1, "change": 1})
        self.assertEqual(sorted(ih.members_on("2026-12-01")["Symbol"]), ["AAA", "BBB"])
        self.assertEqual(sorted(ih.members_on("2026-12-02")["Symbol"]), ["AAA", "CCC"])
        m3 = ih.members_on("2026-12-05").set_index("Symbol")
        self.assertEqual(m3.loc["AAA", "GICS Sector"], "Energy")
        self.assertIsNone(ih.members_on("2026-11-30"))                       # prima del registro

    def test_stessa_seduta_sostituisce(self):
        ih.record_membership(_const("AAA"), "2026-12-01")
        ih.record_membership(_const("AAA", "BBB"), "2026-12-02")
        ih.record_membership(_const("AAA", "BBB"), "2026-12-02")              # rilancio: nessun doppione
        ih.record_membership(_const("AAA"), "2026-12-02")                     # rilancio con dati diversi
        log = pd.read_csv(ih.MEMBERSHIP)
        self.assertEqual(len(log), 1)
        self.assertEqual(sorted(ih.members_on("2026-12-02")["Symbol"]), ["AAA"])


class TestMercato(Base):
    def test_seduta_e_prezzi_fine_anno(self):
        with mock.patch.object(ih, "market_path", lambda y: os.path.join(self.tmp.name, f"market_{y}.csv")):
            ih.record_market(_raw({"AAA": 100.0, "BBB": 20.0}), "2026-12-01")
            ih.record_market(_raw({"AAA": 101.0, "BBB": 21.0}, upside=0.2), "2026-12-02")
            ih.record_market(_raw({"AAA": 102.0, "BBB": 22.0}, upside=0.3), "2026-12-02")   # rilancio
            m = ih.market_on("2026-12-02").set_index("ticker")
            self.assertAlmostEqual(m.loc["AAA", "upside"], 0.3)
            self.assertAlmostEqual(ih.market_on("2026-12-01").set_index("ticker").loc["BBB", "price"], 20.0)
            # l'anno in corso e' il prezzo del giorno; i passati si salvano solo quando cambiano
            self.assertEqual(json.loads(m.loc["AAA", "price_by_year"]), {"2024": 50.0, "2025": 60.0, "2026": 102.0})
            self.assertEqual(len(pd.read_csv(ih.PRICE_BY_YEAR)), 2)
            self.assertEqual(len(pd.read_csv(os.path.join(self.tmp.name, "market_2026.csv"))), 4)
            self.assertIsNone(ih.market_on("2026-12-03"))


class TestFondamentali(Base):
    def test_solo_righe_cambiate(self):
        f = pd.DataFrame({"ticker": ["AAA", "BBB"], "revenue_ttm": [1e9, 2e9], "eps_ttm": [1.5, np.nan],
                          "fetched_at": ["2026-12-01"] * 2})
        self.assertEqual(ih.record_fundamentals(f, "2026-12-01"), 2)
        f2 = f.assign(fetched_at="2026-12-02")                               # solo la data di download
        self.assertEqual(ih.record_fundamentals(f2, "2026-12-02"), 0)
        f3 = f2.copy()
        f3.loc[1, "eps_ttm"] = 2.0
        self.assertEqual(ih.record_fundamentals(f3, "2026-12-03"), 1)
        self.assertTrue(np.isnan(ih.fundamentals_on("2026-12-02").set_index("ticker").loc["BBB", "eps_ttm"]))
        self.assertEqual(ih.fundamentals_on("2026-12-03").set_index("ticker").loc["BBB", "eps_ttm"], 2.0)
        self.assertEqual(ih.record_fundamentals(f3, "2026-12-03"), 1)        # rilancio: sostituisce
        self.assertEqual(len(pd.read_csv(ih.FUND_CHANGES)), 3)


class TestPrezziRiscritti(Base):
    def test_split_una_riga_e_buco_riempito(self):
        ix = pd.to_datetime(["2026-11-25", "2026-11-26", "2026-11-27", "2026-11-30"])
        old = pd.DataFrame({"AAA": [100.0, 102.0, 104.0, 26.0], "BBB": [10.0, np.nan, 10.2, 10.3],
                            "CCC": [5.0, 5.0, 5.0, 5.0]}, index=ix)
        new = old.copy()
        new.loc[ix[:3], "AAA"] = old.loc[ix[:3], "AAA"] / 4                   # split 4:1 sistemato
        new.loc[ix[1], "BBB"] = 10.1                                            # buco riempito
        new.loc[ix[3], "CCC"] = 5.0000001                                       # arrotondamento: ignorato
        r = ih.revisions("prices_daily", old, new, found_on="2026-11-30")
        self.assertEqual(len(r), 2)
        a = r[r["ticker"] == "AAA"].iloc[0]
        self.assertEqual((a["kind"], a["date_from"], a["date_to"], a["n"]), ("changed", "2026-11-25", "2026-11-27", 3))
        self.assertAlmostEqual(a["factor"], 0.25)
        self.assertEqual(r[r["ticker"] == "BBB"].iloc[0]["kind"], "filled")
        self.assertEqual(ih.log_revisions("prices_daily", old, new, verbose=False), 2)
        self.assertEqual(ih.log_revisions("prices_daily", new, new, verbose=False), 0)

    def test_dividendo_su_tutta_la_storia(self):
        ix = pd.date_range("2026-01-01", periods=50, freq="B")
        old = pd.DataFrame({"DIA": np.linspace(400, 450, 50)}, index=ix)
        r = ih.revisions("etf_prices", old, old * 0.99889)
        self.assertEqual(len(r), 1)
        self.assertEqual(r.iloc[0]["n"], 50)


class TestDateRisultati(Base):
    def test_viste_una_volta(self):
        e = pd.DataFrame({"ticker": ["AAA", "AAA"], "date": ["2026-10-20", "2027-01-25"], "kind": ["past", "next"]})
        self.assertEqual(ih.log_earnings(e, seen_on="2026-12-01"), 2)
        self.assertEqual(ih.log_earnings(e, seen_on="2026-12-02"), 0)
        e2 = e.copy()
        e2.loc[1, "date"] = "2027-01-28"                                       # la data attesa si sposta
        self.assertEqual(ih.log_earnings(e2, seen_on="2026-12-03"), 1)
        log = pd.read_csv(ih.EARNINGS)
        self.assertEqual(list(log[log["kind"] == "next"]["date"]), ["2027-01-25", "2027-01-28"])


class TestPesiPolitici(Base):
    def test_a_una_data(self):
        ih.record_weights("2026-12-01", {"Rep A": {"weight": 1.2, "best_tf": "1m", "best_alpha": 3.0}})
        ih.record_weights("2026-12-02", {})                                    # nessun ammesso: seduta segnata
        self.assertEqual(ih.weights_on("2026-12-01")["Rep A"]["weight"], 1.2)
        self.assertEqual(ih.weights_on("2026-12-02"), {})
        self.assertIsNone(ih.weights_on("2026-12-03"))

    def test_compute_senza_senno_di_poi(self):
        """Un deposito arrivato DOPO la data non conta, e nemmeno i prezzi successivi."""
        from src.collect import congress_stats
        days = pd.bdate_range("2026-01-01", "2026-12-31")
        px = pd.DataFrame({"SPY": np.linspace(100, 110, len(days)), "AAA": np.linspace(10, 30, len(days))},
                          index=days)
        trades = pd.DataFrame([{"filer": "Rep A", "ticker": "AAA", "type": "P", "txn_date": f"2026-0{m}-01",
                                "filed_date": f"2026-0{m}-05", "amount_mid": "8000", "docid": str(m)}
                               for m in range(1, 9)])
        path = os.path.join(self.tmp.name, "ct.csv")
        trades.to_csv(path, index=False)
        with mock.patch.object(congress_stats, "TRADES", path):
            early = congress_stats.compute(px, asof="2026-02-10")
            late = congress_stats.compute(px, asof="2026-12-01")
        self.assertEqual(len(early["per_trade"]), 2)                          # depositi di gennaio e febbraio
        self.assertEqual(len(late["per_trade"]), 8)
        p_asof = round(float(px.loc[:"2026-02-10", "AAA"].iloc[-1]), 2)
        for t in early["per_trade"]:
            self.assertLessEqual(t["filed_date"], "2026-02-10")
            self.assertEqual(t["now_price"], p_asof)                            # prezzi fino a quel giorno
            self.assertIsNone(t["rets"]["3m"])                                   # finestra non ancora conclusa


class TestRecupero(Base):
    """Seduta rimasta senza fotografia: il giro dopo la ricostruisce dalla versione in git."""

    def test_seduta_saltata_in_mezzo(self):
        """02/12 saltata: BBB esce il 02 e rientra il 03. Registrato il 03 contro il 01 non risultava nessun
        cambiamento; dopo l'inserimento il 03 deve dire che BBB e' rientrato."""
        ih.record_membership(_const("AAA", "BBB"), "2026-12-01")
        ih.record_membership(_const("AAA", "BBB"), "2026-12-03")
        ih._insert_day(ih.MEMBERSHIP, "2026-12-02", _const("AAA"), ih.record_membership, ih.members_on_log,
                       {"2026-12-03"})
        self.assertEqual(sorted(ih.members_on("2026-12-02")["Symbol"]), ["AAA"])
        self.assertEqual(sorted(ih.members_on("2026-12-03")["Symbol"]), ["AAA", "BBB"])
        self.assertEqual(sorted(ih.members_on("2026-12-01")["Symbol"]), ["AAA", "BBB"])

    def test_fondamentali_saltati(self):
        f = pd.DataFrame({"ticker": ["AAA"], "eps_ttm": [1.0], "fetched_at": ["x"]})
        ih.record_fundamentals(f, "2026-12-01")
        ih.record_fundamentals(f, "2026-12-03")
        ih._insert_day(ih.FUND_CHANGES, "2026-12-02", ih._str(f.assign(eps_ttm=2.0)), ih.record_fundamentals,
                       ih._fund_state, {"2026-12-03"})
        on = lambda d: ih.fundamentals_on(d).set_index("ticker").loc["AAA", "eps_ttm"]
        self.assertEqual((on("2026-12-01"), on("2026-12-02"), on("2026-12-03")), (1.0, 2.0, 1.0))

    def test_recover_missing(self):
        from src.rank import factor_ranking as fr
        files = {os.path.basename(fr.RAW_CACHE): _raw({"AAA": 100.0}, upside=0.4),
                 os.path.basename(fr.CONSTITUENTS): _const("AAA"),
                 os.path.basename(fr.FUNDAMENTALS_CACHE): pd.DataFrame({"ticker": ["AAA"], "eps_ttm": [3.0]})}
        mp = lambda y: os.path.join(self.tmp.name, f"market_{y}.csv")
        with mock.patch.object(ih, "market_path", mp), \
             mock.patch.object(ih, "missing_days", return_value=["2026-12-02", "2026-12-05"]), \
             mock.patch.object(ih, "_deepen"), \
             mock.patch.object(ih, "_by_session", return_value=[("2026-12-02", "abc")]), \
             mock.patch.object(ih, "_at", side_effect=lambda h, rel, **k: files[os.path.basename(rel)].copy()), \
             mock.patch.object(ih, "record_weights") as rw, \
             mock.patch.object(ih, "market_days", return_value=set()):
            done = ih.recover_missing(today="2026-12-06", verbose=False)
            self.assertEqual(done, ["2026-12-02"])                              # il 05 non ha versione in git
            m = ih.market_on("2026-12-02")
        self.assertAlmostEqual(m.iloc[0]["upside"], 0.4)
        self.assertEqual(list(ih.members_on("2026-12-02")["Symbol"]), ["AAA"])
        self.assertEqual(ih.fundamentals_on("2026-12-02").iloc[0]["eps_ttm"], 3.0)
        self.assertEqual(pd.read_csv(ih.FUND_CHANGES)["source"].tolist(), ["git"])
        rw.assert_called_once_with("2026-12-02", source="git")
        # il 05 e' perso: segnato una volta, scoperto il 06
        self.assertEqual(pd.read_csv(ih.LOST, dtype=str)[["date", "found_on"]].values.tolist(),
                         [["2026-12-05", "2026-12-06"]])

    def test_git_non_scaricato_non_e_perso(self):
        """Se su GitHub la storia git non si scarica, la seduta non trovata NON va tra le perse: si riprova."""
        with mock.patch.object(ih, "missing_days", return_value=["2026-12-02"]), \
             mock.patch.object(ih, "_by_session", return_value=[]), \
             mock.patch.object(ih, "_git", return_value=b"true"), \
             mock.patch.object(ih.subprocess, "run", return_value=mock.Mock(returncode=1, stderr=b"denied")):
            self.assertEqual(ih.recover_missing(today="2026-12-03", verbose=False), [])
        self.assertFalse(os.path.exists(ih.LOST))
        self.assertIn("git history not downloaded", ih._errors()["recovery"]["error"])
        with mock.patch.object(ih, "missing_days", return_value=["2026-12-02"]):
            self.assertTrue(any("recovery from git failed" in x for x in ih.issues("2026-12-03")))

    def test_mancanti_esclude_rifatte_e_oggi(self):
        h = pd.DataFrame({"date": pd.to_datetime(["2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04"])})
        reb = os.path.join(self.tmp.name, "reb.csv")
        pd.DataFrame({"date": ["2026-12-03"]}).to_csv(reb, index=False)
        from src.rank import ranking_history
        with mock.patch.object(ranking_history, "load", return_value=h), \
             mock.patch.object(ih, "market_days", return_value={"2026-12-01"}), \
             mock.patch.object(ih, "data", return_value=reb):
            self.assertEqual(ih.missing_days("2026-12-04"), ["2026-12-02"])


class TestSegnalazioni(Base):
    """Errori del registro -> testo per /gaps e /gapsalert (input_history.issues), tolti al primo giro riuscito."""

    def test_errori_e_sedute(self):
        with mock.patch.object(ih, "missing_days", return_value=[]):
            self.assertEqual(ih.issues("2026-12-03"), [])
            ih.note("revisions:etf_prices", ValueError("disk full"), "2026-12-03")
            ih.note("earnings", "timeout", "2026-12-03")
            i = ih.issues("2026-12-03")
            self.assertEqual(len(i), 2)
            self.assertTrue(any("etf_prices" in x and "disk full" in x for x in i))
            self.assertTrue(any("earnings dates" in x for x in i))
            ih.note("earnings")                                                 # giro riuscito: tolto
            ih.note("revisions:etf_prices")
            self.assertEqual(ih.issues("2026-12-03"), [])
            self.assertFalse(os.path.exists(ih.ERRORS))
        with mock.patch.object(ih, "missing_days", return_value=["2026-12-02"]):
            ih.note("snapshot", KeyError("price"), "2026-12-02")
            i = ih.issues("2026-12-03")
            self.assertEqual(len(i), 1)
            self.assertIn("2026-12-02", i[0])
            self.assertIn("retries them from git", i[0])

    def test_perse_solo_la_sera_della_scoperta(self):
        pd.DataFrame({"date": ["2026-11-20"], "found_on": ["2026-12-03"], "note": ["x"]}).to_csv(ih.LOST, index=False)
        with mock.patch.object(ih, "missing_days", return_value=[]):
            self.assertIn("LOST", ih.issues("2026-12-03")[0])
            self.assertEqual(ih.issues("2026-12-04"), [])

    def test_record_day_segna_e_toglie_l_errore(self):
        with mock.patch.object(ih, "recover_missing"), \
             mock.patch.object(ih, "record_membership", side_effect=OSError("read-only")):
            with self.assertRaises(OSError):
                ih.record_day("2026-12-03", const=_const("AAA"), raw=_raw({"AAA": 1.0}), fund=None, verbose=False)
        self.assertIn("read-only", ih._errors()["snapshot"]["error"])
        mp = lambda y: os.path.join(self.tmp.name, f"market_{y}.csv")
        with mock.patch.object(ih, "recover_missing"), mock.patch.object(ih, "market_path", mp), \
             mock.patch.object(ih, "record_weights", return_value=0):
            ih.record_day("2026-12-03", const=_const("AAA"), raw=_raw({"AAA": 1.0}),
                          fund=pd.DataFrame({"ticker": ["AAA"], "eps_ttm": [1.0]}), verbose=False)
        self.assertFalse(os.path.exists(ih.ERRORS))


if __name__ == "__main__":
    unittest.main()
