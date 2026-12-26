"""Test di next_open senza rete: le sedute finte esistono solo dentro la simulazione."""
import unittest
from unittest import mock

import pandas as pd

from src.portfolio import next_open as no
from src.rank import price_cache


class TestFakeSession(unittest.TestCase):
    def test_sedute_in_piu_solo_dentro_e_ripristino(self):
        cache = pd.DataFrame({"AAA": [10.0, 11.0]}, index=pd.to_datetime(["2026-10-22", "2026-10-23"]))
        dates = list(pd.to_datetime(["2026-10-26", "2026-10-27"]))
        with mock.patch.object(price_cache, "load", return_value=cache), \
             mock.patch.object(price_cache, "ensure_opens", return_value="real"):
            real_load, real_ensure = price_cache.load, price_cache.ensure_opens
            with no._with_fake_sessions(2, dates):
                fake = price_cache.load()
                self.assertEqual(list(fake.index.strftime("%Y-%m-%d"))[-2:], ["2026-10-26", "2026-10-27"])
                self.assertEqual(fake["AAA"].iloc[-1], 11.0)            # prezzi = ultima chiusura
            self.assertIs(price_cache.load, real_load)                  # tutto ripristinato
            self.assertIs(price_cache.ensure_opens, real_ensure)
            self.assertEqual(len(price_cache.load()), 2)


class TestPendingSessions(unittest.TestCase):
    last = pd.Timestamp("2026-10-26")                                   # ultima chiusura nel cache

    def test_cron_notturno_una_seduta(self):
        got = no._pending_sessions(self.last, pd.Timestamp("2026-10-27 01:15"))
        self.assertEqual([d.strftime("%Y-%m-%d") for d in got], ["2026-10-27"])

    def test_a_mercato_aperto_anche_la_seduta_dopo(self):
        # run a mano alle 17:54 UTC del 27: l'open del 27 e' passato, i segnali di ora entrano il 28
        got = no._pending_sessions(self.last, pd.Timestamp("2026-10-27 17:54"))
        self.assertEqual([d.strftime("%Y-%m-%d") for d in got], ["2026-10-27", "2026-10-28"])

    def test_venerdi_sera_lunedi(self):
        got = no._pending_sessions(pd.Timestamp("2026-10-23"), pd.Timestamp("2026-10-24 10:00"))
        self.assertEqual([d.strftime("%Y-%m-%d") for d in got], ["2026-10-26"])


if __name__ == "__main__":
    unittest.main()
