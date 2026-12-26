"""Test delle date delle trimestrali: dal periodo dell'archivio valgono gli 8-K 2.02, prima il calendario."""
import unittest
from unittest import mock

import pandas as pd

from src.collect import earnings, filings


class TestPastDates(unittest.TestCase):
    def test_8k_al_posto_del_calendario(self):
        cal = pd.DataFrame({"ticker": ["ITW", "ITW", "UHS"],
                            "date": pd.to_datetime(["2026-04-30", "2026-10-23", "2026-10-26"]),
                            "kind": ["past", "past", "past"]})
        with mock.patch.object(earnings, "load", return_value=cal), \
             mock.patch.object(filings, "results_dates", return_value={"ITW": ["2026-07-28", "2026-10-27"]}), \
             mock.patch.object(filings, "coverage_start", return_value="2026-06-01"):
            got = earnings.past_dates()
        # ITW: la data di aprile (prima dell'archivio) dal calendario, poi le date VERE dei 2.02;
        # il 23/10 del calendario (sbagliato) sparisce. UHS: nessun 2.02 dopo giugno -> nessuna data recente
        self.assertEqual(got["ITW"], ["2026-04-30", "2026-07-28", "2026-10-27"])
        self.assertNotIn("UHS", got)

    def test_reporting_soon_sparisce_se_i_risultati_sono_gia_usciti(self):
        cal = pd.DataFrame({"ticker": ["KMI", "META", "TSLA"],
                            "date": pd.to_datetime(["2099-10-28", "2099-10-28", "2099-10-30"]),
                            "kind": ["next", "next", "next"]})
        strict = {"KMI": ["2099-10-21"], "TSLA": ["2099-10-11"]}   # META: 2.02 con 1.01/8.01 -> non strict
        today = pd.Timestamp("2099-10-27")
        with mock.patch.object(earnings, "load", return_value=cal), \
             mock.patch.object(filings, "results_dates", return_value=strict), \
             mock.patch.object(earnings.pd.Timestamp, "today", return_value=today):
            got = earnings.next_dates()
        self.assertNotIn("KMI", got)                 # risultati gia' usciti 7 giorni prima: niente badge
        self.assertEqual(got["META"], "2099-10-28")  # nessun 8-K di soli risultati: resta in arrivo
        self.assertEqual(got["TSLA"], "2099-10-30")  # 2.02 di 19 giorni prima (consegne): non e' la trimestrale

    def test_senza_archivio_resta_il_calendario(self):
        cal = pd.DataFrame({"ticker": ["AAA"], "date": pd.to_datetime(["2026-10-20"]), "kind": ["past"]})
        with mock.patch.object(earnings, "load", return_value=cal), \
             mock.patch.object(filings, "results_dates", return_value={}):
            self.assertEqual(earnings.past_dates(), {"AAA": ["2026-10-20"]})


if __name__ == "__main__":
    unittest.main()
