import io
import json
import os
import unittest
import zipfile

import numpy as np
import pandas as pd

from src.macro import regimes


def _monthly(n=60, start="2000-01-31"):
    idx = pd.date_range(start, periods=n, freq="ME")
    base = {c: np.full(n, 100.0) for c in ("CPIAUCSL", "CPILFESL", "INDPRO", "PAYEMS")}
    m = pd.DataFrame(base, index=idx)
    for c, v in (("UNRATE", 5.0), ("FEDFUNDS", 3.0), ("GS10", 4.0), ("TB3MS", 3.0), ("BAA", 6.0),
                 ("WTISPLC", 50.0), ("USD", 100.0), ("GOLD", 1000.0), ("USREC", 0.0)):
        m[c] = v
    return m


class TestFasi(unittest.TestCase):
    def test_quadranti_e_isteresi(self):
        m = _monthly(72)
        n = len(m)
        # produzione: forte salita nei primi 36 mesi, poi forte discesa
        ip = np.concatenate([100 * 1.006 ** np.arange(36) ** 1.3, np.zeros(n - 36)])
        for k in range(36, n):
            ip[k] = ip[k - 1] * 0.99
        m["INDPRO"] = ip
        # prezzi: accelerazione continua (inflazione in salita)
        m["CPIAUCSL"] = 100 * np.exp(np.cumsum(np.linspace(0.001, 0.012, n)))
        f = regimes.features(m)
        ph = f["phase"].dropna()
        self.assertTrue(len(ph))
        self.assertTrue(set(ph.unique()) <= {1, 2, 3, 4})
        # crescita in salita + inflazione in salita = surriscaldamento; poi crescita giu' = stagflazione
        self.assertIn(2, ph.loc[:"2002-12-31"].values)
        self.assertEqual(ph.iloc[-1], 3)

    def test_sotto_soglia_tiene_la_lettura(self):
        m = _monthly(72)
        n = len(m)
        m["CPIAUCSL"] = 100 * np.exp(np.cumsum(np.r_[np.linspace(0.001, 0.012, 36), np.full(n - 36, 0.012)]))
        f = regimes.features(m)
        # dopo l'accelerazione l'inflazione resta costante: la direzione torna ~0 ma la lettura "su" rimane
        self.assertEqual(f["i_up"].iloc[-1], 1)
        self.assertLess(abs(f["infl_dir"].iloc[-1]), regimes.I_TH)

    def test_niente_fase_oltre_i_dati(self):
        m = _monthly(72)
        m["CPIAUCSL"] = 100 * np.exp(np.cumsum(np.linspace(0.001, 0.012, 72)))
        m["INDPRO"] = 100 * np.exp(np.cumsum(np.linspace(0.0, 0.01, 72)))
        m.iloc[-2:, m.columns.get_loc("CPIAUCSL")] = np.nan      # inflazione degli ultimi 2 mesi non ancora uscita
        f = regimes.features(m)
        self.assertTrue(f["phase"].iloc[-2:].isna().all())
        self.assertTrue(pd.notna(f["phase"].iloc[-3]))


class TestFrench(unittest.TestCase):
    def test_prima_tabella_mensile(self):
        csv = ("This file was created by CMPT_ME_BEME_RETS\n\n"
               ",Mkt-RF,SMB,HML,RF\n"
               "192607,    2.96,   -2.56,   -2.43,    0.22\n"
               "192608,    2.64,   -1.17,    3.82,    0.25\n"
               "\n Annual Factors: January-December \n"
               ",Mkt-RF,SMB,HML,RF\n"
               "  1927,   29.47,   -2.46,   -3.75,    3.12\n")
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("F-F.csv", csv)
        df = regimes.french_table(buf.getvalue())
        self.assertEqual(list(df.columns), ["Mkt-RF", "SMB", "HML", "RF"])
        self.assertEqual(len(df), 2)
        self.assertAlmostEqual(df["Mkt-RF"].iloc[0], 0.0296)
        self.assertEqual(df.index[1], pd.Timestamp("1926-08-31"))


class TestEsiti(unittest.TestCase):
    def _f(self, n=40):
        m = _monthly(n)
        f = regimes.features(m)
        R = pd.DataFrame({"eq": np.full(n, 0.005)}, index=m.index)
        return f, R

    def test_calmo_e_a(self):
        f, R = self._f()
        out = regimes.outcomes(f, R)
        self.assertEqual(out.dropna().unique().tolist(), ["A"])
        # gli ultimi 18 mesi non sono ancora noti
        self.assertTrue(out.iloc[-18:].isna().all())

    def test_recessione_e_b(self):
        f, R = self._f()
        f.loc[f.index[10], "rec"] = 1
        out = regimes.outcomes(f, R)
        self.assertEqual(out.iloc[0], "B")
        self.assertEqual(out.iloc[9], "B")
        self.assertEqual(out.iloc[10], "A")

    def test_crollo_borsa_e_b(self):
        f, R = self._f()
        R.iloc[5, 0] = -0.25
        self.assertEqual(regimes.outcomes(f, R).iloc[0], "B")

    def test_inflazione_che_sale_e_c(self):
        f, R = self._f()
        f["core"] = 2.0
        f.loc[f.index[26]:, "core"] = 3.5
        out = regimes.outcomes(f, R)
        self.assertEqual(out.iloc[14], "C")
        self.assertEqual(out.iloc[13], "A")


class TestModello(unittest.TestCase):
    def test_logit_e_auc(self):
        rng = np.random.default_rng(0)
        x = rng.normal(size=2000)
        y = (rng.random(2000) < 1 / (1 + np.exp(-(-0.5 - 1.5 * x)))).astype(float)
        a, b = regimes._logit_fit(x, y)
        self.assertAlmostEqual(a, -0.5, delta=0.2)
        self.assertAlmostEqual(b, -1.5, delta=0.2)
        p = regimes._logit(a, b, x)
        self.assertTrue(((p > 0) & (p < 1)).all())
        self.assertGreater(regimes._auc(y, p), 0.7)
        self.assertAlmostEqual(regimes._auc([0, 0, 1, 1], [0.1, 0.2, 0.3, 0.4]), 1.0)
        self.assertAlmostEqual(regimes._auc([0, 1, 0, 1], [0.5, 0.5, 0.5, 0.5]), 0.5)


class TestDirezione(unittest.TestCase):
    def test_proiezione_e_quadrante(self):
        idx = pd.date_range("2000-01-31", periods=6, freq="ME")
        f = pd.DataFrame({"ip_dir": [0.0, 0.0, 0.0, 1.0, 1.2, 1.4], "infl_dir": [0.0, 0.0, 0.0, 0.6, 0.3, 0.1]}, index=idx)
        gp, ip_, hd = regimes._heading_series(f)
        # ultimi 3 mesi: crescita +1.4, inflazione +0.1 -> proiezione +2.8 / +0.2 = surriscaldamento
        self.assertAlmostEqual(gp.iloc[-1], 2.8)
        self.assertAlmostEqual(ip_.iloc[-1], 0.2)
        self.assertEqual(hd.iloc[-1], 2)
        # da +0.6 a +0.3 l'inflazione scende: proiezione 0.3 - 0.6 + 0.3 = 0.0 -> conta come "su" (>= 0)
        self.assertEqual(hd.iloc[3], 2)


class TestRegime(unittest.TestCase):
    def test_stato_della_fed(self):
        st = regimes.fed_state(pd.Series([0.5, 0.25, 0.0, -0.25, -0.5, np.nan]))
        # +0.25 esatto (un solo rialzo in 6 mesi) e' ancora "ferma": soglia strettamente sopra
        self.assertEqual(st.tolist()[:5], ["hike", "hold", "hold", "hold", "cut"])
        self.assertTrue(pd.isna(st.iloc[5]))

    def test_stati_e_mesi_senza_inflazione(self):
        m = _monthly(72)
        m["CPIAUCSL"] = 100 * np.exp(np.cumsum(np.linspace(0.001, 0.012, 72)))
        m["FEDFUNDS"] = np.r_[np.full(40, 3.0), np.linspace(3.0, 6.0, 32)]
        m.iloc[-2:, m.columns.get_loc("CPIAUCSL")] = np.nan
        f = regimes.features(m)
        st = regimes.state_series(f)
        self.assertTrue(st.iloc[-2:].isna().all())            # inflazione non ancora uscita: niente stato
        self.assertEqual(st.iloc[-3], "hike_up")               # Fed in salita e inflazione in accelerazione
        self.assertIn("hold_up", st.dropna().tolist())
        self.assertTrue(set(st.dropna()) <= set(regimes.SNAME))

    def test_uscite_contate(self):
        idx = pd.date_range("1970-01-31", periods=10, freq="ME")
        st = pd.Series(["hold_up"] * 3 + ["hike_up"] * 2 + ["hold_up"] * 2 + ["cut_up"] + ["hold_up"] * 2, index=idx)
        ex = regimes.exit_stats(st, "hold_up")
        # tre tratti di hold_up, due finiti (uno verso hike_up, uno verso cut_up); l'ultimo e' ancora in corso
        self.assertEqual(ex["exits"], {"hike_up": 1, "cut_up": 1})
        self.assertEqual(ex["total"], 2)
        self.assertAlmostEqual(sum(ex["after3"].values()), 1.0, places=2)

    def test_soglia_in_livello_nota_in_anticipo(self):
        idx = pd.date_range("2020-01-31", periods=12, freq="ME")
        s = pd.Series(np.arange(12, dtype=float), index=idx)
        hist, fut = regimes._line_path(s, idx[-1], -0.25)
        # mese futuro k: valore di 6 mesi prima (posizione 11+k-6) meno 0.25
        self.assertEqual(fut[0], ["2021-01", 5.75])
        self.assertEqual(len(fut), regimes.AHEAD)
        self.assertEqual(fut[-1][1], 10.75)
        self.assertEqual(hist[-1], ["2020-12", 4.75])


@unittest.skipUnless(os.path.exists(regimes.OUT_NOW) and os.path.exists(regimes.OUT_HIST), "macro non ancora generato")
class TestPubblicato(unittest.TestCase):
    def test_json_coerente(self):
        with open(regimes.OUT_NOW, encoding="utf-8") as fh:
            now = json.load(fh)
        with open(regimes.OUT_HIST, encoding="utf-8") as fh:
            hist = json.load(fh)
        codes = {s["code"] for s in now["states"]}
        self.assertIn(now["regime"]["code"], codes)
        oa = now["oil_alert"]                                   # avviso petrolio: conti coerenti, episodio in corso escluso
        self.assertEqual(oa["active"], oa["oil_yoy"] > oa["threshold"])
        for g in ("high", "low"):
            self.assertLessEqual(oa["recession"][g]["rec"], oa["recession"][g]["n"])
        self.assertLessEqual(oa["turn"]["turned"], oa["turn"]["n"])
        st = hist["stats"]                                      # recessioni contate una volta sola, azioni per stato
        self.assertEqual(sum(st["recessions"].values()), st["recessions_all"])
        self.assertTrue(set(st["stocks"]) <= codes)
        self.assertEqual(len(hist["months"]["eq"]), len(hist["months"]["date"]))
        self.assertTrue(now["regime"]["story"])
        self.assertEqual([w["key"] for w in now["works"]], regimes.MAIN)
        for t in now["triggers"]:                               # ogni strada ha la soglia dei prossimi mesi
            self.assertEqual(len(t["line"]), regimes.AHEAD)
            self.assertLessEqual(t["times"], t["of"])
        self.assertIn("all", now["recession"]["by_state"])
        for t in now["triggers"]:
            self.assertIn(t["next"], codes)
            self.assertNotEqual(t["next"], now["regime"]["code"])
        n = len(hist["months"]["date"])
        self.assertTrue(all(len(v) == n for v in hist["months"].values() if v))
        self.assertTrue(set(v for v in hist["months"]["state"] if v) <= codes)
        self.assertGreaterEqual(len(hist["eras"]), 5)
        self.assertTrue(all("{" not in e["story"] for e in hist["eras"]))



class TestFedGiornaliero(unittest.TestCase):
    """12/12: il rialzo fatto a meta' mese si vede dal tasso giornaliero prima della media mensile."""

    def _ff(self):
        idx = pd.date_range("2026-01-31", "2026-11-30", freq="ME")
        v = [3.6] * 5 + [3.63, 3.63, 3.63, 3.75, 3.88, 3.88]           # giugno = 3.63 (FRED a 2 decimali)
        return pd.Series(v, index=idx)

    def test_rialzo_a_meta_mese(self):
        d = pd.Series([3.89] * 9 + [4.14], index=pd.date_range("2026-12-01", "2026-12-10", freq="D"))
        nc = regimes.fed_nowcast(self._ff(), d, pd.Timestamp("2026-11-30"))
        self.assertEqual(nc["month"], "2026-12")
        self.assertAlmostEqual(nc["est"], (9 * 3.89 + 22 * 4.14) / 31, places=3)   # 4.14 tenuto fino al 31
        self.assertEqual(nc["state"], "hike")                                       # 4.07 - 3.63 > 0.25; 3.88 - 3.63 = 0.25 no
        self.assertEqual(nc["moves"], [{"date": "2026-12-10", "from": 3.89, "to": 4.14}])
        self.assertFalse(nc["complete"])

    def test_nessuna_mossa_resta_fermo(self):
        d = pd.Series([3.88] * 12, index=pd.date_range("2026-12-01", "2026-12-12", freq="D"))
        nc = regimes.fed_nowcast(self._ff(), d, pd.Timestamp("2026-11-30"))
        self.assertEqual(nc["state"], "hold")
        self.assertEqual(nc["moves"], [])

    def test_senza_giornaliero_del_mese(self):
        d = pd.Series([3.88] * 5, index=pd.date_range("2026-11-20", "2026-11-24", freq="D"))
        self.assertIsNone(regimes.fed_nowcast(self._ff(), d, pd.Timestamp("2026-11-30")))
        self.assertIsNone(regimes.fed_nowcast(self._ff(), None, pd.Timestamp("2026-11-30")))


if __name__ == "__main__":
    unittest.main()
