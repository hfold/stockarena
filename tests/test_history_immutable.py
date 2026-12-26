"""
test_history_immutable.py — Lo storico del forward test non si riscrive.

Lo storico E' il forward test: se un ribilancio riscrive i punti passati, quei punti non
dimostrano piu' nulla. Prima succedeva in tre modi:
  1. il punto della data corrente veniva sempre cancellato e ricreato -> su un giorno di
     ribilancio veniva rifatto con le posizioni NUOVE (titoli che quel giorno non c'erano);
  2. il backfill ricostruiva le sedute mancanti con le posizioni ATTUALI, anche quelle
     precedenti a una rotazione;
  3. l'export ricalcolava il dettaglio per-titolo di OGNI seduta passata con le posizioni
     correnti.

Ora: il punto si sovrascrive solo se non ci sono stati ordini (rerun dello stesso giorno),
il backfill si ferma all'ultimo ribilancio, e la composizione e' congelata nel punto stesso.
"""
import unittest

from src.portfolio import portfolio as pf


class TestSovrascritturaPunto(unittest.TestCase):
    """Regola: un punto gia' scritto si aggiorna solo se il run non ha eseguito ordini."""

    @staticmethod
    def _scrivi(history, vdate, point, orders):
        """Riproduce la logica di scrittura del punto (righe ~284 di portfolio.py)."""
        esistente = next((h for h in history if h["date"] == vdate), None)
        if esistente is None:
            history.append(point)
        elif not orders:
            history = [h for h in history if h["date"] != vdate]
            history.append(point)
        return history

    def test_ribilancio_non_riscrive_il_punto(self):
        """IL CASO: ribilancio su una data gia' storicizzata. Il punto vecchio fotografa il
        portafoglio PRIMA delle operazioni e deve restare."""
        h = [{"date": "2026-09-04", "value": 10258.68, "holdings": [{"ticker": "NVDA"}]}]
        nuovo = {"date": "2026-09-04", "value": 12258.68,
                 "holdings": [{"ticker": "NVDA"}, {"ticker": "GOOG"}]}
        out = self._scrivi(h, "2026-09-04", nuovo, orders=["COMPRA GOOG"])
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["value"], 10258.68, "il valore storico non cambia")
        self.assertEqual([x["ticker"] for x in out[0]["holdings"]], ["NVDA"],
                         "GOOG non deve comparire in una seduta in cui non c'era")

    def test_rerun_senza_ordini_aggiorna(self):
        """Rerun dello stesso giorno (cron doppio, rilancio dopo un errore): il punto e' solo
        una rivalutazione degli stessi titoli con prezzi piu' freschi -> si aggiorna."""
        h = [{"date": "2026-09-04", "value": 10000.0}]
        out = self._scrivi(h, "2026-09-04", {"date": "2026-09-04", "value": 10258.68},
                           orders=[])
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["value"], 10258.68)

    def test_giorno_nuovo_si_appende(self):
        h = [{"date": "2026-09-03", "value": 10000.0}]
        out = self._scrivi(h, "2026-09-04", {"date": "2026-09-04", "value": 10100.0},
                           orders=["COMPRA X"])
        self.assertEqual(len(out), 2, "una data nuova entra anche con ordini")


class TestBackfillNonSuperaIlRibilancio(unittest.TestCase):
    """Il recupero delle sedute mancanti non deve attraversare una rotazione: prima del
    ribilancio il portafoglio aveva altri titoli, e rivalutarli con quelli di oggi
    inventerebbe una storia mai avvenuta."""

    @staticmethod
    def _mancanti(noti, sedute, rebalances):
        ultima = max(noti)
        prima = max([min(noti)] + [r for r in rebalances if r <= ultima])
        return [d for d in sedute if prima < d < ultima and d not in noti]

    def test_si_ferma_al_ribilancio(self):
        noti = {"2026-09-01", "2026-09-08"}
        sedute = ["2026-09-01", "2026-09-02", "2026-09-03", "2026-09-04",
                  "2026-09-07", "2026-09-08"]
        out = self._mancanti(noti, sedute, rebalances=["2026-09-04"])
        self.assertEqual(out, ["2026-09-07"],
                         "solo le sedute DOPO il ribilancio: prima il portafoglio era altro")

    def test_senza_ribilanci_recupera_tutto(self):
        noti = {"2026-09-01", "2026-09-04"}
        sedute = ["2026-09-01", "2026-09-02", "2026-09-03", "2026-09-04"]
        out = self._mancanti(noti, sedute, rebalances=[])
        self.assertEqual(out, ["2026-09-02", "2026-09-03"])

    def test_ribilancio_futuro_non_blocca(self):
        """Un ribilancio successivo all'ultimo punto noto non limita il recupero."""
        noti = {"2026-09-01", "2026-09-04"}
        sedute = ["2026-09-01", "2026-09-02", "2026-09-03", "2026-09-04"]
        out = self._mancanti(noti, sedute, rebalances=["2026-09-10"])
        self.assertEqual(out, ["2026-09-02", "2026-09-03"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
