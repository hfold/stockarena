"""Archivio dei bilanci con la data di deposito (src/collect/fundamentals_pit.py)."""
import os
import tempfile
import unittest
from unittest import mock

from src.collect import fundamentals_pit as fp


def _p(val, end, filed, form="10-K", start="2023-01-01", accn=None):
    return {"start": start, "end": end, "val": val, "fy": 2024, "fp": "FY", "form": form, "filed": filed,
            "accn": accn or f"acc-{filed}"}


FACTS = {"facts": {
    "us-gaap": {
        "NetIncomeLoss": {"units": {"USD": [
            _p(100, "2023-12-31", "2024-02-20"),                       # primo deposito
            _p(100, "2023-12-31", "2025-02-20"),                       # ripetuto come confronto: si scarta
            _p(110, "2023-12-31", "2025-06-01", form="10-K/A"),        # rettifica: si tiene
            _p(120, "2024-12-31", "2025-02-20", start="2024-01-01"),
            _p(90, "2007-12-31", "2008-02-20", start="2007-01-01"),    # prima del 2009: fuori
            _p(5, "2024-12-31", "2025-04-01", form="DEF 14A", start="2024-01-01"),  # non e' un bilancio
        ]}},
        "Assets": {"units": {"USD": [{"end": "2024-12-31", "val": 1000, "form": "10-K", "filed": "2025-02-20"}]}},
        "Goodwill": {"units": {"USD": [_p(7, "2024-12-31", "2025-02-20")]}},   # tenuta dal 14/12/2026
        "Revenues2": {"units": {"USD": [_p(8, "2024-12-31", "2025-02-20")]}},  # voce non tenuta
    },
    "dei": {"EntityCommonStockSharesOutstanding": {"units": {"shares": [
        {"end": "2025-02-10", "val": 50, "form": "10-K", "filed": "2025-02-20"}]}}},
}}


class TestEstratto(unittest.TestCase):
    def setUp(self):
        self.d = fp.extract("XYZ", FACTS)

    def test_confronti_scartati_rettifiche_tenute(self):
        ni = self.d[(self.d["tag"] == "NetIncomeLoss") & (self.d["end"] == "2023-12-31")]
        self.assertEqual(list(ni["val"]), [100, 110])
        self.assertEqual(list(ni["filed"]), ["2024-02-20", "2025-06-01"])

    def test_filtri(self):
        self.assertNotIn(90, list(self.d["val"]))          # depositato prima del 2009
        self.assertNotIn(5, list(self.d["val"]))           # DEF 14A
        self.assertIn("Goodwill", set(self.d["tag"]))
        self.assertNotIn("Revenues2", set(self.d["tag"]))
        self.assertIn("dei:EntityCommonStockSharesOutstanding", set(self.d["tag"]))
        a = self.d[self.d["tag"] == "Assets"].iloc[0]
        self.assertTrue(a["start"] is None or a["start"] != a["start"])   # valore a una data: niente inizio


class TestFileVPerTitolo(unittest.TestCase):
    def test_salva_rilegge_e_non_riscrive_se_uguale(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(fp, "OUT", os.path.join(tmp, "pit")):
            d = fp.extract("XYZ", FACTS)
            self.assertEqual(fp.save({"XYZ": d, "VUOTO": d.iloc[0:0]}), 1)
            self.assertEqual(sorted(os.listdir(fp.OUT)), ["XYZ.csv.gz"])
            back = fp.load()
            self.assertEqual(len(back), len(d))
            self.assertEqual(set(back["ticker"]), {"XYZ"})
            self.assertEqual(fp.save({"XYZ": d}), 0)                     # nulla di nuovo: file intatto
            d2 = d.copy(); d2.loc[d2.index[0], "val"] = 999
            self.assertEqual(fp.save({"XYZ": d2}), 1)
            self.assertIn(999, list(fp.load(["XYZ"])["val"]))

    def test_archivio_assente(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(fp, "OUT", os.path.join(tmp, "manca")):
            self.assertEqual(len(fp.load()), 0)


if __name__ == "__main__":
    unittest.main()
