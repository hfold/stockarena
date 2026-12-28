"""
test_data_freshness.py — Prezzi allineati prima di operare (17/11/2026).

Il 17/11 Yahoo ha risposto vuoto per SPY: data/etf_prices.csv riscritto con la sola intestazione, pagina NEWS e
brief del giorno saltati, nessun avviso. Qui: calendario NYSE (seduta attesa), stato dati (seduta mancante vs
festivo, titolo detenuto senza prezzo), recupero dei buchi di un singolo titolo nel price cache, riserva degli ETF.
Nessuna rete.
"""
import os
import tempfile
import unittest
from unittest import mock

import numpy as np
import pandas as pd

from src.collect import context_collector as cc
from src.orchestrate import data_status as ds
from src.rank import nyse_calendar as nc
from src.rank import price_cache


def _df(dates, **cols):
    return pd.DataFrame(cols, index=pd.to_datetime(dates))


class TestCalendarioNYSE(unittest.TestCase):
    def test_festivi_non_sono_sedute(self):
        for d in ["2026-11-26", "2026-12-25", "2026-07-03", "2026-09-07", "2027-03-26"]:
            self.assertFalse(nc.is_session(d), d)
        self.assertFalse(nc.is_session("2026-11-14"), "sabato")
        self.assertTrue(nc.is_session("2026-11-27"), "venerdi' dopo Thanksgiving: chiusura anticipata, ma seduta")

    def test_seduta_attesa(self):
        # giro delle 01:15 UTC di martedi' -> lunedi'; lunedi' mattina -> venerdi'
        self.assertEqual(nc.expected_session("2026-11-17 01:15").date().isoformat(), "2026-11-16")
        self.assertEqual(nc.expected_session("2026-11-16 08:30").date().isoformat(), "2026-11-13")
        # dopo Thanksgiving (26/11) la seduta attesa e' il 25
        self.assertEqual(nc.expected_session("2026-11-27 02:00").date().isoformat(), "2026-11-25")
        # a mercato aperto la seduta di oggi non e' ancora chiusa
        self.assertEqual(nc.expected_session("2026-11-17 18:00").date().isoformat(), "2026-11-16")
        self.assertEqual(nc.expected_session("2026-11-17 21:31").date().isoformat(), "2026-11-17")

    def test_chiusura_anticipata(self):
        """Vigilia di Natale 2026: chiude alle 13:00 ET (18:00 UTC) -> alle 19:00 UTC la seduta e' gia' chiusa."""
        self.assertEqual(nc.expected_session("2026-12-24 19:00").date().isoformat(), "2026-12-24")

    def test_anno_prossimo_coperto(self):
        """La libreria copre sempre ~un anno avanti: nessun aggiornamento a mano."""
        nxt = nc.next_session(pd.Timestamp.now() + pd.DateOffset(months=10))
        self.assertTrue(nc.is_session(nxt))

    def test_combacia_con_le_sedute_vere(self):
        """Le sedute del calendario sono ESATTAMENTE quelle del price cache (2025 e 2026)."""
        c = price_cache.load()
        if not len(c):
            self.skipTest("price cache assente")
        ix = set(c.index.normalize())
        for y in (2025, 2026):
            end = min(pd.Timestamp(f"{y}-12-31"), c.index.max())
            fer = {d for d in pd.bdate_range(f"{y}-01-01", end) if d not in ix}
            hol = {d for d in pd.bdate_range(f"{y}-01-01", end) if not nc.is_session(d)}
            self.assertEqual(fer, hol, f"{y}: feriali senza seduta nel cache != festivi del calendario")


class TestStatoDati(unittest.TestCase):
    def setUp(self):
        self.p = [mock.patch.object(ds, "_holders", return_value={"AAA": ["core"]}),
                  mock.patch.object(ds, "_orders", return_value={"BBB": [["smartevent", "buy"]]}),
                  mock.patch.object(ds, "_universe", side_effect=lambda c, h: sorted(c.columns))]
        for p in self.p:
            p.start()

    def tearDown(self):
        for p in self.p:
            p.stop()

    def test_allineato(self):
        c = _df(["2026-11-12", "2026-11-13", "2026-11-16"], AAA=[1, 2, 3.0], BBB=[1, 2, 3.0], CCC=[1, 2, 3.0])
        st = ds.build(now="2026-11-17 01:15", cache=c)
        self.assertEqual(st["status"], "ok")
        self.assertFalse(ds.need_recovery(st))

    def test_seduta_mancante(self):
        """IL CASO DA EVITARE: cache fermo al venerdi' il martedi' mattina -> ordini non validi."""
        c = _df(["2026-11-12", "2026-11-13"], AAA=[1, 2.0], BBB=[1, 2.0])
        st = ds.build(now="2026-11-17 01:15", cache=c)
        self.assertEqual(st["status"], "stale")
        self.assertEqual(st["missing_sessions"], ["2026-11-16"])
        self.assertTrue(ds.need_recovery(st))

    def test_festivo_non_e_un_buco(self):
        """Venerdi' 27/11 mattina: il cache al 25 e' giusto (26 Thanksgiving)."""
        c = _df(["2026-11-24", "2026-11-25"], AAA=[1, 2.0], BBB=[1, 2.0])
        st = ds.build(now="2026-11-27 01:15", cache=c)
        self.assertEqual(st["status"], "ok")

    def test_titolo_detenuto_senza_prezzo(self):
        c = _df(["2026-11-12", "2026-11-13", "2026-11-16"], AAA=[1, 2, np.nan], BBB=[1, 2, 3.0], CCC=[1, 2, np.nan])
        st = ds.build(now="2026-11-17 01:15", cache=c)
        self.assertEqual(st["status"], "warning")
        self.assertEqual([(h["ticker"], h["where"]) for h in st["holes"]], [("AAA", "held"), ("CCC", "other")])
        self.assertTrue(ds.need_recovery(st))

    def _edgar(self, cp, now):
        """build() con un checkpoint EDGAR finto."""
        c = _df(["2026-11-27", "2026-11-30", "2026-12-01"], AAA=[1, 2, 3.0], BBB=[1, 2, 3.0])
        real = ds.data
        with tempfile.TemporaryDirectory() as d:
            f = os.path.join(d, "edgar_checkpoint.json")
            with open(f, "w") as fh:
                fh.write('{"last_processed_date": "%s"}' % cp)
            with mock.patch.object(ds, "data", side_effect=lambda n: f if n == "edgar_checkpoint.json" else real(n)):
                return ds.build(now=now, cache=c)

    def test_indice_edgar_mancato(self):
        """02/12: il giro delle 01:15 UTC partiva prima dell'indice EDGAR del 1/12 (esce alle ~03:02 UTC): prezzi a
        posto ma depositi mancanti -> il giro di recupero deve ripartire."""
        st = self._edgar("2026-11-30", "2026-12-02 07:00")
        self.assertEqual(st["status"], "ok")
        self.assertTrue(st["edgar_behind"])
        self.assertTrue(ds.need_recovery(st))

    def test_indice_edgar_letto(self):
        st = self._edgar("2026-12-01", "2026-12-02 07:00")
        self.assertFalse(st["edgar_behind"])
        self.assertFalse(ds.need_recovery(st))

    def test_buco_fuori_portafoglio_non_ferma(self):
        c = _df(["2026-11-12", "2026-11-13", "2026-11-16"], AAA=[1, 2, 3.0], BBB=[1, 2, 3.0], CCC=[1, 2, np.nan])
        st = ds.build(now="2026-11-17 01:15", cache=c)
        self.assertEqual(st["status"], "ok")
        self.assertFalse(ds.need_recovery(st))


class TestBuchiSingoliTitoli(unittest.TestCase):
    def test_rilevati_solo_se_il_mercato_ha_il_dato(self):
        c = _df(["2026-11-10", "2026-11-11", "2026-11-12", "2026-11-13", "2026-11-16"],
                AAA=[1, 1, 1, np.nan, 1.0], BBB=[1, 1, 1, 1, 1.0], CCC=[1, 1, 1, 1, 1.0], DDD=[1, 1, 1, 1, 1.0],
                EEE=[1, 1, 1, 1, 1.0], NEW=[np.nan, np.nan, np.nan, np.nan, 5.0], DEAD=[1, 1, np.nan, np.nan, np.nan])
        h = price_cache._single_holes(c, ["AAA", "BBB", "CCC", "DDD", "EEE", "NEW", "DEAD"])
        self.assertEqual(h, {"AAA": ["2026-11-13"], "DEAD": ["2026-11-12", "2026-11-13", "2026-11-16"]})

    def test_riempito_dal_download_singolo(self):
        c = _df(["2026-11-11", "2026-11-12", "2026-11-13", "2026-11-16"],
                AAA=[1, 1, 1, np.nan], BBB=[1, 1, 1, 1.0])
        with mock.patch.object(price_cache, "_download", return_value=_df(["2026-11-16"], AAA=[7.0])), \
             mock.patch.object(price_cache, "_intraday_close", return_value={}):
            out = price_cache._fill_single_holes(c, ["AAA", "BBB"], verbose=False)
        self.assertEqual(out.at[pd.Timestamp("2026-11-16"), "AAA"], 7.0)

    def test_poi_dall_intraday(self):
        c = _df(["2026-11-11", "2026-11-12", "2026-11-13", "2026-11-16"],
                AAA=[1, 1, 1, np.nan], BBB=[1, 1, 1, 1.0])
        with mock.patch.object(price_cache, "_download", return_value=pd.DataFrame()), \
             mock.patch.object(price_cache, "_intraday_close", return_value={"AAA": 8.0}):
            out = price_cache._fill_single_holes(c, ["AAA", "BBB"], verbose=False)
        self.assertEqual(out.at[pd.Timestamp("2026-11-16"), "AAA"], 8.0)


class TestSeduteSaltate(unittest.TestCase):
    """24/11: il giro del 21 non e' andato in porto; al giro dopo il cache ha recuperato il 20 ma il ranking
    del 20 non c'era e il test sui buchi bloccava tutti i giri successivi. Ora il buco si registra da solo."""

    def test_buco_registrato_da_append(self):
        from src.rank import ranking_history as rh
        with tempfile.TemporaryDirectory() as d:
            gaps, hist = os.path.join(d, "gaps.csv"), os.path.join(d, "hist.csv")
            pd.DataFrame({"date": ["2026-11-18", "2026-11-19"], "ticker": ["AAA", "AAA"], "rank": [1, 1]}).to_csv(hist, index=False)
            rk = pd.DataFrame({"ticker": ["AAA"], "rank": [1]})
            with mock.patch.object(rh, "GAPS", gaps), mock.patch.object(rh, "HISTORY", hist):
                rh.append(rk, day="2026-11-24", verbose=False)       # 20 e 23 senza ranking
                self.assertEqual(rh.load_gaps(), {"2026-11-20", "2026-11-23"})
                rh.append(rk, day="2026-11-25", verbose=False)       # niente di nuovo
                self.assertEqual(rh.load_gaps(), {"2026-11-20", "2026-11-23"})
                self.assertEqual(sorted(pd.read_csv(hist)["date"].unique()),
                                 ["2026-11-18", "2026-11-19", "2026-11-24", "2026-11-25"])

    def test_sito_sa_la_seduta_attesa(self):
        """data_status.json porta le sedute successive (apertura e 'pronta'): se i giri si fermano il sito
        ricalcola da solo la seduta attesa. Thanksgiving salta, il venerdi' dopo chiude alle 13 ET."""
        cal = nc.upcoming("2026-11-25", 3)
        self.assertEqual([c["s"] for c in cal], ["2026-11-25", "2026-11-27", "2026-11-30"])
        self.assertEqual(cal[1]["ready"], "2026-11-27T18:30:00Z")
        self.assertEqual(cal[0]["open"], "2026-11-25T14:30:00Z")


class TestRecuperoRanking(unittest.TestCase):
    """24/11: una seduta saltata va RIFATTA (ranking compreso), non solo registrata come buco."""

    def test_rifa_le_sedute_mancanti_con_la_loro_data(self):
        from src.rank import big_movers as bm
        from src.rank import factor_ranking as fr
        from src.rank import factor_raw_history as frh
        from src.rank import ranking_history as rh
        idx = pd.bdate_range("2025-01-01", "2026-11-24")
        idx = idx[idx != "2026-11-26"]
        prices = pd.DataFrame({"AAA": np.linspace(10, 20, len(idx)), "BBB": np.linspace(30, 25, len(idx))}, index=idx)
        raw = pd.DataFrame({"ticker": ["AAA", "BBB"], "marketCap": [1e9, 2e9], "price": [20.0, 25.0],
                            "target_price": [22.0, 30.0]})
        seen = []

        def fake_rank(const, raw_d, fund, asof=None, verbose=True):
            seen.append((asof.strftime("%Y-%m-%d"), round(float(raw_d.set_index("ticker").at["AAA", "price"]), 4)))
            df = pd.DataFrame({"ticker": ["AAA", "BBB"], "rank": [1, 2], "score_100": [60.0, 50.0]})
            return df, ["ticker", "rank", "score_100"]
        with tempfile.TemporaryDirectory() as d:
            hist = os.path.join(d, "h.csv")
            pd.DataFrame({"date": ["2026-11-18", "2026-11-19"] * 2, "ticker": ["AAA", "AAA", "BBB", "BBB"],
                          "rank": [1, 1, 2, 2], "score_100": [60.0, 60.0, 50.0, 50.0]}).to_csv(hist, index=False)
            with mock.patch.object(rh, "HISTORY", hist), mock.patch.object(rh, "GAPS", os.path.join(d, "g.csv")),                     mock.patch.object(bm, "HISTORY", os.path.join(d, "b.csv")),                     mock.patch.object(fr, "REBUILT", os.path.join(d, "r.csv")), mock.patch.object(fr, "rank", fake_rank), \
                    mock.patch.object(frh, "DIR", d):
                done = fr.rebuild_missing(pd.DataFrame(), raw, prices=prices, fund=pd.DataFrame(), verbose=False)
                self.assertEqual(done, ["2026-11-20", "2026-11-23"])          # il 24 e' il ranking di oggi
                self.assertEqual([x[0] for x in seen], done)
                self.assertAlmostEqual(seen[0][1], prices.at[pd.Timestamp("2026-11-20"), "AAA"], 4)  # prezzo di quel giorno
                self.assertEqual(sorted(rh.load()["date"].dt.strftime("%Y-%m-%d").unique()),
                                 ["2026-11-18", "2026-11-19", "2026-11-20", "2026-11-23"])
                self.assertEqual(list(pd.read_csv(fr.REBUILT)["date"]), done)
                self.assertEqual(rh.load_gaps(), set())                      # nessun buco: rifatte
                self.assertEqual(fr.rebuild_missing(pd.DataFrame(), raw, prices=prices, fund=pd.DataFrame(),
                                                    verbose=False), [])     # seconda volta: niente


class TestSplitFuoriData(unittest.TestCase):
    """24/11, SNDK 8:1: Yahoo data lo split al 20/11 ma aveva gia' rettificato 18 e 19; il cache incrementale
    aveva il 17 a 797$ e dal 18 97$ -> momentum e upside a 2 il 19 (glitch nello storico, giri bloccati)."""

    def test_salto_prima_della_data_dello_split(self):
        idx = pd.bdate_range("2026-11-02", "2026-11-19")
        px = np.linspace(900, 800, len(idx))
        px[idx >= "2026-11-18"] /= 8                      # gia' rettificato da Yahoo dal 18
        cache = pd.DataFrame({"SNDK": px, "AAA": np.linspace(50, 52, len(idx))}, index=idx)
        spl = pd.Series([8.0], index=pd.DatetimeIndex(["2026-11-20 09:30"]).tz_localize("America/New_York"))
        with tempfile.TemporaryDirectory() as d,                 mock.patch.object(price_cache, "FIXES", os.path.join(d, "fx.csv")),                 mock.patch.object(price_cache.yf, "Ticker") as T:
            T.return_value.splits = spl
            out = price_cache.fix_splits(cache.copy(), verbose=False)
            r = out["SNDK"].pct_change().dropna()
            self.assertLess(r.abs().max(), 0.05)          # serie continua
            self.assertAlmostEqual(out["SNDK"].iloc[-1], px[-1])   # le sedute rettificate non si toccano
            self.assertEqual(list(price_cache.load_fixes()["date"]), ["2026-11-18"])
            T.assert_called_once_with("SNDK")              # solo il titolo col salto


class TestEtfRiserva(unittest.TestCase):
    """collect_etfs: Yahoo vuoto su SPY non deve piu' svuotare data/etf_prices.csv."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        idx = pd.bdate_range("2020-01-01", periods=1200)
        self.old = pd.DataFrame({t: np.arange(1200) + 100.0 for t in ["SPY", "XLK", "SHY"]}, index=idx)
        self.old.index.name = "date"
        self.path = os.path.join(self.dir, "etf_prices.csv")
        self.old.to_csv(self.path)
        new_idx = idx.append(pd.DatetimeIndex([idx[-1] + pd.offsets.BDay(1)]))
        self.full = pd.DataFrame({t: np.arange(1201) + 100.0 for t in ["SPY", "XLK", "SHY"]}, index=new_idx)

    def _run(self, bad, cache):
        full = self.full

        def fake(t, **k):
            ts = [t] if isinstance(t, str) else list(t)
            d = full.reindex(columns=ts).copy()
            for x in ts:
                if x in bad:
                    d[x] = np.nan
            return pd.concat({"Close": d}, axis=1)
        with mock.patch.object(cc, "SECTOR_ETF", {"Tech": "XLK"}), mock.patch.object(cc, "MARKET_ETF", ["SPY", "SHY"]), \
             mock.patch.object(cc, "data", side_effect=lambda n: self.path), \
             mock.patch("yfinance.download", side_effect=fake), mock.patch.object(cc.time, "sleep"), \
             mock.patch.object(price_cache, "load", return_value=cache):
            return cc.collect_etfs()

    def test_spy_dal_price_cache(self):
        cache = self.full[["SPY", "XLK"]] * 1.001
        self._run({"SPY"}, cache)
        e = pd.read_csv(self.path, index_col=0, parse_dates=True)
        self.assertEqual(len(e), 1201)
        self.assertAlmostEqual(e["SPY"].iloc[-1], self.full["SPY"].iloc[-1] * 1.001, places=3)

    def test_tutto_vuoto_e_niente_cache_tiene_il_file(self):
        with self.assertRaises(RuntimeError):
            self._run({"SPY", "XLK", "SHY"}, pd.DataFrame())
        e = pd.read_csv(self.path, index_col=0, parse_dates=True)
        self.assertEqual(len(e), 1200, "lo storico non si tocca")

    def test_mai_all_indietro(self):
        """02/12: storico gia' alla seduta nuova, Yahoo senza SPY e le altre serie un giorno indietro -> il file non
        deve perdere la seduta (la pagina NEWS aggiornava quella del giorno prima)."""
        self.full.to_csv(self.path)                       # storico: 1201 sedute
        self.full = self.full.iloc[:-1]                   # Yahoo: fino alla 1200
        with self.assertRaises(RuntimeError):
            self._run({"SPY"}, self.full[["SPY", "XLK"]])
        e = pd.read_csv(self.path, index_col=0, parse_dates=True)
        self.assertEqual(len(e), 1201, "la seduta gia' presente resta")


class TestMacroFerme(unittest.TestCase):
    """27/12: dal 10/12 FRED non rispondeva e le serie macro restavano ferme senza che nulla lo dicesse."""

    def _run(self, daily_last, monthly_last, now):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "macro"))
            rows = [(daily_last, s, 1.0) for s in ds.MACRO_DAILY]
            pd.DataFrame(rows, columns=["date", "series", "value"]).to_csv(os.path.join(d, "macro_fred.csv"), index=False)
            idx = pd.date_range("2026-01-31", monthly_last, freq="ME")
            pd.DataFrame({s: 1.0 for s in ds.MACRO_MONTHLY}, index=idx).to_csv(os.path.join(d, "macro", "monthly.csv"),
                                                                              index_label="date")
            with mock.patch.object(ds, "data", side_effect=lambda n: os.path.join(d, n)):
                return ds.macro_stale(pd.Timestamp(now, tz="UTC"))

    def test_aggiornate(self):
        self.assertEqual(self._run("2026-12-24", "2026-11-30", "2026-12-27 04:00"), [])

    def test_giornaliere_ferme_dal_10_12(self):
        out = self._run("2026-12-09", "2026-11-30", "2026-12-27 04:00")
        self.assertEqual(sorted(x["series"] for x in out), sorted(ds.MACRO_DAILY))
        self.assertEqual(out[0]["last"], "2026-12-09")

    def test_mensile_attesa_dopo_meta_mese(self):
        self.assertEqual(self._run("2027-01-08", "2026-11-30", "2027-01-10 04:00"), [])      # dicembre non ancora uscito
        out = self._run("2027-01-18", "2026-11-30", "2027-01-21 04:00")                   # dicembre doveva esserci
        self.assertEqual(sorted(x["series"] for x in out), sorted(ds.MACRO_MONTHLY))

    def test_nell_avviso_telegram(self):
        m = [{"series": "DFF", "label": "Fed funds (daily)", "last": "2026-12-09", "expected": "2026-12-20"}]
        self.assertIsNone(ds.gaps_alert([], "2026-12-27"))
        a = ds.gaps_alert([], "2026-12-27", None, m)
        self.assertIn("MACRO DATA (FRED) NOT UPDATED", a)
        self.assertIn("2026-12-09", a)


if __name__ == "__main__":
    unittest.main()
