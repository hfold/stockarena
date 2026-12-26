"""
test_ranking_history.py — Lo storico del ranking non deve duplicare ne' perdere sedute.

E' un archivio append-only che si accumula da oggi in avanti: un giorno scritto male non e'
ricostruibile (il ranking viene sovrascritto a ogni run). Le due proprieta' che contano sono
l'IDEMPOTENZA (rilanciare lo stesso giorno sostituisce, non duplica) e il fatto che le sedute
gia' registrate non vengano toccate.
"""
import os
import tempfile
import unittest
import unittest.mock as mock

import pandas as pd

from src.rank import ranking_history as rh


def _ranking(n=5, shift=0):
    """Un ranking finto: n titoli, con rank/score spostabili per simulare un giorno diverso."""
    return pd.DataFrame({
        "ticker": [f"T{i}" for i in range(n)],
        "rank": [i + 1 + shift for i in range(n)],
        "score_100": [90 - i * 5 + shift for i in range(n)],
        "value_p": [50] * n, "quality_p": [50] * n, "momentum_p": [50] * n,
        "lowrisk_p": [50] * n, "growth_p": [50] * n, "upside_p": [50] * n,
        "smart_bonus": [0] * n,
    })


class TestAppend(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".csv", delete=False)
        self.tmp.close()
        os.unlink(self.tmp.name)                      # parto da "file inesistente"
        self.patch = mock.patch.object(rh, "HISTORY", self.tmp.name)
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        if os.path.exists(self.tmp.name):
            os.unlink(self.tmp.name)

    def test_prima_scrittura(self):
        n = rh.append(_ranking(), day="2026-09-04", verbose=False)
        self.assertEqual(n, 5)
        h = rh.load()
        self.assertEqual(len(h), 5)
        self.assertEqual(h["date"].nunique(), 1)

    def test_rilancio_stesso_giorno_sostituisce(self):
        """IDEMPOTENZA: il run puo' girare due volte (cron doppio, rilancio dopo errore).
        Il secondo ranking e' piu' aggiornato, non un dato nuovo -> sostituisce."""
        rh.append(_ranking(), day="2026-09-04", verbose=False)
        rh.append(_ranking(shift=10), day="2026-09-04", verbose=False)
        h = rh.load()
        self.assertEqual(len(h), 5, "non deve duplicare la seduta")
        self.assertEqual(h["rank"].min(), 11, "deve valere l'ultimo ranking scritto")

    def test_giorni_diversi_si_accumulano(self):
        rh.append(_ranking(), day="2026-09-03", verbose=False)
        rh.append(_ranking(shift=1), day="2026-09-04", verbose=False)
        h = rh.load()
        self.assertEqual(len(h), 10)
        self.assertEqual(h["date"].nunique(), 2)

    def test_seduta_precedente_non_viene_toccata(self):
        """Scrivere oggi non deve alterare ieri: lo storico e' la memoria del sistema."""
        rh.append(_ranking(), day="2026-09-03", verbose=False)
        prima = rh.load()
        ieri = prima[prima["date"] == "2026-09-03"]["rank"].tolist()
        rh.append(_ranking(shift=99), day="2026-09-04", verbose=False)
        dopo = rh.load()
        self.assertEqual(dopo[dopo["date"] == "2026-09-03"]["rank"].tolist(), ieri)

    def test_storico_ordinato_per_data_e_rank(self):
        rh.append(_ranking(shift=1), day="2026-09-04", verbose=False)
        rh.append(_ranking(), day="2026-09-03", verbose=False)   # inserita DOPO ma precedente
        h = rh.load()
        self.assertTrue(h["date"].is_monotonic_increasing, "le date devono restare ordinate")

    def test_colonne_mancanti_non_bloccano(self):
        """Un ranking senza qualche colonna (versione vecchia) va storicizzato lo stesso."""
        rk = _ranking().drop(columns=["smart_bonus", "upside_p"])
        rh.append(rk, day="2026-09-04", verbose=False)
        self.assertEqual(len(rh.load()), 5)


class TestSnapshot(unittest.TestCase):

    def test_tiene_solo_le_colonne_previste(self):
        rk = _ranking()
        rk["colonna_di_troppo"] = 1
        snap = rh.snapshot(rk, "2026-09-04")
        self.assertNotIn("colonna_di_troppo", snap.columns)
        self.assertEqual(snap["date"].iloc[0], "2026-09-04")
        self.assertEqual(list(snap.columns)[0], "date", "la data deve essere la prima colonna")


if __name__ == "__main__":
    unittest.main(verbosity=2)
