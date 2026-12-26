"""
test_price_cache.py — Il cache dei prezzi non deve accettare giorni SENZA prezzi.

Nasce dal fallimento su GitHub Actions del 2026-09-05: yfinance rispose con la riga del
2026-09-04 presente ma tutta NaN (nessun prezzo per nessuno dei 505 ticker). update() la
accettava perche' controllava solo `if len(inc)`, e il sanity check bloccava il deploy con
"cache ultima data 2026-09-04 copertura 0% (>=90%)".

Il check in checks.py e' la rete di sicurezza (ha funzionato: niente deploy di dati rotti);
questi test coprono la CAUSA, cioe' che quella riga non entri proprio.

Nessuna rete: yfinance e' sostituito da un fake.
"""
import datetime
import unittest
import unittest.mock as mock

import numpy as np
import pandas as pd

from src.rank import price_cache


def _df(dates, **cols):
    return pd.DataFrame(cols, index=pd.to_datetime(dates))


class TestRigheVuote(unittest.TestCase):
    """update() deve scartare i giorni in cui non c'e' NESSUN prezzo."""

    def _run_update(self, cache, risposta, tmp):
        """Esegue update() con un cache di partenza e una risposta yfinance finti.
        _intraday_close ritorna {} (niente fallback): qui si testa SOLO lo scarto delle righe
        vuote del daily, non il recupero intraday (coperto da TestFallbackIntraday)."""
        with mock.patch.object(price_cache, "CACHE", str(tmp)), \
             mock.patch.object(price_cache, "load", return_value=cache), \
             mock.patch.object(price_cache, "_download", return_value=risposta), \
             mock.patch.object(price_cache, "_intraday_close", return_value={}), \
             mock.patch.object(price_cache, "_last_close",
                               return_value=pd.Timestamp("2026-09-04")):
            return price_cache.update(list(cache.columns), verbose=False)

    def setUp(self):
        import tempfile
        self.tmp = tempfile.NamedTemporaryFile(suffix=".csv", delete=False)
        self.tmp.close()

    def tearDown(self):
        import os
        try:
            os.unlink(self.tmp.name)
        except OSError:
            pass

    def test_riga_tutta_nan_scartata(self):
        """IL CASO REALE: yfinance da' il giorno nuovo ma senza alcun prezzo."""
        cache = _df(["2026-09-02", "2026-09-03"], AAPL=[100.0, 101.0], MSFT=[200.0, 201.0])
        risposta = _df(["2026-09-03", "2026-09-04"],
                       AAPL=[101.0, np.nan], MSFT=[201.0, np.nan])
        out = self._run_update(cache, risposta, self.tmp.name)
        self.assertEqual(out.index.max(), pd.Timestamp("2026-09-03"),
                         "il giorno senza prezzi non deve entrare nel cache")
        self.assertEqual(out.iloc[-1].notna().mean(), 1.0, "copertura dell'ultima riga = 100%")

    def test_riga_parziale_accettata(self):
        """Un giorno con QUALCHE prezzo mancante e' normale (ticker sospesi, spin-off):
        va tenuto. Solo il vuoto totale e' sintomo di risposta fallita."""
        cache = _df(["2026-09-02", "2026-09-03"], AAPL=[100.0, 101.0], MSFT=[200.0, 201.0])
        risposta = _df(["2026-09-04"], AAPL=[102.0], MSFT=[np.nan])
        out = self._run_update(cache, risposta, self.tmp.name)
        self.assertEqual(out.index.max(), pd.Timestamp("2026-09-04"),
                         "un giorno parzialmente valorizzato va tenuto")

    def test_risposta_tutta_vuota_lascia_il_cache_intatto(self):
        """Se OGNI riga scaricata e' vuota, il cache resta quello di prima (non si azzera)."""
        cache = _df(["2026-09-02", "2026-09-03"], AAPL=[100.0, 101.0], MSFT=[200.0, 201.0])
        risposta = _df(["2026-09-04"], AAPL=[np.nan], MSFT=[np.nan])
        out = self._run_update(cache, risposta, self.tmp.name)
        self.assertEqual(len(out), 2)
        self.assertEqual(out.index.max(), pd.Timestamp("2026-09-03"))


class TestFallbackIntraday(unittest.TestCase):
    """Quando Yahoo NON consolida la barra daily di una seduta (buco sistemico: tutti i ticker
    a None per quel giorno, come il 2026-09-22), update() la ricostruisce dall'intraday.
    E' un FALLBACK: il daily resta primario e lo sovrascrive appena Yahoo lo consolida."""

    def test_sedute_mancanti_rileva_il_buco(self):
        """Un giorno feriale <= _last_close assente dal cache e' un candidato al recupero."""
        cache = _df(["2026-09-18", "2026-09-21"], AAPL=[100.0, 101.0], MSFT=[200.0, 201.0])
        with mock.patch.object(price_cache, "_last_close",
                               return_value=pd.Timestamp("2026-09-22")):
            buchi = price_cache._sedute_mancanti(cache, ["AAPL", "MSFT"])
        self.assertIn("2026-09-22", buchi, "il 22 (feriale, assente) e' un buco da recuperare")

    def test_sedute_mancanti_ignora_seduta_piena(self):
        """Una seduta gia' nel cache a copertura piena non e' un buco."""
        cache = _df(["2026-09-21", "2026-09-22"], AAPL=[100.0, 101.0], MSFT=[200.0, 201.0])
        with mock.patch.object(price_cache, "_last_close",
                               return_value=pd.Timestamp("2026-09-22")):
            buchi = price_cache._sedute_mancanti(cache, ["AAPL", "MSFT"])
        self.assertNotIn("2026-09-22", buchi)

    def test_buco_daily_ricostruito_da_intraday(self):
        """IL CASO REALE (2026-09-22): il daily incrementale non porta il 22 (Yahoo l'ha
        bucato), ma l'intraday c'e' -> update() lo ricostruisce a copertura piena."""
        import tempfile, os
        tmp = tempfile.NamedTemporaryFile(suffix=".csv", delete=False); tmp.close()
        cache = _df(["2026-09-18", "2026-09-21"], AAPL=[100.0, 101.0], MSFT=[200.0, 201.0])
        # il daily riscarica solo il 21 (il 22 Yahoo lo omette del tutto)
        daily = _df(["2026-09-21"], AAPL=[101.0], MSFT=[201.0])
        # l'intraday del 22 invece esiste: _intraday_close ritorna i close ricostruiti
        intraday = {"AAPL": 102.5, "MSFT": 202.5}
        try:
            with mock.patch.object(price_cache, "CACHE", tmp.name), \
                 mock.patch.object(price_cache, "load", return_value=cache), \
                 mock.patch.object(price_cache, "_download", return_value=daily), \
                 mock.patch.object(price_cache, "_intraday_close", return_value=intraday), \
                 mock.patch.object(price_cache, "_last_close",
                                   return_value=pd.Timestamp("2026-09-22")):
                out = price_cache.update(["AAPL", "MSFT"], verbose=False)
            self.assertEqual(out.index.max(), pd.Timestamp("2026-09-22"),
                             "il 22 ricostruito da intraday deve entrare nel cache")
            self.assertEqual(out.loc[pd.Timestamp("2026-09-22")].notna().mean(), 1.0,
                             "copertura piena sul 22 recuperato")
            self.assertAlmostEqual(out.at[pd.Timestamp("2026-09-22"), "AAPL"], 102.5)
        finally:
            os.unlink(tmp.name)

    def test_intraday_scarso_non_inventa_riga(self):
        """Se l'intraday copre pochi ticker (<90%) non e' il buco sistemico di Yahoo (sara' un
        titolo sospeso o un festivo): meglio un buco onesto che una riga quasi vuota."""
        import tempfile, os
        tmp = tempfile.NamedTemporaryFile(suffix=".csv", delete=False); tmp.close()
        cache = _df(["2026-09-18", "2026-09-21"],
                    AAPL=[100.0, 101.0], MSFT=[200.0, 201.0], NVDA=[300.0, 301.0])
        daily = _df(["2026-09-21"], AAPL=[101.0], MSFT=[201.0], NVDA=[301.0])
        intraday = {"AAPL": 102.5}      # solo 1/3: sotto la soglia 90%
        try:
            with mock.patch.object(price_cache, "CACHE", tmp.name), \
                 mock.patch.object(price_cache, "load", return_value=cache), \
                 mock.patch.object(price_cache, "_download", return_value=daily), \
                 mock.patch.object(price_cache, "_intraday_close", return_value=intraday), \
                 mock.patch.object(price_cache, "_last_close",
                                   return_value=pd.Timestamp("2026-09-22")):
                out = price_cache.update(["AAPL", "MSFT", "NVDA"], verbose=False)
            self.assertEqual(out.index.max(), pd.Timestamp("2026-09-21"),
                             "recupero parziale scartato: il 22 resta un buco onesto")
        finally:
            os.unlink(tmp.name)


class TestUltimaChiusura(unittest.TestCase):
    """_last_close() deve ragionare sull'ora di NEW YORK, non su quella del runner.

    Su GitHub Actions il runner e' in UTC: col vecchio criterio basato sull'ora locale
    ("se sono meno delle 22:30 la chiusura di oggi non c'e' ancora", assunzione = fuso IT)
    la soglia cadeva nel punto sbagliato.
    """

    def _at(self, iso_ny):
        """Congela l'ora di New York e ritorna _last_close()."""
        ts = pd.Timestamp(iso_ny, tz="America/New_York")
        real = pd.Timestamp.now

        def fake_now(tz=None):
            return ts if tz else real()

        with mock.patch.object(pd.Timestamp, "now", staticmethod(fake_now)):
            return price_cache._last_close()

    def test_prima_della_chiusura_prende_ieri(self):
        # venerdi 4/9 alle 10:00 ET: la borsa e' ancora aperta
        self.assertEqual(self._at("2026-09-04 10:00"), pd.Timestamp("2026-09-03"))

    def test_dopo_la_chiusura_prende_oggi(self):
        # venerdi 4/9 alle 18:15 ET (= 22:15 UTC, l'ora del cron): chiusa da 2h
        self.assertEqual(self._at("2026-09-04 18:15"), pd.Timestamp("2026-09-04"))

    def test_margine_di_consolidamento(self):
        # 16:15 ET: chiusa da 15 minuti, ma yfinance puo' non aver consolidato -> ieri
        self.assertEqual(self._at("2026-09-04 16:15"), pd.Timestamp("2026-09-03"))
        # 16:45 ET: oltre il margine -> oggi
        self.assertEqual(self._at("2026-09-04 16:45"), pd.Timestamp("2026-09-04"))

    def test_weekend_torna_al_venerdi(self):
        for giorno in ["2026-09-05 12:00", "2026-09-06 12:00"]:   # sab, dom
            self.assertEqual(self._at(giorno), pd.Timestamp("2026-09-04"),
                             f"{giorno}: l'ultima chiusura e' venerdi 4/9")


if __name__ == "__main__":
    unittest.main(verbosity=2)
