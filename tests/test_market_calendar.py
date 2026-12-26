"""
test_market_calendar.py — Scansione degli indici EDGAR: weekend e recupero.

Il bug del 2026-09-04: il crawler usciva con break sul primo giorno senza indice, e siccome
nel weekend l'indice non esiste, si bloccava al primo SABATO. Il checkpoint restava fermo e
i giorni feriali successivi non venivano piu' processati — senza che nessun check se ne
accorgesse (i dati erano VECCHI, non corrotti: ranking completo, JSON validi, tutto verde).

NB questi test erano 19 e coprivano anche un calendario di borsa completo (festivi osservati
dal price cache + ricorrenze dedotte). Rimosso: ~66 righe per risparmiare UN run di ritardo
sui 7 festivi l'anno, mentre il crawler recupera da solo al run successivo. La complessita'
non era giustificata, e piu' logiche di data sovrapposte sono state la causa dei bug.

Nessuna rete: l'indice EDGAR e' iniettato (fake).

Uso:  python -m unittest discover tests -v
"""
import datetime
import unittest

from src.orchestrate import refresh_orchestrator as ro

D = datetime.date.fromisoformat


class TestIsMarketDay(unittest.TestCase):
    """is_market_day() decide se interrogare l'indice EDGAR di un giorno o saltarlo."""

    def test_weekend_saltato(self):
        """IL BUG ORIGINALE: il crawler usciva con break sul sabato (403 permanente) e il
        checkpoint non avanzava mai oltre il primo weekend."""
        self.assertFalse(ro.is_market_day(D("2026-08-29")), "sabato")
        self.assertFalse(ro.is_market_day(D("2026-08-30")), "domenica")

    def test_feriali_interrogati(self):
        for d in ["2026-08-28", "2026-08-31", "2026-09-01", "2026-09-02", "2026-09-03"]:
            self.assertTrue(ro.is_market_day(D(d)), f"{d} e' un giorno feriale")

    def test_festivo_e_un_feriale_qualunque(self):
        """Un festivo di borsa NON e' riconosciuto, ed e' voluto: il crawler lo interroga,
        non trova l'indice, si ferma, e il run del giorno dopo recupera tutto."""
        self.assertTrue(ro.is_market_day(D("2026-07-03")), "Independence Day: interrogato")


class FakeIndex:
    """Sostituisce daily_index_events: None dove l'indice EDGAR non esiste."""

    def __init__(self, disponibili, eventi=None):
        self.disponibili = {D(x) if isinstance(x, str) else x for x in disponibili}
        self.eventi = eventi or {}
        self.interrogati = []

    def __call__(self, day, our_ciks):
        self.interrogati.append(day)
        if day not in self.disponibili:
            return None
        base = {"4": set(), "8-K": set(), "10-Q": set(), "10-K": set()}
        base.update(self.eventi.get(day, {}))
        return base


def _has_later_index(day, today, idx_fn):
    """Copia fedele di refresh_orchestrator._has_later_index() sull'indice fake: c'e' un
    feriale dopo `day` con l'indice gia' pubblicato? Se si', il buco era un festivo."""
    d = day + datetime.timedelta(days=1)
    while d < today:
        if ro.is_market_day(d) and idx_fn(d, set()) is not None:
            return True
        d += datetime.timedelta(days=1)
    return False


def _scan(start, today, idx_fn):
    """Copia fedele del ciclo di scansione di refresh_orchestrator.main().
    Ritorna (last_ok, eventi_visti, giorni_letti)."""
    day, last_ok, visti, letti = start, None, {"4": set(), "8-K": set()}, []
    while day < today:
        ev = idx_fn(day, set())
        if ev is None:
            if not ro.is_market_day(day):          # weekend: indice mai pubblicato
                last_ok = day
                day += datetime.timedelta(days=1)
                continue
            if _has_later_index(day, today, idx_fn):   # festivo: c'e' indice dopo -> scavalco
                last_ok = day
                day += datetime.timedelta(days=1)
                continue
            break                                   # vero "non ancora pubblicato": mi fermo
        visti["4"] |= ev["4"]
        visti["8-K"] |= ev["8-K"]
        last_ok = day
        letti.append(day)
        day += datetime.timedelta(days=1)
    return last_ok, visti, letti


class TestScansione(unittest.TestCase):

    def test_supera_il_weekend(self):
        """IL BUG: dal venerdi 28/08 il crawler doveva arrivare al giovedi 3/09 attraversando
        il weekend. Prima si fermava al sabato e perdeva 4 giorni feriali di filing."""
        idx = FakeIndex(["2026-08-31", "2026-09-01", "2026-09-02", "2026-09-03"],
                        eventi={D("2026-09-01"): {"4": {111}},
                                D("2026-09-03"): {"4": {222}, "8-K": {333}}})
        last_ok, visti, letti = _scan(D("2026-08-29"), D("2026-09-04"), idx)
        self.assertEqual(last_ok, D("2026-09-03"), "il checkpoint deve arrivare al 3/09")
        self.assertEqual(len(letti), 4, "4 giorni feriali letti")
        self.assertEqual(visti["4"], {111, 222})
        self.assertEqual(visti["8-K"], {333})

    def test_si_ferma_su_feriale_senza_indice(self):
        """Indice non ancora pronto (nessun indice dopo il buco): il checkpoint NON avanza
        oltre il buco, cosi' non scavalca dati che potrebbero ancora arrivare.
        NB il crawler puo' INTERROGARE i giorni dopo (lo fa _has_later_index per capire se il
        buco e' un festivo), ma non li LEGGE ne' li consolida: last_ok resta indietro."""
        idx = FakeIndex(["2026-09-01"])                   # il 2/09 e il 3/09 mancano
        last_ok, _, letti = _scan(D("2026-09-01"), D("2026-09-04"), idx)
        self.assertEqual(last_ok, D("2026-09-01"), "si ferma al giorno prima del buco")
        self.assertNotIn(D("2026-09-02"), letti, "il buco non viene letto")
        self.assertNotIn(D("2026-09-03"), letti, "non consolida oltre il buco")

    def test_scavalca_festivo_infrasettimanale(self):
        """IL BUG del 2026-09-07 (Labor Day): un festivo di borsa e' un feriale (is_market_day
        True) ma EDGAR non pubblica l'indice, MAI. Il vecchio codice lo trattava come "indice
        non ancora pronto" e faceva break -> il checkpoint restava fermo per SEMPRE, run dopo
        run, mentre prezzi e ranking avanzavano e il sito mostrava segnali insider/buyback
        congelati in silenzio. Il fix distingue festivo da ritardo guardando avanti: se un
        giorno DOPO ha l'indice, il buco era un festivo -> lo scavalco."""
        # 7/09 (lun, festivo) manca; 8-9-10 ci sono. Deve scavalcare il 7 e arrivare al 10.
        idx = FakeIndex(["2026-09-08", "2026-09-09", "2026-09-10"],
                        eventi={D("2026-09-08"): {"4": {101}},
                                D("2026-09-10"): {"8-K": {202}}})
        last_ok, visti, letti = _scan(D("2026-09-07"), D("2026-09-11"), idx)
        self.assertEqual(last_ok, D("2026-09-10"), "il checkpoint deve arrivare al 10, non fermarsi al 6")
        self.assertEqual(letti, [D("2026-09-08"), D("2026-09-09"), D("2026-09-10")],
                         "i 3 giorni dopo il festivo vengono letti")
        self.assertEqual(visti["4"], {101})
        self.assertEqual(visti["8-K"], {202})

    def test_ultimo_giorno_mancante_non_scavalca(self):
        """Il rovescio: se il buco e' l'ULTIMO giorno (niente indice dopo), NON e' un festivo
        ma un ritardo di pubblicazione -> mi fermo, senza scavalcarlo per sbaglio."""
        # 8-9 ci sono, 10 (ultimo prima di today=11) manca: e' l'indice non ancora pronto.
        idx = FakeIndex(["2026-09-08", "2026-09-09"])
        last_ok, _, letti = _scan(D("2026-09-08"), D("2026-09-11"), idx)
        self.assertEqual(last_ok, D("2026-09-09"), "si ferma al 9, non scavalca il 10 mancante")
        self.assertEqual(letti, [D("2026-09-08"), D("2026-09-09")])

    def test_recupera_al_run_successivo(self):
        """Il corollario del test sopra: fermarsi non perde nulla. Al run dopo, con l'indice
        disponibile, la scansione riparte dal checkpoint e recupera tutti i giorni."""
        idx = FakeIndex(["2026-09-01", "2026-09-02", "2026-09-03"],
                        eventi={D("2026-09-02"): {"4": {777}}})
        last_ok, visti, letti = _scan(D("2026-09-01"), D("2026-09-04"), idx)
        self.assertEqual(last_ok, D("2026-09-03"))
        self.assertIn(777, visti["4"], "l'evento del giorno prima saltato viene recuperato")

    def test_range_vuoto_non_esplode(self):
        """Checkpoint gia' allineato: nessun giorno da processare."""
        idx = FakeIndex([])
        last_ok, _, letti = _scan(D("2026-09-04"), D("2026-09-04"), idx)
        self.assertIsNone(last_ok)
        self.assertEqual(letti, [])
        self.assertEqual(idx.interrogati, [])


class TestAllarmeStaleness(unittest.TestCase):
    """L'allarme "raccolta FERMA" va misurato sui GIORNI LETTI, non su last_ok: attraversare
    un weekend fa avanzare last_ok senza leggere nessun indice, quindi un crawler bloccato il
    lunedi sembrerebbe "avanzato" grazie al sabato."""

    @staticmethod
    def _allarme(start, today, letti):
        attesi = [d for d in (start + datetime.timedelta(days=i)
                              for i in range(max((today - start).days, 0)))
                  if ro.is_market_day(d)]
        return bool(attesi) and not letti, len(attesi)

    def test_bloccato_dopo_il_weekend_da_allarme(self):
        idx = FakeIndex([])                                  # EDGAR muto sui feriali
        last_ok, _, letti = _scan(D("2026-08-29"), D("2026-09-02"), idx)
        self.assertEqual(last_ok, D("2026-08-30"), "last_ok avanza col weekend")
        self.assertEqual(letti, [], "ma nessun giorno e' stato letto")
        allarme, n = self._allarme(D("2026-08-29"), D("2026-09-02"), letti)
        self.assertTrue(allarme, f"{n} giorni in attesa e 0 letti -> allarme")

    def test_scansione_sana_nessun_allarme(self):
        idx = FakeIndex(["2026-08-31", "2026-09-01"])
        _, _, letti = _scan(D("2026-08-29"), D("2026-09-02"), idx)
        self.assertEqual(len(letti), 2)
        self.assertFalse(self._allarme(D("2026-08-29"), D("2026-09-02"), letti)[0])

    def test_solo_weekend_nessun_allarme(self):
        """Range che contiene solo sabato e domenica: niente da leggere, niente allarme."""
        allarme, n = self._allarme(D("2026-09-05"), D("2026-09-07"), [])
        self.assertEqual(n, 0)
        self.assertFalse(allarme)


class TestSelfcheckOrchestrator(unittest.TestCase):
    """L'orchestrator non parte se questa suite e' rossa: un giorno saltato per errore
    avanza comunque il checkpoint -> perdita silenziosa.

    NB: NON si testa selfcheck_calendar() eseguendolo — lancia questa stessa suite, quindi
    ricorsione (c'e' una guardia di rientro nel codice). Si testa il COLLEGAMENTO: main()
    reagisce al suo esito."""

    def test_main_non_parte_se_i_test_falliscono(self):
        import contextlib
        import io
        import unittest.mock as mock
        buf = io.StringIO()
        with mock.patch.object(ro, "selfcheck_calendar", return_value=False):
            with contextlib.redirect_stdout(buf):
                with self.assertRaises(SystemExit) as cm:
                    ro.main(no_prices=True)
        self.assertEqual(cm.exception.code, 1)
        self.assertIn("non scansiono EDGAR", buf.getvalue(),
                      "deve spiegare perche' non parte, non uscire in silenzio")

    def test_since_bypassa_il_gate(self):
        """--since e' una ricostruzione manuale su un range esplicito: l'utente sa cosa fa."""
        import unittest.mock as mock
        chiamate = []
        with mock.patch.object(ro, "selfcheck_calendar",
                               side_effect=lambda: chiamate.append(1) or True):
            with mock.patch.object(ro.pd, "read_csv", side_effect=RuntimeError("stop")):
                with self.assertRaises(RuntimeError):
                    ro.main(no_prices=True, since="2026-09-01")
        self.assertEqual(chiamate, [], "con --since il gate non va interrogato")


if __name__ == "__main__":
    unittest.main(verbosity=2)
