"""Pagine DAILY NEWS: una per seduta, ricostruite se saltate (25/11/2026)."""
import json
import os
import tempfile
import unittest
from unittest import mock

import pandas as pd

from src.export import export_daily as ed

S = ["2026-11-16", "2026-11-17", "2026-11-18", "2026-11-19", "2026-11-20", "2026-11-23", "2026-11-24"]


class TestPiano(unittest.TestCase):
    def test_giro_normale_una_pagina(self):
        ex = {ed.page_day(s): s for s in S[:-1]}
        todo, frozen = ed.plan(ex, S, today="2026-11-25")
        self.assertEqual(todo, [("2026-11-25", "2026-11-24", False)])
        self.assertNotIn("2026-11-25", frozen)

    def test_lunedi_pagina_nuova_e_sabato_intatto(self):
        """21/12: il giro del lunedi' fa la pagina di OGGI con la seduta del venerdi'; quella del sabato non si tocca."""
        ex = {ed.page_day(s): s for s in S[:5]}          # ultima: sabato 21 (seduta di venerdi' 20)
        todo, frozen = ed.plan(ex, S[:5], today="2026-11-23")   # lunedi' 04:00: ultima seduta ancora venerdi'
        self.assertEqual(todo, [("2026-11-23", "2026-11-20", False)])
        self.assertIn("2026-11-21", frozen)
        ex["2026-11-23"] = "2026-11-20"                   # giro ripetuto il lunedi': aggiorna la pagina del lunedi'
        todo, frozen = ed.plan(ex, S[:5], today="2026-11-23")
        self.assertEqual(todo, [("2026-11-23", "2026-11-20", False)])
        self.assertIn("2026-11-21", frozen)

    def test_sabato_e_domenica_aggiornano_la_pagina_del_sabato(self):
        ex = {ed.page_day(s): s for s in S[:5]}
        for oggi in ("2026-11-21", "2026-11-22"):        # giro ripetuto il sabato, giro a mano la domenica
            self.assertEqual(ed.plan(ex, S[:5], today=oggi)[0], [("2026-11-21", "2026-11-20", False)])

    def test_lunedi_senza_la_pagina_del_sabato(self):
        """Giro del sabato saltato: si fa la pagina della seduta (sabato), come prima."""
        ex = {ed.page_day(s): s for s in S[:4]}
        todo, _ = ed.plan(ex, S[:5], today="2026-11-23")
        self.assertEqual(todo, [("2026-11-21", "2026-11-20", False)])

    def test_sedute_saltate_e_pagina_sbagliata(self):
        # 21-24/11: mancano 20 e 23; la pagina del 18 era della seduta 18 (fatta a mercato aperto)
        ex = {"2026-11-17": "2026-11-16", "2026-11-18": "2026-11-18", "2026-11-19": "2026-11-18",
              "2026-11-20": "2026-11-19"}
        todo, frozen = ed.plan(ex, S, today="2026-11-25")
        self.assertEqual(todo, [("2026-11-18", "2026-11-17", True), ("2026-11-21", "2026-11-20", True),
                                ("2026-11-24", "2026-11-23", True), ("2026-11-25", "2026-11-24", False)])
        self.assertEqual(frozen, ["2026-11-17", "2026-11-19", "2026-11-20"])


class TestNotizie(unittest.TestCase):
    def test_ogni_notizia_in_una_sola_pagina(self):
        with tempfile.TemporaryDirectory() as d:
            nd, od = os.path.join(d, "news"), os.path.join(d, "daily")
            os.makedirs(nd); os.makedirs(od)
            rows = [  # (titolo, pubblicata, raccolta)
                ("gia' sul 20", "2026-11-19T15:00:00Z", "2026-11-20T01:20:00Z"),
                ("venerdi'", "2026-11-20T18:00:00Z", "2026-11-24T22:50:00Z"),
                ("domenica", "2026-11-22T10:00:00Z", "2026-11-24T22:50:00Z"),
                ("lunedi'", "2026-11-23T16:00:00Z", "2026-11-24T22:50:00Z"),
                ("martedi'", "2026-11-24T16:00:00Z", "2026-11-24T22:50:00Z"),
                ("senza data", None, "2026-11-24T22:50:00Z")]
            pd.DataFrame([{"title": t, "published": p, "collected_at": c, "source": "yahoo", "url": t, "ticker": None}
                          for t, p, c in rows]).to_csv(os.path.join(nd, "news_2026-11.csv"), index=False)
            json.dump({"news": [{"title": "gia' sul 20", "source": "yahoo"}]}, open(os.path.join(od, "2026-11-20.json"), "w"))
            with mock.patch.object(ed.cc, "NEWS_DIR", nd), mock.patch.object(ed, "OUT_DIR", od):
                sp = ed._news_split(["2026-11-21", "2026-11-24", "2026-11-25"], ["2026-11-20"])
        got = {p: sorted(sp[p]["title"]) for p in sp}
        self.assertEqual(got["2026-11-21"], ["venerdi'"])
        self.assertEqual(got["2026-11-24"], ["domenica", "lunedi'"])
        self.assertEqual(got["2026-11-25"], ["martedi'", "senza data"])

    def test_giro_la_sera_della_seduta(self):
        """02/12: giro alle 22:38 UTC del 1/12 (cron in ritardo) -> pagina del 2/12 fatta lo stesso giorno UTC della
        pagina del 1/12: le notizie raccolte il 1/12 dopo quella pagina vanno nel 2/12 (prima: 0 notizie)."""
        with tempfile.TemporaryDirectory() as d:
            nd, od = os.path.join(d, "news"), os.path.join(d, "daily")
            os.makedirs(nd); os.makedirs(od)
            rows = [("mattina", "2026-12-01T10:00:00Z", "2026-12-01T12:10:00Z"),
                    ("seduta", "2026-12-01T18:00:00Z", "2026-12-01T22:40:00Z")]
            pd.DataFrame([{"title": t, "published": p, "collected_at": c, "source": "yahoo", "url": t, "ticker": None}
                          for t, p, c in rows]).to_csv(os.path.join(nd, "news_2026-12.csv"), index=False)
            json.dump({"news": [{"title": "mattina", "source": "yahoo"}]}, open(os.path.join(od, "2026-12-01.json"), "w"))
            with mock.patch.object(ed.cc, "NEWS_DIR", nd), mock.patch.object(ed, "OUT_DIR", od):
                sp = ed._news_split(["2026-12-02"], ["2026-12-01"])
        self.assertEqual(sorted(sp["2026-12-02"]["title"]), ["seduta"])

    def test_pagina_del_lunedi_prende_le_notizie_del_weekend(self):
        """Sabato pubblicato e congelato: le notizie del venerdi' gia' li' non si ripetono, il resto va nel lunedi'."""
        with tempfile.TemporaryDirectory() as d:
            nd, od = os.path.join(d, "news"), os.path.join(d, "daily")
            os.makedirs(nd); os.makedirs(od)
            rows = [("venerdi'", "2026-12-18T18:00:00Z", "2026-12-19T05:00:00Z"),
                    ("venerdi' tardi", "2026-12-18T23:00:00Z", "2026-12-21T04:10:00Z"),
                    ("domenica", "2026-12-20T10:00:00Z", "2026-12-21T04:10:00Z"),
                    ("lunedi'", "2026-12-21T02:00:00Z", "2026-12-21T04:10:00Z")]
            pd.DataFrame([{"title": t, "published": p, "collected_at": c, "source": "yahoo", "url": t, "ticker": None}
                          for t, p, c in rows]).to_csv(os.path.join(nd, "news_2026-12.csv"), index=False)
            json.dump({"news": [{"title": "venerdi'", "source": "yahoo"}]}, open(os.path.join(od, "2026-12-19.json"), "w"))
            with mock.patch.object(ed.cc, "NEWS_DIR", nd), mock.patch.object(ed, "OUT_DIR", od):
                sp = ed._news_split(["2026-12-21"], ["2026-12-19"])
        self.assertEqual(sorted(sp["2026-12-21"]["title"]), ["domenica", "lunedi'", "venerdi' tardi"])


if __name__ == "__main__":
    unittest.main()
