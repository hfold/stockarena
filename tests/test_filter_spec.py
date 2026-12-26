"""
test_filter_spec.py — Le soglie esposte al sito devono coincidere coi filtri reali.

I filtri veri (src/portfolio/portfolio.py) sono lambda Python: non serializzabili, quindi il
frontend non puo' usarli. FILTER_SPEC in export_portfolio li ridichiara in forma di dati, per
il ranking filtrato e per evidenziare i valori fuori soglia di un titolo in portafoglio.

E' una duplicazione, e le duplicazioni divergono. Questo test la tiene onesta: applica
entrambi al ranking VERO e pretende la stessa selezione. Se qualcuno cambia una soglia in un
posto solo, qui diventa rosso invece di lasciare il sito a mostrare un criterio sbagliato.
"""
import os
import unittest

import pandas as pd

from src.export.export_portfolio import FILTER_SPEC
from src.paths import data
from src.portfolio.portfolio import PORTFOLIOS, filtered_ranking

RANKING = data("sp500_factor_ranking.csv")

# I profili si chiamano *_p nel CSV del ranking e senza suffisso nel JSON del frontend
# (export_json toglie "_p"). FILTER_SPEC usa i nomi del FRONTEND.
JSON_TO_CSV = {"value": "value_p", "quality": "quality_p", "momentum": "momentum_p",
               "lowrisk": "lowrisk_p", "growth": "growth_p", "upside": "upside_p",
               "smartmoney": "smart_bonus"}


def _apply_spec(d: pd.DataFrame, spec: dict) -> set:
    """Applica FILTER_SPEC come farebbe il frontend, sul CSV del ranking."""
    m = pd.Series(True, index=d.index)
    for col, thr in spec.get("all", {}).items():
        m &= d[JSON_TO_CSV[col]] >= thr
    for gruppo in spec.get("any", []):
        og = pd.Series(False, index=d.index)
        for col, thr in gruppo.items():
            og |= d[JSON_TO_CSV[col]] >= thr
        m &= og
    return set(d.loc[m, "ticker"])


@unittest.skipUnless(os.path.exists(RANKING), "serve il ranking generato")
class TestFilterSpec(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.d = pd.read_csv(RANKING)

    def test_ogni_portafoglio_ha_uno_spec(self):
        ids = {p["id"] for p in PORTFOLIOS}
        self.assertEqual(ids, set(FILTER_SPEC),
                         "ogni portafoglio deve avere le sue soglie esposte al sito")

    def test_spec_e_filtro_selezionano_gli_stessi_titoli(self):
        """IL TEST CHE CONTA: le due definizioni devono coincidere sul ranking reale."""
        for pf in PORTFOLIOS:
            with self.subTest(pf["id"]):
                veri = set(filtered_ranking(pf["filters"])["ticker"])
                esposti = _apply_spec(self.d, FILTER_SPEC[pf["id"]])
                self.assertEqual(
                    veri, esposti,
                    f"{pf['id']}: il filtro reale seleziona {len(veri)} titoli, "
                    f"le soglie esposte {len(esposti)}. "
                    f"Solo nel filtro: {sorted(veri - esposti)}. "
                    f"Solo nello spec: {sorted(esposti - veri)}")

    def test_colonne_dello_spec_esistono_nel_ranking(self):
        for pid, spec in FILTER_SPEC.items():
            cols = list(spec.get("all", {}))
            for g in spec.get("any", []):
                cols += list(g)
            for c in cols:
                with self.subTest(f"{pid}.{c}"):
                    self.assertIn(c, JSON_TO_CSV, f"{c} non e' un profilo noto")
                    self.assertIn(JSON_TO_CSV[c], self.d.columns)


if __name__ == "__main__":
    unittest.main(verbosity=2)
