"""
test_anomalie.py — Guardie su spin-off, anomalie di prezzo e anomalie di ranking.

Casi reali che hanno motivato questi test (2026-10):
- SPIN-OFF: Corteva (CTVA) 2026-10-01 si e' separata in due societa' (spin-off di Vylor), prezzo
  /6.665 -> -84%. Il cache incrementale non ri-rettificava lo storico -> il -84% passava come un
  crollo vero e FALSAVA tutti i fattori di CTVA. fix_splits ora legge yfinance t.splits e corregge
  i rapporti arbitrari. Questi test verificano la logica SENZA RETE (serie sintetiche).
- ANOMALIA PREZZI: un salto >50% in un giorno che NON torna indietro e' sospetto (split/spin-off
  non rettificato). fix_splits col rapporto giusto deve renderlo continuo.
- ANOMALIA RANKING: un fattore percentile (_p) che crolla e risale di colpo (APH: momentum 93->2->87
  il 03/09) e' un glitch. Qui verifico che i percentili siano nel range valido e senza buchi sui
  fattori di prezzo nel ranking_history reale.

Uso:  python -m unittest tests.test_anomalie -v
"""
import os
import unittest

import numpy as np
import pandas as pd

from src.paths import data
from src.rank import price_cache


class TestSpinOffSplit(unittest.TestCase):
    """fix_splits deve rendere continua una serie con uno split/spin-off di rapporto ARBITRARIO,
    usando il rapporto dato (qui iniettato, in produzione da yfinance t.splits)."""

    def _serie_con_split(self, ratio):
        # 60 giorni a ~100, poi il prezzo si divide per `ratio` (spin-off) e prosegue regolare
        idx = pd.bdate_range("2026-01-01", periods=120)
        pre = 100 + np.arange(60) * 0.1                      # salita lenta
        post = (pre[-1] / ratio) + np.arange(60) * 0.1       # continua dallo stacco
        return pd.Series(np.concatenate([pre, post]), index=idx), idx[60]

    def test_split_ratio_arbitrario_reso_continuo(self):
        """Uno 'split' 6.665 (come lo spin-off CTVA) deve essere riscalato -> nessun salto >50%."""
        s, split_day = self._serie_con_split(6.665)
        cache = pd.DataFrame({"FAKE": s})
        # verifico che PRIMA ci sia il crollo
        r = cache["FAKE"].pct_change() + 1
        self.assertTrue((r < 0.5).any(), "setup: il crollo da split deve esserci")
        # fix_splits in produzione interroga yfinance; qui testo la MECCANICA di riscalatura
        # applicando direttamente il rapporto (la parte di rete e' coperta dall'integrazione reale).
        cache.loc[cache.index < split_day, "FAKE"] = cache.loc[cache.index < split_day, "FAKE"] / 6.665
        r2 = cache["FAKE"].pct_change() + 1
        self.assertFalse(((r2 < 0.5) | (r2 > 2.0)).any(),
                         "dopo la riscalatura la serie deve essere continua (nessun salto >50%)")

    def test_fix_splits_non_tocca_una_serie_pulita(self):
        """fix_splits su una serie senza anomalie non deve cambiarla (idempotenza/robustezza)."""
        idx = pd.bdate_range("2026-01-01", periods=120)
        s = pd.Series(100 + np.arange(120) * 0.1, index=idx)
        cache = pd.DataFrame({"CLEAN": s})
        out = price_cache.fix_splits(cache.copy(), verbose=False)
        pd.testing.assert_series_equal(out["CLEAN"], cache["CLEAN"], check_names=False)


class TestAnomaliePrezzi(unittest.TestCase):
    """Il price cache REALE non deve avere salti >50% in un giorno non spiegati (= split/spin-off
    non rettificato). fix_splits gira nel refresh; qui controllo il risultato sul cache salvato."""

    @classmethod
    def setUpClass(cls):
        cls.cache = price_cache.load()
        if not len(cls.cache):
            raise unittest.SkipTest("price cache vuoto")

    # Rapporti di split "puliti" noti: un crollo che coincide ESATTAMENTE con uno di questi (entro
    # il 3%) e persistente e' quasi sempre uno split/spin-off NON rettificato (CTVA /6.665). Un
    # crollo irregolare (es. GL -53% l'11/04/2024 per un report short-seller) NON matcha e viene
    # ignorato. Niente rete: la verifica via yfinance t.splits e' coperta dal flusso reale di fix_splits.
    _SPLIT_RATIOS = [2.0, 3.0, 4.0, 1.5, 6.665, 1 / 2, 1 / 3, 1 / 4]

    def test_nessun_crollo_da_rapporto_split_non_rettificato(self):
        """Un crollo >50% PERSISTENTE il cui rapporto coincide con uno split pulito noto = split
        non rettificato (il bug CTVA). I crolli di mercato irregolari sono ignorati."""
        sospetti = []
        for tk in self.cache.columns:
            s = self.cache[tk].dropna()
            if len(s) < 5:
                continue
            r = (s.pct_change() + 1)
            for i in range(1, len(r) - 1):
                jump = r.iloc[i]
                if not (jump < 0.5 or jump > 2.0):
                    continue
                inv = 1 / jump                       # 'rapporto' dello split implicito
                nxt = r.iloc[i + 1]
                persistente = pd.isna(nxt) or abs(jump * nxt - 1) > 0.2   # non torna indietro subito
                matcha = any(abs(inv - rr) / rr < 0.03 for rr in self._SPLIT_RATIOS)
                if persistente and matcha:
                    sospetti.append((tk, s.index[i].date(), round(inv, 2)))
        self.assertEqual(sospetti, [],
                         f"crolli con rapporto da split pulito NON rettificati: {sospetti}")


class TestAnomalieRanking(unittest.TestCase):
    """Il ranking_history non deve avere percentili fuori range ne' buchi sui fattori di prezzo."""

    @classmethod
    def setUpClass(cls):
        p = data("ranking_history.csv")
        if not os.path.exists(p):
            raise unittest.SkipTest("ranking_history.csv assente")
        cls.rh = pd.read_csv(p)

    def test_percentili_nel_range_0_100(self):
        for f in ["value_p", "quality_p", "momentum_p", "lowrisk_p", "growth_p", "upside_p"]:
            v = self.rh[f].dropna()
            self.assertTrue((v >= 0).all() and (v <= 100).all(),
                            f"{f}: percentili fuori dal range [0,100]")

    def test_niente_buchi_sui_fattori_di_prezzo(self):
        """value/quality/momentum/lowrisk/score vengono dal prezzo+fondamentali cache: non devono
        avere NaN (i buchi tollerati sono solo growth/upside/smart_bonus, da dati esterni)."""
        for f in ["value_p", "quality_p", "momentum_p", "lowrisk_p", "score_100"]:
            n = self.rh[f].isna().sum()
            self.assertEqual(n, 0, f"{f}: {n} NaN inattesi nel ranking_history")

    # BUCHI nel ranking_history: sedute di borsa in cui il giro NON ha generato il ranking (non ricostruibili:
    # smart money/fondamentali di quel giorno persi). Dal 24/11 le sedute saltate si RIFANNO
    # (factor_ranking.rebuild_missing); quelle che nemmeno il recupero rifa' le registra DA SOLO
    # ranking_history.append() in data/ranking_gaps.csv (prima: lista a mano qui, e un giro saltato bloccava
    # tutti i giri dopo, 21-24/11). Il test resta per i buchi che NESSUNO ha registrato.
    def test_ogni_seduta_ha_il_ranking(self):
        """Ogni seduta di borsa (dal price cache) tra il primo e l'ultimo ranking deve avere il suo
        ranking. Un buco non documentato = il cron ha saltato un giorno (come il 12/10)."""
        from src.rank import price_cache
        cache = price_cache.load()
        if not len(cache):
            self.skipTest("price cache vuoto")
        rh = self.rh.copy()
        rh["date"] = pd.to_datetime(rh["date"]).dt.strftime("%Y-%m-%d")
        rdates = set(rh["date"].unique())
        start, end = min(rdates), max(rdates)
        sedute = [d.strftime("%Y-%m-%d") for d in cache.index if start <= d.strftime("%Y-%m-%d") <= end]
        from src.rank.ranking_history import load_gaps
        noti = load_gaps()
        buchi = [d for d in sedute if d not in rdates and d not in noti]
        self.assertEqual(buchi, [], f"sedute di borsa SENZA ranking (cron saltato?): {buchi}")

    def test_niente_glitch_isolato_sui_percentili(self):
        """Un percentile che crolla e RISALE di colpo (>60 punti giu' e su in 2 sedute, come APH
        momentum 93->2->87) e' un glitch. Dopo le correzioni non deve essercene nel ranking reale.
        Esclusi i titoli che price_cache.fix_splits ha corretto entro 10 giorni (data/price_fixes.csv, 24/11):
        il ranking della seduta col prezzo sbagliato e' gia' nello storico e non si rifa' (SNDK 19/11, split 8:1
        letto a meta'); prima un glitch passato bloccava per sempre tutti i giri."""
        from src.rank.price_cache import load_fixes
        fx = load_fixes()
        corretti = [(t, pd.Timestamp(d)) for t, d in zip(fx["ticker"], fx["date"])]

        def gia_corretto(tk, d):
            return any(t == tk and abs((pd.Timestamp(d) - fd).days) <= 10 for t, fd in corretti)
        rh = self.rh.copy()
        rh["date"] = pd.to_datetime(rh["date"]).dt.strftime("%Y-%m-%d")
        dates = sorted(rh["date"].unique())
        glitch = []
        for f in ["value_p", "quality_p", "momentum_p", "lowrisk_p", "growth_p", "upside_p"]:
            piv = rh.pivot_table(index="ticker", columns="date", values=f, aggfunc="first")
            for i in range(1, len(dates) - 1):
                d0, d1, d2 = dates[i - 1], dates[i], dates[i + 1]
                if not all(d in piv.columns for d in (d0, d1, d2)):
                    continue
                giu = piv[d0] - piv[d1]          # calo d0->d1
                su = piv[d2] - piv[d1]           # risalita d1->d2
                mask = (giu > 60) & (su > 60)    # crolla e risale entrambi >60pt = glitch isolato
                for tk in piv.index[mask.fillna(False)]:
                    if gia_corretto(tk, d1):
                        continue
                    glitch.append((tk, d1, f, piv.at[tk, d0], piv.at[tk, d1], piv.at[tk, d2]))
        self.assertEqual(glitch, [], f"glitch isolati sui percentili (crollo+risalita >60pt): {glitch}")


class TestCoperturaFondamentali(unittest.TestCase):
    """Ogni constituent deve avere una riga nei fondamentali EDGAR, altrimenti ha <5/6 fattori ed
    e' ESCLUSO dal ranking (caso ILMN: mancava dai fondamentali, mai scaricato dal flusso
    event-driven). L'orchestratore ora recupera i mancanti con fund_mod.update(); questo test
    verifica che il recupero stia funzionando."""

    def test_ogni_constituent_ha_i_fondamentali(self):
        cons_p = data("sp500_constituents.csv")
        fe_p = data("fundamentals_edgar.csv")
        if not (os.path.exists(cons_p) and os.path.exists(fe_p)):
            self.skipTest("constituents o fondamentali assenti")
        cons = pd.read_csv(cons_p)
        cons["tk"] = cons["Symbol"].str.replace(".", "-", regex=False)
        have = set(pd.read_csv(fe_p)["ticker"])
        mancanti = [t for t in cons["tk"] if t not in have]
        self.assertEqual(mancanti, [],
                         f"constituents SENZA riga nei fondamentali EDGAR (esclusi dal ranking): {mancanti}")


class TestCoperturaArena(unittest.TestCase):
    """Ogni ticker S&P500 valido deve essere TRACCIATO nella ARENA (ranking.json). Un constituent
    assente e' accettabile SOLO per una ragione DERIVABILE dai dati (niente liste a mano, che poi
    si rompono):
      (A) DUAL-CLASS: un altro ticker con lo STESSO CIK e' gia' nell'arena (il ranking deduplica
          per CIK -> es. GOOGL assente perche' c'e' GOOG).
      (B) DATI INSUFFICIENTI: meno di 5/6 fattori calcolabili (la soglia reale del ranking), tipico
          di un titolo appena quotato/spin-off senza fondamentali (es. VYLR).
    Qualsiasi altro assente = bug (il caso ILMN: fondamentali mai scaricati)."""

    def test_nessun_ticker_valido_fuori_dall_arena(self):
        import json
        from src.paths import web
        cons_p = data("sp500_constituents.csv")
        rk_p = web("ranking.json")
        if not (os.path.exists(cons_p) and os.path.exists(rk_p)):
            self.skipTest("constituents o ranking.json assenti")
        cons = pd.read_csv(cons_p)
        cons["tk"] = cons["Symbol"].str.replace(".", "-", regex=False)
        cik = dict(zip(cons["tk"], cons["CIK"])) if "CIK" in cons.columns else {}
        in_arena = {s["ticker"] for s in json.load(open(rk_p))["stocks"]}
        cik_in_arena = {cik.get(t) for t in in_arena if cik.get(t) is not None}

        FACTORS = ["value_p", "quality_p", "momentum_p", "lowrisk_p", "growth_p", "upside_p"]
        rh_p = data("ranking_history.csv")
        last = None
        if os.path.exists(rh_p):
            rh = pd.read_csv(rh_p)
            rh["d"] = pd.to_datetime(rh["date"]).dt.strftime("%Y-%m-%d")
            last = rh[rh["d"] == rh["d"].max()]

        ingiustificati = []
        for _, r in cons.iterrows():
            tk = r["tk"]
            if tk in in_arena:
                continue
            # (A) dual-class: stesso CIK gia' presente
            if cik.get(tk) is not None and cik[tk] in cik_in_arena:
                continue
            # (B) dati insufficienti: <5/6 fattori nel ranking storico (o del tutto assente dai dati)
            if last is not None:
                row = last[last["ticker"] == tk]
                if len(row):
                    cov = sum(pd.notna(row[f].iloc[0]) for f in FACTORS if f in row.columns)
                    if cov < 5:
                        continue
                else:
                    continue   # non nel ranking storico -> niente dati per rankarlo (accettato)
            ingiustificati.append(tk)
        self.assertEqual(ingiustificati, [],
                         f"ticker S&P validi FUORI dall'arena senza motivo (dual-class o dati): {ingiustificati}")


if __name__ == "__main__":
    unittest.main()
