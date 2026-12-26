"""
test_earnings.py — Riclassificazione delle date trimestrali gia' uscite.

Il bug di CASY (trimestrale 2026-09-08): il cache earnings si rinfrescava di rado, quindi una
data annunciata come 'next' restava 'next' anche DOPO che la trimestrale era uscita, e il
marker non compariva sul grafico. _classify() la sposta a 'past' IN MEMORIA quando la data e'
passata, senza aspettare il refresh (e senza toccare il file su disco).

Nessuna rete, nessun file: il DataFrame e' costruito a mano.

Uso:  python -m unittest tests.test_earnings -v
"""
import unittest

import pandas as pd

from src.collect import earnings

D = pd.Timestamp
OGGI = D.today().normalize()


def df(*righe):
    """righe = (ticker, date, kind)."""
    return pd.DataFrame(righe, columns=["ticker", "date", "kind"]).assign(
        date=lambda d: pd.to_datetime(d["date"]))


class TestClassify(unittest.TestCase):

    def test_next_passata_diventa_past(self):
        """IL BUG CASY: 'next' con data <= oggi va riclassificata a 'past'."""
        ieri = (OGGI - pd.Timedelta(days=1)).strftime("%Y-%m-%d")
        out = earnings._classify(df(("CASY", ieri, "next")))
        self.assertEqual(out.iloc[0]["kind"], "past", "una next gia' uscita e' una past")

    def test_next_futura_resta_next(self):
        domani = (OGGI + pd.Timedelta(days=1)).strftime("%Y-%m-%d")
        out = earnings._classify(df(("CASY", domani, "next")))
        self.assertEqual(out.iloc[0]["kind"], "next", "una trimestrale futura resta next")

    def test_past_resta_past(self):
        out = earnings._classify(df(("CASY", "2025-01-01", "past")))
        self.assertEqual(out.iloc[0]["kind"], "past")

    def test_non_muta_l_input(self):
        """_classify lavora su una COPIA: il DataFrame passato (e quindi il file su disco a
        monte) non deve essere modificato."""
        ieri = (OGGI - pd.Timedelta(days=1)).strftime("%Y-%m-%d")
        orig = df(("CASY", ieri, "next"))
        earnings._classify(orig)
        self.assertEqual(orig.iloc[0]["kind"], "next", "l'input originale non va toccato")

    def test_next_di_oggi_e_past(self):
        """Trimestrale annunciata per OGGI: e' gia' uscita (il prezzo si e' mosso), quindi past."""
        oggi = OGGI.strftime("%Y-%m-%d")
        out = earnings._classify(df(("CASY", oggi, "next")))
        self.assertEqual(out.iloc[0]["kind"], "past")


if __name__ == "__main__":
    unittest.main(verbosity=2)
