"""Test del registro delle valutazioni di Claude (src.research.evaluations): regola del tempo e backfill."""
import unittest

import pandas as pd

from src.research import evaluations as EV


class TestTiming(unittest.TestCase):
    def test_deadline_is_next_open(self):
        # segnale venerdi' 11/12/2026 -> si compra lunedi' 14/12 all'apertura (14:30 UTC in inverno)
        self.assertEqual(EV.deadline("2026-12-11"), pd.Timestamp("2026-12-14 14:30", tz="UTC"))

    def test_is_timely(self):
        self.assertTrue(EV.is_timely("2026-12-14T14:00:00Z", "2026-12-11"))
        self.assertFalse(EV.is_timely("2026-12-14T15:00:00Z", "2026-12-11"))


class TestApproved(unittest.TestCase):
    def test_only_timely_or_backfill_buys(self):
        ev = [{"signal_date": "2026-12-11", "ticker": "A", "verdict": "COMPRA", "timely": True},
              {"signal_date": "2026-12-11", "ticker": "B", "verdict": "COMPRA", "timely": False},
              {"signal_date": "2026-12-11", "ticker": "C", "verdict": "COMPRA", "timely": False, "backfill": True},
              {"signal_date": "2026-12-11", "ticker": "D", "verdict": "SCARTA", "timely": True},
              {"signal_date": "2026-12-11", "ticker": "E", "verdict": "ATTENDI", "timely": False, "backfill": True}]
        ok = EV.approved(ev)
        self.assertEqual([t for t in "ABCDE" if ok("2026-12-11", t)], ["A", "C"])
        self.assertFalse(ok("2026-12-15", "A"))   # stessa azione, altro giro: serve un'altra valutazione

    def test_same_bet_keeps_one(self):
        # 25/12: due COMPRA dello stesso giro con correlazione >= 0.7 -> si compra solo quella col punteggio piu' alto
        sb = lambda *t: [{"ticker": x, "corr": 0.9} for x in t]
        ev = [{"signal_date": "2026-10-30", "ticker": "PSX", "verdict": "COMPRA", "backfill": True, "facts": {"score": 60, "same_bet": sb("VLO")}},
              {"signal_date": "2026-10-30", "ticker": "VLO", "verdict": "COMPRA", "backfill": True, "facts": {"score": 66, "same_bet": sb("PSX")}},
              {"signal_date": "2026-10-30", "ticker": "MU", "verdict": "COMPRA", "backfill": True, "facts": {"score": 70, "same_bet": []}},
              {"signal_date": "2026-11-30", "ticker": "PSX", "verdict": "COMPRA", "backfill": True, "facts": {"score": 60, "same_bet": []}}]
        self.assertEqual(EV.same_bet_drops(ev), {("2026-10-30", "PSX"): "VLO"})
        ok = EV.approved(ev)
        self.assertEqual([t for t in ("PSX", "VLO", "MU") if ok("2026-10-30", t)], ["VLO", "MU"])
        self.assertTrue(ok("2026-11-30", "PSX"))
        ev[1]["verdict"] = "SCARTA"                 # se l'altro e' scartato, nessuna esclusione
        self.assertEqual(EV.same_bet_drops(ev), {})


    def test_rejected_sells_only_counted_scarta(self):
        # 25/12: SCARTA in tempo o a posteriori -> sell True (vendita se il titolo e' gia' in portafoglio); COMPRA o in ritardo no
        ev = [{"signal_date": "2026-11-30", "ticker": "RJF", "verdict": "SCARTA", "backfill": True},
              {"signal_date": "2026-11-30", "ticker": "GL", "verdict": "COMPRA", "backfill": True},
              {"signal_date": "2026-11-30", "ticker": "OKE", "verdict": "SCARTA", "timely": False, "backfill": False}]
        no = EV.rejected(ev)
        self.assertEqual([t for t in ("RJF", "GL", "OKE") if no("2026-11-30", t)], ["RJF"])


    def test_todo_includes_held_round_candidates(self):
        # 26/12: i candidati del giro in arrivo gia' in portafoglio (non fra gli acquisti) vanno valutati lo stesso
        import json, os, tempfile
        from unittest import mock
        tmp = tempfile.mkdtemp()
        nx = {"contrarian": {"date": "2027-01-04", "asof": "2026-12-31", "buy": [{"ticker": "NTRS", "date": "2027-01-04"}],
                             "sell": [], "rounds": [{"signal": "2026-12-31", "entry": "2027-01-04", "candidates": ["GL", "NTRS", "RJF"]}]}}
        json.dump(nx, open(os.path.join(tmp, "next_open.json"), "w"))
        ev = [{"signal_date": "2026-12-31", "ticker": "RJF", "source": "contrarian", "verdict": "SCARTA", "backfill": True}]
        with mock.patch.object(EV, "data", lambda n: os.path.join(tmp, n)), mock.patch.object(EV, "load", lambda: ev):
            got = sorted(x["ticker"] for x in EV.todo("contrarian"))
        self.assertEqual(got, ["GL", "NTRS"])


class TestSiteRows(unittest.TestCase):

    def test_sold_marked_from_own_portfolio(self):
        ev = [{"signal_date": "2026-11-30", "ticker": "RJF", "verdict": "SCARTA", "backfill": True}]
        own = {"exited": [{"ticker": "RJF", "buy_date": "2026-11-02", "exit_date": "2026-12-01", "ret": -2.0}], "holdings": []}
        self.assertTrue(EV.site_rows(ev, {"exited": [], "holdings": []}, own=own)[0]["sold"])
        self.assertFalse(EV.site_rows(ev, {"exited": [], "holdings": []})[0]["sold"])
    def test_round_result_matched_on_entry(self):
        ev = [{"signal_date": "2026-12-15", "ticker": "HAL", "verdict": "SCARTA", "timely": False, "backfill": True}]
        base = {"exited": [{"ticker": "HAL", "buy_date": "2026-12-16", "ret": 11.8, "bret": 5.6, "exit_date": "2026-12-23"},
                           {"ticker": "HAL", "buy_date": "2026-10-01", "ret": -3.0, "bret": 1.0, "exit_date": "2026-10-20"}],
                "holdings": []}
        r = EV.site_rows(ev, base)[0]
        self.assertEqual((r["entry"], r["ret"], r["exit"], r["open"], r["backfill"]), ("2026-12-16", 11.8, "2026-12-23", False, True))

    def test_already_held_by_engine(self):
        # il motore ha il titolo da un giro prima: rendimento dall'ingresso del giro valutato all'uscita del motore
        ev = [{"signal_date": "2026-10-30", "ticker": "AVGO", "verdict": "COMPRA", "source": "regime_dip"},
              {"signal_date": "2026-11-30", "ticker": "MSFT", "verdict": "COMPRA", "source": "regime_dip"}]
        base = {"exited": [{"ticker": "AVGO", "buy_date": "2026-09-03", "ret": 9.0, "bret": 1.0, "exit_date": "2026-12-01"}],
                "holdings": [{"ticker": "MSFT", "buy_date": "2026-11-02", "ret_live": 2.0}]}
        calls = []
        fn = lambda tk, a, b: calls.append((tk, a, b)) or (5.0 if tk != "SPY" else -1.0)
        rows = {r["ticker"]: r for r in EV.site_rows(ev, base, "regime_dip", ret_fn=fn)}
        self.assertEqual((rows["AVGO"]["ret"], rows["AVGO"]["bret"], rows["AVGO"]["exit"], rows["AVGO"]["open"]), (5.0, -1.0, "2026-12-01", False))
        self.assertEqual((rows["MSFT"]["exit"], rows["MSFT"]["open"]), (None, True))
        self.assertIn(("AVGO", "2026-11-02", "2026-12-01"), calls)
        self.assertIsNone(EV.site_rows(ev, base, "regime_dip")[1]["ret"])   # senza ret_fn resta vuoto


class NotifyTest(unittest.TestCase):
    def test_notify_text(self):
        ev = [{"source": "quality", "signal_date": "2026-12-30", "ticker": "MA", "verdict": "COMPRA", "reason_en": "solid",
               "evaluated_at": "2026-12-31T07:10:00Z", "timely": True},
              {"source": "postearning", "signal_date": "2026-12-30", "ticker": "HPE", "verdict": "SCARTA", "reason_en": "bad",
               "evaluated_at": "2026-12-31T16:00:00Z", "timely": False},
              {"source": "quality", "signal_date": "2026-11-30", "ticker": "YUM", "verdict": "COMPRA", "reason_en": "old",
               "evaluated_at": "2026-12-25T07:00:00Z", "timely": False}]
        t = EV.notify_text(ev, "2026-12-31T07:00:00Z")
        self.assertIn("QUALITY CLAUDE", t)
        self.assertIn("MA BUY - solid", t)
        self.assertIn("HPE SKIP (late: not bought)", t)
        self.assertNotIn("YUM", t)
        self.assertEqual(EV.notify_text(ev, "2027-01-01T00:00:00Z"), "")


if __name__ == "__main__":
    unittest.main()
