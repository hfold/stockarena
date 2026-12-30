"""Conto demo eToro (29/11/2026): le sicurezze prima di mandare ordini."""
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

from src.execute import etoro_demo as ed


class TestSicurezze(unittest.TestCase):
    def _env(self, d, status="ok", enabled=True, next_open="2026-11-30", ledger=None):
        os.makedirs(os.path.join(d, "web"))
        json.dump({"enabled": enabled, "amount_usd": 100, "portfolios": ["p1"], "max_orders_per_run": 60},
                  open(os.path.join(d, "cfg.json"), "w"))
        json.dump({"p1": {"date": next_open, "buy": [{"ticker": "NEW"}], "sell": [{"ticker": "OLD"}]}},
                  open(os.path.join(d, "next_open.json"), "w"))
        json.dump({"positions": {"OLD": {}, "KEEP": {}}}, open(os.path.join(d, "portfolio_state_p1.json"), "w"))
        json.dump({"status": status, "last_session": "2026-11-27"}, open(os.path.join(d, "web", "data_status.json"), "w"))
        if ledger is not None:
            json.dump(ledger, open(os.path.join(d, "ledger.json"), "w"))
        return [mock.patch.object(ed, "CONFIG", os.path.join(d, "cfg.json")),
                mock.patch.object(ed, "LEDGER", os.path.join(d, "ledger.json")),
                mock.patch.object(ed, "data", lambda f: os.path.join(d, f)),
                mock.patch.object(ed, "ROOT_DIR", d)]

    def _run(self, d, today="2026-11-30", window=(True, ""), **kw):
        kw_window = window
        out = io.StringIO()
        ps = self._env(d, **kw)
        for p in ps:
            p.start()
        try:
            with mock.patch.object(ed, "_call") as call, mock.patch.object(ed.dt, "datetime") as fdt, redirect_stdout(out), \
                    mock.patch.object(ed, "market_window", return_value=kw_window):
                fdt.now.return_value.strftime.return_value = today
                ed.run(dry=False, local=True)
            return out.getvalue(), call
        finally:
            for p in ps:
                p.stop()

    def test_niente_ordini_se_non_e_giorno_di_borsa(self):
        with tempfile.TemporaryDirectory() as d:
            out, call = self._run(d, today="2026-11-28")
            self.assertIn("non e' giorno di borsa", out)
            call.assert_not_called()

    def test_niente_ordini_con_dati_non_aggiornati(self):
        with tempfile.TemporaryDirectory() as d:
            out, call = self._run(d, status="stale")
            self.assertIn("DATI NON AGGIORNATI", out)
            call.assert_not_called()

    def test_interruttore_spento(self):
        with tempfile.TemporaryDirectory() as d:
            out, call = self._run(d, enabled=False)
            self.assertIn("spento", out)
            call.assert_not_called()

    def test_niente_ordini_a_mercato_chiuso(self):
        """01/12: il giro notturno non deve mandare ordini (eToro li eseguiva subito fuori orario, spread largo)."""
        with tempfile.TemporaryDirectory() as d:
            out, call = self._run(d, window=(False, "mercato non ancora aperto"))
            self.assertIn("nessun ordine adesso", out)
            call.assert_not_called()

    def test_finestra_di_mercato(self):
        """dall'apertura + 10 minuti alla chiusura - 15; ora legale e chiusure anticipate dal calendario NYSE."""
        w = lambda t: ed.market_window(t)[0]
        self.assertFalse(w("2026-12-01T12:17:00Z"))     # pre-market (l'1/12 gli ordini erano partiti qui)
        self.assertFalse(w("2026-12-01T14:35:00Z"))     # aperto da 5 minuti
        self.assertTrue(w("2026-12-01T14:45:00Z"))      # inverno: apertura 14:30 UTC
        self.assertTrue(w("2026-07-01T13:45:00Z"))      # estate: apertura 13:30 UTC
        self.assertFalse(w("2026-12-01T20:50:00Z"))     # 10 minuti alla chiusura
        self.assertFalse(w("2026-12-02T01:50:00Z"))     # giro notturno (sera prima a New York)
        self.assertFalse(w("2026-11-27T17:55:00Z"))     # venerdi' dopo Thanksgiving: chiude alle 18:00 UTC
        self.assertFalse(w("2026-11-28T15:00:00Z"))     # sabato

    def test_bersaglio_e_piano(self):
        """modello: tiene OLD e KEEP, all'apertura vende OLD e compra NEW -> bersaglio {KEEP, NEW}; il registro ha
        OLD e un vecchio GONE -> si vendono OLD e GONE, si comprano KEEP e NEW."""
        with tempfile.TemporaryDirectory() as d:
            for p in self._env(d, ledger={"p1": {"OLD": {"positionId": 1}, "GONE": {"positionId": 2}}}):
                p.start()
            try:
                tg, nxt, _ = ed.targets(["p1"])
                self.assertEqual(tg["p1"], {"KEEP", "NEW"})
                out = io.StringIO()
                with redirect_stdout(out):
                    ed.run(dry=True)
                self.assertIn("2 acquisti, 2 vendite", out.getvalue())
            finally:
                mock.patch.stopall()


class TestStrumento(unittest.TestCase):
    """18/12/2026: "CVX" su eToro e' la cripto Convex Finance, Chevron e' "CVX.US": si tiene solo un'azione."""
    def test_salta_la_cripto_col_simbolo_nudo(self):
        def call(method, path, body=None, rid=None, query=None):
            if path.endswith("/search"):
                return 200, {"items": [{"internalSymbolFull": "CVX.US", "instrumentId": 1014},
                                       {"internalSymbolFull": "CVX.PA", "instrumentId": 13287},
                                       {"internalSymbolFull": "CVX", "instrumentId": 100512}]}
            iid = int(query["instrumentIds"])
            return 200, {"instrumentDisplayDatas": [{"instrumentID": iid, "instrumentTypeID": 10 if iid == 100512 else 5}]}
        with tempfile.TemporaryDirectory() as d, mock.patch.object(ed, "INSTR", os.path.join(d, "i.json")), \
                mock.patch.object(ed, "_call", side_effect=call):
            self.assertEqual(ed.instrument_id("CVX"), 1014)
            self.assertEqual(json.load(open(os.path.join(d, "i.json"))), {"CVX": 1014})


class TestRegistro(unittest.TestCase):
    _env = TestSicurezze._env
    def test_ordine_mai_eseguito_si_ricompra(self):
        """KEEP nel registro da un giro precedente senza posizione sul conto (ordine rifiutato): si toglie e si ricompra."""
        with tempfile.TemporaryDirectory() as d:
            ps = self._env(d, ledger={"p1": {"OLD": {"positionId": 1, "instrumentId": 9},
                                             "KEEP": {"orderId": 5, "positionId": None, "opened": "2026-11-27"}}})
            for p in ps:
                p.start()
            try:
                with mock.patch.object(ed, "demo_positions", return_value=[{"positionID": 1, "orderID": 4}]), \
                        mock.patch.object(ed, "_order", return_value=(200, {"orderId": 77})) as order, \
                        mock.patch.object(ed, "instrument_id", return_value=3), mock.patch.object(ed.time, "sleep"), \
                        mock.patch.object(ed, "market_window", return_value=(True, "")), \
                        mock.patch.object(ed.dt, "datetime") as fdt, redirect_stdout(io.StringIO()) as out:
                    fdt.now.return_value.strftime.return_value = "2026-11-30"
                    ed.run(local=True)
                self.assertIn("KEEP ordine 5 del 2026-11-27 mai eseguito", out.getvalue())
                led = json.load(open(os.path.join(d, "ledger.json")))
                self.assertEqual(led["p1"]["KEEP"]["orderId"], 77)
                self.assertEqual(sorted(led["p1"]), ["KEEP", "NEW"])
            finally:
                for p in ps:
                    p.stop()


class TestPortafoglioTolto(unittest.TestCase):
    """30/12/2026: un portafoglio tolto dalla configurazione con posizioni nel registro -> si chiudono tutte."""
    _env = TestSicurezze._env

    def test_chiude_le_posizioni_del_portafoglio_tolto(self):
        with tempfile.TemporaryDirectory() as d:
            ps = self._env(d, ledger={"p1": {"OLD": {"positionId": 1, "instrumentId": 9}},
                                      "vecchio": {"A": {"positionId": 2, "instrumentId": 8},
                                                  "B": {"positionId": 3, "instrumentId": 7}}})
            for p in ps:
                p.start()
            try:
                with mock.patch.object(ed, "demo_positions", return_value=[{"positionID": 1}, {"positionID": 2}, {"positionID": 3}]), \
                        mock.patch.object(ed, "_order", return_value=(200, {"orderId": 77})) as order, \
                        mock.patch.object(ed, "instrument_id", return_value=3), mock.patch.object(ed.time, "sleep"), \
                        mock.patch.object(ed, "market_window", return_value=(True, "")), \
                        mock.patch.object(ed.dt, "datetime") as fdt, redirect_stdout(io.StringIO()) as out:
                    fdt.now.return_value.strftime.return_value = "2026-11-30"
                    ed.run(local=True)
                self.assertIn("2 acquisti, 3 vendite", out.getvalue())
                led = json.load(open(os.path.join(d, "ledger.json")))
                self.assertEqual(led["vecchio"], {})
                self.assertEqual(sorted(led["p1"]), ["KEEP", "NEW"])
            finally:
                for p in ps:
                    p.stop()


class TestAvvisi(unittest.TestCase):
    """18/12/2026 (utente): notifica Telegram se gli ordini non partono, e la mattina dopo se il giro non c'e' stato."""
    _env = TestSicurezze._env

    def _alert_run(self, d, today, **kw):
        ps = self._env(d, **kw) + [mock.patch.object(ed, "STATUS", os.path.join(d, "status.json"))]
        for p in ps:
            p.start()
        try:
            with mock.patch.object(ed, "_call"), mock.patch.object(ed.dt, "datetime") as fdt, \
                    mock.patch("src.notify.telegram_notify.alert_admins", return_value=1) as al, \
                    mock.patch.object(ed, "market_window", return_value=(True, "")), redirect_stdout(io.StringIO()):
                fdt.now.return_value.strftime.side_effect = lambda f: today if f == "%Y-%m-%d" else "14:45 UTC"
                ed.run(local=True, alert=True)
            return al, json.load(open(os.path.join(d, "status.json")))
        finally:
            for p in ps:
                p.stop()

    def test_ordini_non_preparati_in_un_giorno_di_borsa(self):
        """come il 16/12: giro notturno fallito, next_open ancora del giorno prima -> avviso."""
        with tempfile.TemporaryDirectory() as d:
            al, st = self._alert_run(d, "2026-12-16", next_open="2026-12-15")
            al.assert_called_once()
            self.assertIn("not prepared", al.call_args.args[0])
            self.assertEqual(st["date"], "2026-12-16")

    def test_festivo_nessun_avviso(self):
        with tempfile.TemporaryDirectory() as d:
            al, st = self._alert_run(d, "2026-12-25", next_open="2026-12-24")
            al.assert_not_called()

    def test_dati_vecchi_avviso(self):
        with tempfile.TemporaryDirectory() as d:
            al, st = self._alert_run(d, "2026-11-30", status="stale")
            self.assertIn("data not updated", al.call_args.args[0])

    def test_controllo_del_mattino(self):
        from src.notify import telegram_notify as tn
        with mock.patch.object(ed, "config", return_value={"enabled": True}), \
                mock.patch.object(ed, "load_status", return_value={"date": "2026-12-15"}):
            self.assertIn("2026-12-16", tn.etoro_watchdog("2026-12-17"))      # manca il giro del 16
            self.assertIsNone(tn.etoro_watchdog("2026-12-16"))                # ultima seduta 15: c'e'
        with mock.patch.object(ed, "config", return_value={"enabled": True}), \
                mock.patch.object(ed, "load_status", return_value={"date": "2026-12-18"}):
            self.assertIsNone(tn.etoro_watchdog("2026-12-21"))                # lunedi': ultima seduta venerdi' 18
        with mock.patch.object(ed, "config", return_value={"enabled": False}):
            self.assertIsNone(tn.etoro_watchdog("2026-12-17"))


class TestNuoviTentativi(unittest.TestCase):
    """01/12/2026: 3 ordini su 20 rifiutati con 401 e le stesse chiavi degli altri 17: si riprova, stesso request id."""
    def test_401_poi_ok(self):
        with mock.patch.object(ed, "_call", side_effect=[(401, {}), (200, {"orderId": 7})]) as call, \
                mock.patch.object(ed.time, "sleep"):
            st, j = ed._order("POST", "/x", body={}, rid="r1")
        self.assertEqual((st, j["orderId"]), (200, 7))
        self.assertEqual([c.kwargs["rid"] for c in call.call_args_list], ["r1", "r1"])

    def test_errore_vero_non_si_riprova(self):
        with mock.patch.object(ed, "_call", return_value=(400, {"errorCode": "x"})) as call, \
                mock.patch.object(ed.time, "sleep"):
            st, _ = ed._order("POST", "/x", body={}, rid="r1")
        self.assertEqual((st, call.call_count), (400, 1))

    def test_al_massimo_tre_tentativi(self):
        with mock.patch.object(ed, "_call", return_value=(401, {})) as call, mock.patch.object(ed.time, "sleep"):
            st, _ = ed._order("POST", "/x", body={}, rid="r1")
        self.assertEqual((st, call.call_count), (401, 3))


if __name__ == "__main__":
    unittest.main()
