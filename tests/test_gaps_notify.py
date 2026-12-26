"""Indicatori di bilancio sul bot Telegram (04/12/2026): messaggio (data_status.gaps_message) e avviso notturno a chi ha
attivato /gapsalert (telegram_notify.send_gaps)."""
import json
import os
import tempfile
import unittest
from unittest import mock

from src.notify import telegram_notify as tn
from src.orchestrate import data_status as ds

GAPS = [{"ticker": "KEYS", "metric": "rev_hist", "en": "annual revenue: 0 years against 13 of earnings", "fixed": False},
        {"ticker": "HSY", "metric": "eps_ttm", "en": "EPS tag stops at 2010-04-04", "fixed": True},
        {"ticker": "BKNG", "metric": "eps_ttm", "en": "reported EPS gives a P/E 0.06x <cap>", "fixed": True}]


class TestMessaggio(unittest.TestCase):
    def test_aperti_prima_delle_sostituzioni(self):
        m = ds.gaps_message(GAPS, [{"ticker": "DUK", "filed": "2026-11-05", "data_until": "2026-05-05"}], "2026-12-04")
        self.assertLess(m.index("NOT COMPUTED"), m.index("KEYS"))
        self.assertLess(m.index("KEYS"), m.index("REPLACED AUTOMATICALLY"))
        self.assertLess(m.index("REPLACED AUTOMATICALLY"), m.index("HSY"))
        self.assertIn("DUK: filed 2026-11-05", m)
        self.assertIn("&lt;cap&gt;", m)                                   # HTML di Telegram: testo sempre escapato

    def test_niente_buchi(self):
        self.assertIn("All computed", ds.gaps_message([], [], "2026-12-04"))
        self.assertIn("No open gaps", ds.gaps_message(GAPS[1:], [], "2026-12-04"))

    def test_avviso_solo_buchi_aperti(self):
        a = ds.gaps_alert(GAPS, "2026-12-04")
        self.assertIn("KEYS", a)
        self.assertNotIn("HSY", a)
        self.assertNotIn("REPLACED", a)
        self.assertIsNone(ds.gaps_alert(GAPS[1:], "2026-12-04"))         # solo sostituzioni -> nessun avviso

    def test_storico_degli_ingressi(self):
        """04/12: anche le sedute non salvate nello storico degli ingressi arrivano con /gapsalert."""
        hist = ["sessions without input snapshot: 2026-12-02. The next run retries them from git."]
        a = ds.gaps_alert(GAPS[1:], "2026-12-04", hist)                  # nessun buco aperto, solo lo storico
        self.assertIn("INPUT HISTORY NOT SAVED", a)
        self.assertIn("2026-12-02", a)
        self.assertIsNone(ds.gaps_alert(GAPS[1:], "2026-12-04", []))
        self.assertIn("every session saved", ds.gaps_message([], [], "2026-12-04"))
        # messaggio troppo lungo: si taglia la coda dei titoli, non l'avviso sullo storico
        many = [{"ticker": f"T{i}", "metric": "eps_ttm", "en": "x" * 80, "fixed": False} for i in range(200)]
        m = ds.gaps_message(many, [], "2026-12-04", hist)
        self.assertIn("2026-12-02", m)
        self.assertLessEqual(len(m), 4096)

    def test_tagliato_per_righe(self):
        many = [{"ticker": f"T{i}", "metric": "eps_ttm", "en": "x" * 80, "fixed": False} for i in range(200)]
        m = ds.gaps_message(many, [], "2026-12-04")
        self.assertLessEqual(len(m), 4096)
        self.assertTrue(m.endswith("too long for one message)"))
        self.assertEqual(m.count("<b>"), m.count("</b>"))


class TestAvviso(unittest.TestCase):
    def run_send(self, sent, replies):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "web"))
            with open(os.path.join(d, "web", "data_status.json"), "w", encoding="utf-8") as f:
                json.dump({"gaps_message": "<b>tutto</b>", "gaps_alert": "<b>Financial indicators</b>"}, f)
            calls = []

            def tg(token, method, body):
                calls.append(body["chat_id"])
                return replies.get(body["chat_id"], {"ok": True})
            with mock.patch.object(tn, "ROOT_DIR", d), mock.patch.object(tn, "_site", return_value="https://x"), \
                 mock.patch.object(tn, "_http", return_value=["11", "22"]), mock.patch.object(tn, "_tg", side_effect=tg):
                n, drop = tn.send_gaps("tok", "2026-12-07", sent)
        return n, drop, calls

    def test_una_volta_per_apertura_e_bloccati_tolti(self):
        sent = {}
        n, drop, calls = self.run_send(sent, {22: {"ok": False, "error_code": 403}})
        self.assertEqual((n, drop, calls), (1, ["22"], [11, 22]))
        n, drop, calls = self.run_send(sent, {})                          # stesso giorno, stesso testo: 11 non riceve
        self.assertEqual(calls, [22])


if __name__ == "__main__":
    unittest.main()
