"""
test_portfolio.py — Il gate mensile del ribilancio deve ancorarsi alla SEDUTA valorizzata,
non al giorno del run.

Il bug del 2026-10-01: il cron gira l'1 ottobre di mattina, quando l'ultima chiusura
consolidata e' ancora il 30 settembre (l'1 non e' chiuso). Il gate usava today()[:7] =
"2026-10" -> credeva fosse un nuovo mese e ribilanciava, ma il punto storico veniva datato
30/09 (valuation_date) con le posizioni NUOVE -> il passato riscritto col futuro (look-ahead:
GOOG->GOOGL comparso sulla seduta del 30/09). Ancorando il gate a valuation_date, il ribilancio
scatta quando la SEDUTA entra nel mese nuovo, coerente con la data del punto.

Nessuna rete: cache e ranking iniettati.

Uso:  python -m unittest tests.test_portfolio -v
"""
import json
import os
import tempfile
import unittest
import unittest.mock as mock

import pandas as pd

from src.portfolio import portfolio as pf


def _cache(*giorni, **prezzi):
    """Price cache finto: index = sedute, colonne = ticker (prezzo costante per semplicita')."""
    idx = pd.DatetimeIndex([pd.Timestamp(g) for g in giorni])
    return pd.DataFrame({tk: [v] * len(idx) for tk, v in prezzi.items()}, index=idx)


class TestGateMensile(unittest.TestCase):
    """Il gate deve guardare il mese della valuation_date (ultima chiusura), non del run."""

    def test_gate_usa_la_seduta_non_il_giorno_del_run(self):
        """IL BUG: run dell'1 ottobre, ma cache ferma al 30 settembre. Il gate NON deve
        vedere un nuovo mese (la seduta valorizzata e' ancora settembre) -> niente ribilancio
        sul 30/09."""
        cache = _cache("2026-09-29", "2026-09-30", NVDA=100.0, SPY=500.0)
        # valuation_date = 30/09 (ultima nel cache), anche se today() fosse l'1 ottobre
        self.assertEqual(pf.valuation_date(cache), "2026-09-30")
        # il mese del gate deve essere quello della SEDUTA (09), non del run
        self.assertEqual(pf.valuation_date(cache)[:7], "2026-09")

    def test_gate_scatta_quando_la_seduta_entra_nel_mese_nuovo(self):
        """Quando il cache raggiunge l'1 ottobre (seduta chiusa), ALLORA il gate vede ottobre
        e il ribilancio scatta, datato 01/10 (coerente)."""
        cache = _cache("2026-09-30", "2026-10-01", NVDA=100.0, SPY=500.0)
        self.assertEqual(pf.valuation_date(cache), "2026-10-01")
        self.assertEqual(pf.valuation_date(cache)[:7], "2026-10")


class TestRibilancioNonRiscriveIlPassato(unittest.TestCase):
    """End-to-end: un run che valorizza il 30/09 (cache ferma li') NON deve ribilanciare se
    l'ultimo ribilancio e' gia' di settembre, anche se il processo gira a ottobre."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def _state_file(self, pid, st):
        p = os.path.join(self.tmp, f"portfolio_state_{pid}.json")
        with open(p, "w") as f:
            json.dump(st, f)
        return p

    def test_nessun_ribilancio_se_seduta_ancora_nel_mese_registrato(self):
        cache = _cache("2026-09-29", "2026-09-30", NVDA=100.0, GOOG=340.0, SPY=500.0)
        st = {"capital0": 10000.0, "cash": 0.0, "last_rebalance": "2026-09",
              "positions": {"NVDA": {"shares": 50.0, "buy_price": 100.0, "buy_date": "2026-09-01",
                                     "last_price": 100.0},
                            "GOOG": {"shares": 14.7, "buy_price": 340.0, "buy_date": "2026-09-01",
                                     "last_price": 340.0}},
              "history": [{"date": "2026-09-29", "value": 10000.0, "index": 100.0,
                           "holdings": [{"ticker": "NVDA", "shares": 50.0, "price": 100.0,
                                         "buy_price": 100.0},
                                        {"ticker": "GOOG", "shares": 14.7, "price": 340.0,
                                         "buy_price": 340.0}],
                           "bench": 500.0, "bench_ticker": "SPY"}],
              "index": 100.0, "_last_val": 10000.0}
        statep = self._state_file("core", st)

        ranking = pd.DataFrame({
            "ticker": ["NVDA", "GOOG", "LLY", "IBKR", "CPAY"],
            "score": [90, 80, 70, 60, 50],
            "momentum_p": [90] * 5, "growth_p": [90] * 5, "quality_p": [90] * 5,
            "lowrisk_p": [90] * 5, "upside_p": [90] * 5})

        pfdef = {"id": "core", "benchmark": "SPY",
                 "filters": {"momentum_p": 70, "growth_p": 60, "quality_p": 50,
                             "lowrisk_p": 40, "upside_p": 30}}

        px = {"NVDA": 100.0, "GOOG": 340.0, "SPY": 500.0,
              "LLY": 1000.0, "IBKR": 90.0, "CPAY": 400.0}
        import io, contextlib
        with mock.patch.object(pf, "state_path", return_value=statep), \
             mock.patch.object(pf, "filtered_ranking", return_value=ranking), \
             mock.patch.object(pf, "price", side_effect=lambda tk, c=None: px.get(tk, 50.0)), \
             contextlib.redirect_stdout(io.StringIO()):
            pf.run_portfolio(pfdef, cache, status_only=False)

        with open(statep) as f:
            out = json.load(f)
        # il gate NON ha ribilanciato (seduta ancora a settembre): nessuna data di ribilancio
        self.assertNotIn("2026-09-30", out.get("rebalances", []),
                         "non deve ribilanciare sul 30/09 quando la seduta e' ancora settembre")
        self.assertEqual(out["last_rebalance"], "2026-09",
                         "last_rebalance resta settembre: nessun ribilancio spurio")

    def test_buy_date_e_la_seduta_non_il_giorno_del_run(self):
        """Il ribilancio esegue all'APERTURA del primo giorno del mese nuovo (open X+1): si opera
        con un ordine all'apertura della prima seduta, prezzo operabile e noto quando si opera.
        Quindi buy_price = OPEN del 01/10 (qui mockato a 1050), NON la chiusura."""
        # LLY: chiusura 30/09 = 1000, open 01/10 = 1050, chiusura 01/10 = 1100 -> compra a 1050.
        idx = pd.DatetimeIndex([pd.Timestamp("2026-09-30"), pd.Timestamp("2026-10-01")])
        cache = pd.DataFrame({"NVDA": [100.0, 100.0], "LLY": [1000.0, 1100.0],
                              "SPY": [500.0, 500.0]}, index=idx)
        OPENS = {("LLY", "2026-10-01"): 1050.0, ("NVDA", "2026-10-01"): 100.0}
        st = {"capital0": 10000.0, "cash": 0.0, "last_rebalance": "2026-09",
              "positions": {"NVDA": {"shares": 50.0, "buy_price": 100.0, "buy_date": "2026-09-01",
                                     "last_price": 100.0}},
              "history": [{"date": "2026-09-30", "value": 5000.0, "index": 100.0,
                           "holdings": [{"ticker": "NVDA", "shares": 50.0, "price": 100.0,
                                         "buy_price": 100.0}],
                           "bench": 500.0, "bench_ticker": "SPY"}],
              "index": 100.0, "_last_val": 5000.0}
        statep = self._state_file("core", st)
        ranking = pd.DataFrame({
            "ticker": ["NVDA", "LLY"], "score": [90, 80],
            "momentum_p": [90, 90], "growth_p": [90, 90], "quality_p": [90, 90],
            "lowrisk_p": [90, 90], "upside_p": [90, 90]})
        pfdef = {"id": "core", "benchmark": "SPY",
                 "filters": {"momentum_p": 70, "growth_p": 60, "quality_p": 50,
                             "lowrisk_p": 40, "upside_p": 30}}
        import io, contextlib
        px = {"NVDA": 100.0, "LLY": 1100.0, "SPY": 500.0}   # price() = ultima chiusura (01/10)
        with mock.patch.object(pf, "state_path", return_value=statep), \
             mock.patch.object(pf, "filtered_ranking", return_value=ranking), \
             mock.patch.object(pf, "price", side_effect=lambda tk, c=None: px.get(tk, 50.0)), \
             mock.patch.object(pf, "today", return_value="2026-10-02"), \
             mock.patch.object(pf.price_cache, "ensure_opens", return_value=None), \
             mock.patch.object(pf.price_cache, "open_price",
                               side_effect=lambda o, tk, d: OPENS.get((tk, d))), \
             contextlib.redirect_stdout(io.StringIO()):
            pf.run_portfolio(pfdef, cache, status_only=False)
        with open(statep) as f:
            out = json.load(f)
        self.assertIn("LLY", out["positions"], "LLY entra col ribilancio di ottobre")
        # buy_price = OPEN del 01/10 (1050), eseguito all'apertura del primo giorno del mese
        self.assertEqual(out["positions"]["LLY"]["buy_price"], 1050.0,
                         "buy_price = open 01/10 (1050), non la chiusura (1000 o 1100)")


if __name__ == "__main__":
    unittest.main(verbosity=2)
