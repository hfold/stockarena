"""
test_rebalance_timing.py — I portafogli a RIBILANCIO MENSILE devono eseguire all'APERTURA del
PRIMO giorno di borsa del mese, non del secondo.

Il bug (2026-10): minvar e i due contrarian leggevano il segnale il PRIMO giorno di borsa del
mese ed eseguivano alla seduta DOPO (buy 02/10), mentre core/aggr/smart (rebuild_rebal) leggono
il segnale sulla CHIUSURA dell'ultima seduta del mese PRECEDENTE ed eseguono all'APERTURA del
PRIMO giorno del mese nuovo (ranking 30/09 -> buy 01/10). Operativita' corretta: a fine mese
arrivano i segnali, si opera all'apertura della prima seduta del mese nuovo.

Questo test ancora quel contratto: per OGNI portafoglio a ribilancio, le date d'ingresso di un
ribilancio (escluso il mese d'AVVIO, che parte a open X+1 dal primo ranking) devono cadere sul
PRIMO giorno di borsa del loro mese. Se un nuovo portafoglio reintroduce lo sfasamento (sig+1),
il test diventa rosso.

Non legge la rete: usa lo stato gia' generato + le sedute del price cache.

Uso:  python -m unittest tests.test_rebalance_timing -v
"""
import json
import os
import unittest

import pandas as pd

from src.paths import data
from src.rank import price_cache

# portafogli a ribilancio mensile (banda d'isteresi o holding fisso a inizio mese).
# I per-evento (big movers, smart event) entrano alla seduta dell'evento: non rientrano qui.
REBAL_PIDS = ["core", "aggressive", "smartmoney", "smartdef", "minvar",
              "contrarian", "contrarian_aggr"]


class TestRebalanceTiming(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cache = price_cache.load()
        if not len(cls.cache):
            raise unittest.SkipTest("price cache vuoto")
        # mese d'avvio dei forward test (escluso dal controllo: il primo mese parte a open X+1 dal
        # primo ranking disponibile, non al 1o giorno di borsa). Lo prendo dallo stato di un pid.
        from src.portfolio import minvar_portfolio as mv
        cls.start_month = mv.START[:7]
        # sedute del mese d'avvio in poi -> primo giorno di BORSA di ogni mese
        sed = [d.strftime("%Y-%m-%d") for d in cls.cache.index
               if d.strftime("%Y-%m-%d") >= mv.START]
        cls.first_of_month = {}
        for d in sed:
            cls.first_of_month.setdefault(d[:7], d)

    def test_ingressi_al_primo_giorno_di_borsa_del_mese(self):
        """Per ogni portafoglio a ribilancio, ogni buy_date di un mese successivo all'avvio deve
        essere il PRIMO giorno di borsa di quel mese (non il secondo)."""
        controllati = 0
        for pid in REBAL_PIDS:
            path = data(f"portfolio_state_{pid}.json")
            if not os.path.exists(path):
                continue
            st = json.load(open(path))
            # buy_date di TUTTI i titoli mai entrati (positions + storico holdings)
            buy_dates = {p.get("buy_date") for p in st.get("positions", {}).values()}
            for h in st.get("history", []):
                for d in h.get("holdings", []):
                    if d.get("buy_date"):
                        buy_dates.add(d["buy_date"])
            buy_dates.discard(None)
            for bd in buy_dates:
                mese = bd[:7]
                if mese <= self.start_month:
                    continue                      # mese d'avvio: open X+1, non il 1o
                atteso = self.first_of_month.get(mese)
                self.assertEqual(
                    bd, atteso,
                    f"{pid}: ingresso del {bd} non e' il primo giorno di borsa del mese "
                    f"({atteso}). Ribilancio sfasato: esegui all'open del 1o del mese, non del 2o.")
                controllati += 1
        self.assertGreater(controllati, 0, "nessuna buy_date di ribilancio verificata")


if __name__ == "__main__":
    unittest.main()
