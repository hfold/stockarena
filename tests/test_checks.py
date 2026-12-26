"""
test_checks.py — Allarme di FRESCHEZZA del checkpoint EDGAR.

Il bug del 2026-09-07 (Labor Day): il crawler si e' bloccato su un festivo infrasettimanale e
il checkpoint EDGAR e' rimasto fermo mentre prezzi e ranking avanzavano. L'allarme in checks.py
misura il ritardo in SEDUTE di borsa, ma la soglia era 3: un blocco che cresce di 1 seduta al
giorno restava invisibile per 3 giorni, col sito che pubblicava segnali insider/buyback
congelati. Questi test bloccano la soglia (se qualcuno la rialza, il conteggio si rompe) e
verificano il conteggio delle sedute su cui l'allarme si basa.

Nessuna rete, nessun file: il calendario di sedute e' iniettato.

Uso:  python -m unittest tests.test_checks -v
"""
import unittest

import numpy as np
import pandas as pd

from src import checks

D = pd.Timestamp


def cal(*giorni):
    """Calendario di sedute (come l'indice del price cache) dai giorni dati."""
    return pd.DatetimeIndex([D(g) for g in giorni])


class TestSeduteDa(unittest.TestCase):
    """sedute_da conta le sedute di BORSA dopo il checkpoint, non i giorni di calendario:
    un weekend o un festivo tra checkpoint e oggi NON aumentano il ritardo."""

    def test_allineato_zero(self):
        c = cal("2026-09-08", "2026-09-09", "2026-09-10")
        self.assertEqual(checks.sedute_da(c, "2026-09-10"), 0, "checkpoint = ultima seduta")

    def test_una_seduta_indietro(self):
        c = cal("2026-09-08", "2026-09-09", "2026-09-10")
        self.assertEqual(checks.sedute_da(c, "2026-09-09"), 1)

    def test_festivo_non_conta_come_seduta(self):
        """Labor Day 7/09 non e' nel calendario delle sedute: tra checkpoint 4/09 e le sedute
        8-9-10 il ritardo e' 3, non 4 — il festivo non aggiunge ritardo."""
        c = cal("2026-09-04", "2026-09-08", "2026-09-09", "2026-09-10")
        self.assertEqual(checks.sedute_da(c, "2026-09-04"), 3)

    def test_weekend_non_conta(self):
        c = cal("2026-09-04", "2026-09-08")   # 5-6-7 = weekend+festivo, saltati
        self.assertEqual(checks.sedute_da(c, "2026-09-04"), 1)


class TestSogliaAllarmeEdgar(unittest.TestCase):
    """La regola bloccante: lag <= EDGAR_LAG_MAX. Il bug era che con soglia 3 lo stallo del
    Labor Day non bloccava finche' il ritardo non arrivava a 4 (quarto giorno)."""

    def test_soglia_e_due(self):
        self.assertEqual(checks.EDGAR_LAG_MAX, 2,
                         "alzare la soglia ritarda l'allarme di 1 giorno per unita': fu il bug")

    def test_ritardo_fisiologico_passa(self):
        """1 seduta (EDGAR pubblica un giorno dopo i prezzi) e 2 (margine cron) NON bloccano."""
        self.assertLessEqual(1, checks.EDGAR_LAG_MAX)
        self.assertLessEqual(2, checks.EDGAR_LAG_MAX)

    def test_stallo_al_terzo_giorno_blocca(self):
        """Il caso Labor Day: al 3o giorno di stallo (ritardo 3) l'allarme DEVE scattare.
        Con la vecchia soglia 3 passava; con 2 blocca un giorno prima."""
        c = cal("2026-09-04", "2026-09-08", "2026-09-09", "2026-09-10")
        lag = checks.sedute_da(c, "2026-09-04")     # checkpoint fermo al 4, stallo dal 7
        self.assertEqual(lag, 3)
        self.assertGreater(lag, checks.EDGAR_LAG_MAX, "ritardo 3 > 2 -> deve bloccare")


class TestTickerFermi(unittest.TestCase):
    """Un ticker consolidato che smette di aggiornarsi = download fallito in silenzio (bug
    PFE: null per 3 sedute, passato inosservato finche' non ha fatto crashare l'export)."""

    @staticmethod
    def _cache(**colonne):
        """DataFrame prezzi con 8 sedute: serie abbastanza lunga (>3 non-null) da NON essere
        scambiata per IPO recente. colonne = {ticker: [8 valori]}, np.nan per i buchi."""
        idx = cal("2026-09-02", "2026-09-03", "2026-09-04", "2026-09-08",
                  "2026-09-09", "2026-09-10", "2026-09-11", "2026-09-12")
        return pd.DataFrame(colonne, index=idx)

    def test_ticker_fermo_da_tre_sedute_rilevato(self):
        c = self._cache(
            AAA=[10, 11, 12, 13, 14, 15, 16, 17],                    # sano
            PFE=[10, 11, 12, 13, 14, np.nan, np.nan, np.nan])        # fermo da 3 sedute
        self.assertEqual(checks.ticker_fermi(c, 3), ["PFE"])

    def test_ticker_sano_non_rilevato(self):
        c = self._cache(AAA=[10, 11, 12, 13, 14, 15, 16, 17],
                        BBB=[5, 6, 7, 8, 9, 10, 11, 12])
        self.assertEqual(checks.ticker_fermi(c, 3), [])

    def test_buco_singolo_non_e_fermo(self):
        """Un solo giorno mancante (non tutte le ultime 3) non e' un ticker fermo."""
        c = self._cache(AAA=[10, 11, 12, 13, 14, 15, np.nan, 17])    # buco isolato, poi riprende
        self.assertEqual(checks.ticker_fermi(c, 3), [])

    def test_serie_corta_esclusa(self):
        """IPO/reingresso recente: pochi valori (<=3) e poi null non e' un download fallito."""
        c = self._cache(NEW=[10, 11, np.nan, np.nan, np.nan, np.nan, np.nan, np.nan])  # 2 non-null
        self.assertEqual(checks.ticker_fermi(c, 3), [], "serie corta: null legittimi")

    def test_piu_ticker_fermi_ordinati(self):
        c = self._cache(
            ZZZ=[1, 2, 3, 4, 5, np.nan, np.nan, np.nan],
            AAA=[3, 4, 5, 6, 7, np.nan, np.nan, np.nan],
            OK=[5, 6, 7, 8, 9, 10, 11, 12])
        self.assertEqual(checks.ticker_fermi(c, 3), ["AAA", "ZZZ"], "ordinati alfabeticamente")

    def test_fuori_universo_ignorato(self):
        """Un titolo USCITO dall'S&P500 (fuori universo) che smette di aggiornarsi NON e' un
        download fallito -> ignorato, non deve bloccare il deploy (bug BLDR/CTVA/... ott-2026)."""
        c = self._cache(
            VIVO=[10, 11, 12, 13, 14, np.nan, np.nan, np.nan],   # ancora nell'indice, bucato
            USCITO=[5, 6, 7, 8, 9, np.nan, np.nan, np.nan])       # uscito dall'indice, fermo
        # senza universo: entrambi rilevati (comportamento storico)
        self.assertEqual(checks.ticker_fermi(c, 3), ["USCITO", "VIVO"])
        # con universo (solo VIVO attivo): USCITO ignorato, VIVO ancora preso
        self.assertEqual(checks.ticker_fermi(c, 3, universo={"VIVO"}), ["VIVO"])

    def test_detenuto_fuori_universo_controllato(self):
        """Un titolo uscito dall'indice ma ANCORA DETENUTO da un portfolio resta nell'universo
        passato -> se si buca lo vogliamo sapere (il portfolio non puo' valorizzarlo)."""
        c = self._cache(HELD=[5, 6, 7, 8, 9, np.nan, np.nan, np.nan])
        self.assertEqual(checks.ticker_fermi(c, 3, universo={"HELD"}), ["HELD"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
