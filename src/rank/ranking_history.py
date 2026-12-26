"""
ranking_history.py — Storico giornaliero del ranking (append-only).

Il ranking vive solo nel presente: sp500_factor_ranking.csv viene SOVRASCRITTO a ogni run,
quindi non c'e' modo di sapere se un titolo sta salendo o scendendo, da quanto e' in top-50,
o quando e' uscito dai filtri di un portafoglio. Qui ogni seduta viene APPESA, cosi' quella
storia si accumula da oggi in avanti.

Costo: ~22 KB al giorno (497 titoli x 10 colonne) = ~5 MB l'anno, delta-compressi bene da
git perche' le righe cambiano poco tra un giorno e l'altro.

Chi la usa: per ora nessuno — serve accumulare prima di poter analizzare. E' il motivo per
cui parte SUBITO: ogni giorno non registrato e' perso per sempre, non e' ricostruibile.

ATTENZIONE nell'interpretare i movimenti: il rank cambia anche quando cambia la FORMULA, non
solo quando si muovono i prezzi. Esempio reale, 03->04 settembre: MRNA +139 posizioni, PWR
+123, TKO +112 — non era il mercato, era la rimozione della soglia del 3% sui buyback, che
li ha fatti entrare nel segnale smart money. Prima di leggere un salto come "trend", va
escluso che quel giorno sia cambiato il calcolo.

Uso:  python -m src.rank.ranking_history            # stato dello storico
      python -m src.rank.ranking_history --append   # aggiunge la seduta corrente
"""
import os

import pandas as pd

from src.paths import data

RANKING = data("sp500_factor_ranking.csv")
HISTORY = data("ranking_history.csv")
# SEDUTE SALTATE (24/11/2026): se un giro non va in porto, al giro dopo factor_ranking.rebuild_missing() RIFA'
# il ranking di ogni seduta saltata (data/ranking_rebuilt.csv). Qui finiscono solo quelle che nemmeno il
# recupero ha potuto rifare (registrate da append(), mai a mano: prima la lista era scritta nel test, che
# bloccava TUTTI i giri successivi finche' qualcuno non la aggiornava, 21-24/11).
GAPS = data("ranking_gaps.csv")

# Colonne salvate: identita' + posizione + i fattori che compongono lo score. Non salvo tutto
# il CSV (54 colonne) perche' il resto e' derivabile o ricostruibile dai prezzi; queste sono
# quelle che NON si possono piu' recuperare a posteriori.
COLUMNS = ["date", "ticker", "rank", "score_100",
           "value_p", "quality_p", "momentum_p", "lowrisk_p", "growth_p", "upside_p",
           "smart_bonus"]


def load() -> pd.DataFrame:
    """Storico completo, vuoto se non esiste ancora."""
    if not os.path.exists(HISTORY):
        return pd.DataFrame(columns=COLUMNS)
    d = pd.read_csv(HISTORY)
    d["date"] = pd.to_datetime(d["date"], errors="coerce")
    return d


def snapshot(ranking: pd.DataFrame, day: str) -> pd.DataFrame:
    """Estrae dal ranking le colonne da storicizzare, datandole con `day`."""
    cols = [c for c in COLUMNS if c != "date" and c in ranking.columns]
    out = ranking[cols].copy()
    out.insert(0, "date", day)
    return out


def append(ranking: pd.DataFrame = None, day: str = None, verbose: bool = True) -> int:
    """Aggiunge la seduta `day` allo storico. Ritorna le righe scritte (0 se gia' presente).

    IDEMPOTENTE: una data gia' registrata viene SOSTITUITA, non duplicata. Serve perche' il
    run puo' girare piu' volte nello stesso giorno (cron doppio, rilancio dopo un errore) e
    perche' un ranking rigenerato lo stesso giorno e' piu' aggiornato, non un dato nuovo.
    """
    if ranking is None:
        if not os.path.exists(RANKING):
            if verbose:
                print("  ranking_history: nessun ranking da storicizzare")
            return 0
        ranking = pd.read_csv(RANKING)
    if day is None:
        # la data della SEDUTA valorizzata, non quella del run: se il refresh gira di sabato
        # sui prezzi di venerdi, lo snapshot e' di venerdi. Coerente con il portafoglio.
        from src.rank import price_cache
        c = price_cache.load()
        day = (c.index.max().date().isoformat() if len(c)
               else pd.Timestamp.today().date().isoformat())

    snap = snapshot(ranking, day)
    hist = load()
    if len(hist):
        hist["date"] = hist["date"].dt.strftime("%Y-%m-%d")
        hist = hist[hist["date"] != day]        # sostituisce, non duplica
        _record_gaps(sorted(hist["date"].unique()), day, verbose)
    out = pd.concat([hist, snap], ignore_index=True) if len(hist) else snap
    out = out.sort_values(["date", "rank"]).reset_index(drop=True)
    out.to_csv(HISTORY, index=False)
    if verbose:
        n_giorni = out["date"].nunique()
        print(f"  ranking_history: +{len(snap)} righe per {day} "
              f"({n_giorni} sedute in archivio, {len(out)} righe totali)")
    return len(snap)


def load_gaps() -> set:
    """Sedute di borsa senza ranking, registrate da append() (non ricostruibili)."""
    if not os.path.exists(GAPS):
        return set()
    return set(pd.read_csv(GAPS)["date"].astype(str))


def _record_gaps(dates: list, day: str, verbose: bool = True) -> list:
    """Sedute NYSE tra l'ultimo ranking prima di `day` e `day` che non hanno ranking -> data/ranking_gaps.csv."""
    prima = [d for d in dates if d < day]
    if not prima:
        return []
    from src.rank import nyse_calendar as nc
    have = set(dates)
    miss = [s.strftime("%Y-%m-%d") for s in nc.sessions_between(prima[-1], pd.Timestamp(day) - pd.Timedelta(days=1))]
    miss = [d for d in miss if d not in have and d not in load_gaps()]
    if not miss:
        return []
    old = pd.read_csv(GAPS) if os.path.exists(GAPS) else pd.DataFrame(columns=["date", "found_on", "note"])
    new = pd.DataFrame({"date": miss, "found_on": day,
                        "note": "giro non andato in porto: seduta recuperata nei prezzi, ranking non ricostruibile"})
    pd.concat([old, new], ignore_index=True).sort_values("date").to_csv(GAPS, index=False)
    if verbose:
        print(f"  [WARN] ranking_history: sedute SENZA ranking (giro saltato) registrate in ranking_gaps.csv: {miss}")
    return miss


def _stato():
    h = load()
    if not len(h):
        print("Storico vuoto: nessuna seduta registrata.")
        print(f"Lancia `python -m src.rank.ranking_history --append` o un run completo.")
        return
    g = h.groupby(h["date"].dt.date)
    print(f"ranking_history.csv: {h['date'].nunique()} sedute, {len(h)} righe, "
          f"{os.path.getsize(HISTORY)/1024:.0f} KB")
    print(f"  da {h['date'].min().date()} a {h['date'].max().date()}")
    print(f"  titoli per seduta: {g.size().min()}-{g.size().max()}")

    # se ci sono almeno 2 sedute, mostra chi si e' mosso di piu' (anticipo della vista trending)
    date = sorted(h["date"].unique())
    if len(date) >= 2:
        a = h[h["date"] == date[-2]].set_index("ticker")
        b = h[h["date"] == date[-1]].set_index("ticker")
        com = a.index.intersection(b.index)
        delta = (a.loc[com, "rank"] - b.loc[com, "rank"]).sort_values(ascending=False)
        d0 = pd.Timestamp(date[-2]).date()
        d1 = pd.Timestamp(date[-1]).date()
        print(f"\n  movimenti {d0} -> {d1} (posizioni guadagnate):")
        for tk in list(delta.index[:5]):
            print(f"    +{delta[tk]:>3.0f}  {tk:6} #{a.at[tk,'rank']:.0f} -> #{b.at[tk,'rank']:.0f}")
        print("  ...e perse:")
        for tk in list(delta.index[-5:]):
            print(f"    {delta[tk]:>4.0f}  {tk:6} #{a.at[tk,'rank']:.0f} -> #{b.at[tk,'rank']:.0f}")


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--append", action="store_true", help="storicizza la seduta corrente")
    ap.add_argument("--date", help="forza la data dello snapshot (YYYY-MM-DD)")
    a = ap.parse_args()
    if a.append:
        append(day=a.date)
    else:
        _stato()
