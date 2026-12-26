"""
big_movers.py — Titoli che si sono mossi molto nel ranking, giorno per giorno.

Un "big mover" e' un EVENTO DATATO, non solo una vista: come insider, buyback e short spike,
si puo' misurarne l'effetto dopo (chi salta molto continua a salire o fa reversal?). Per
questo viene storicizzato, non ricalcolato ogni volta.

Le finestre sono in SEDUTE, non giorni di calendario: ranking_history contiene solo giorni
di borsa, quindi "5 giorni" sono le 5 rilevazioni precedenti e un weekend non conta.

SOGLIE, calibrate sui dati reali (2026-09): a 1 giorno il 37-50% dei titoli si muove di
almeno 1 punto e il 4-12% di almeno 2 — quello e' rumore di arrotondamento. A 5 punti restano
3-11 titoli al giorno, che e' una lista di "notevoli" leggibile.
A 5 sedute la soglia e' 7: il movimento si accumula, quindi alzarla evita di ripescare gli
stessi titoli del giorno singolo.

Ogni evento registra QUALE PROFILO ha guidato il salto: senza, un salto e' un numero senza
spiegazione.

EXCLUDED tiene fuori i salti causati da una modifica al SISTEMA (una soglia cambiata, una
correzione dei prezzi) invece che dal mercato. Dai dati sono indistinguibili da un movimento
vero, quindi vanno indicati a mano — e devono stare qui, non essere cancellati dal CSV, o il
ricalcolo li rimetterebbe dentro al primo run.

Uso:  python -m src.rank.big_movers            # movimenti dell'ultima seduta
      python -m src.rank.big_movers --append   # calcola e storicizza
"""
import os

import pandas as pd

from src.paths import data
from src.rank import ranking_history

HISTORY = data("big_movers.csv")

MIN_1D = 5      # punti di score in UNA seduta
MIN_5D = 7      # punti di score in CINQUE sedute
WINDOW = 5

PROFILES = {"value_p": "value", "quality_p": "quality", "momentum_p": "momentum",
            "lowrisk_p": "lowrisk", "growth_p": "growth", "upside_p": "upside",
            "smart_bonus": "smart money"}

# ESCLUSIONI: eventi che NON sono movimenti di mercato ma effetti di una modifica al sistema.
# Vanno tolti a mano perche' non c'e' modo di riconoscerli dai soli dati — il ranking li vede
# uguali a un salto vero. Senza questa lista tornerebbero a ogni ricalcolo, e falserebbero
# l'event study (misurare cosa succede dopo un salto che non c'e' mai stato).
# Formato: (data, ticker) — oppure (data, None) per scartare l'intera seduta.
EXCLUDED = {
    # 2026-09-04: rimozione della soglia 3% sui buyback -> +6 di smart_bonus in blocco
    ("2026-09-04", "MPWR"), ("2026-09-04", "INVH"), ("2026-09-04", "TKO"),
    ("2026-09-04", "PWR"), ("2026-09-04", "MRNA"),
    # 2026-09-04: correzione dello split 2:1, che aveva schiacciato il momentum a 2
    ("2026-09-04", "APH"),
}



def _driver(prev: pd.Series, cur: pd.Series) -> str:
    """Il profilo che e' cambiato di piu': dice PERCHE' il titolo si e' mosso."""
    best, best_d = None, 0
    for col, lbl in PROFILES.items():
        if col not in prev or col not in cur:
            continue
        a, b = cur[col], prev[col]
        if col == "smart_bonus":           # bonus vuoto = nessun segnale (come nel balzo pulito)
            a = 0.0 if pd.isna(a) else a
            b = 0.0 if pd.isna(b) else b
        d = abs(a - b)
        # smart_bonus e' su scala -5..+10, i profili su 0..100: riscalo per confrontarli
        if col == "smart_bonus":
            d *= 6
        if d > best_d:
            best, best_d = lbl, d
    return best or "-"


def compute(hist: pd.DataFrame = None) -> pd.DataFrame:
    """Big movers dell'ULTIMA seduta disponibile, su finestra 1 e 5 sedute."""
    if hist is None:
        hist = ranking_history.load()
    if not len(hist):
        return pd.DataFrame()
    hist = hist.copy()
    hist["date"] = pd.to_datetime(hist["date"]).dt.strftime("%Y-%m-%d")
    date = sorted(hist["date"].unique())
    if len(date) < 2:
        return pd.DataFrame()

    oggi = date[-1]
    cur = hist[hist["date"] == oggi].set_index("ticker")
    out = []

    for win, soglia, lbl in [(1, MIN_1D, "1d"), (WINDOW, MIN_5D, f"{WINDOW}d")]:
        if len(date) <= win:
            continue                       # finestra non ancora coperta dallo storico
        prima = date[-1 - win]
        old = hist[hist["date"] == prima].set_index("ticker")
        com = cur.index.intersection(old.index)
        delta = cur.loc[com, "score_100"] - old.loc[com, "score_100"]
        for tk in com:
            if (oggi, tk) in EXCLUDED or (oggi, None) in EXCLUDED:
                continue                       # artefatto di una modifica al sistema
            # SMART MONEY BULLISH CHE SCADE: un bonus POSITIVO che scende (buyback/insider/
            # politico uscito dalla finestra 3 mesi -> es. 7->0) e' decadimento MECCANICO del
            # segnale, non un movimento di mercato. Lo TOLGO dalla variazione di score: il balzo
            # "pulito" misura solo profili+prezzo. Un bonus che SALE e' un segnale reale (lo
            # lascio); uno SHORT SPIKE (bonus che va NEGATIVO) e' un segnale bearish NUOVO,
            # anch'esso reale (lo lascio). Quindi tolgo SOLO la variazione nella zona positiva:
            #   componente_scaduta = max(bt,0) - max(bf,0)   (negativa se un bonus+ si e' eroso)
            # 7->0 -> -7 (tolto); 0->-5 short -> 0 (lasciato); 7->-5 -> -7 (solo la parte 7->0).
            d = delta[tk]
            if "smart_bonus" in old.columns:
                bf = old.at[tk, "smart_bonus"]; bt = cur.at[tk, "smart_bonus"]
                bf = 0.0 if pd.isna(bf) else bf
                bt = 0.0 if pd.isna(bt) else bt
                scaduto = max(bt, 0.0) - max(bf, 0.0)
                if scaduto < 0:                # un bonus positivo si e' eroso: ne tolgo l'effetto
                    d = d - scaduto            # d - (negativo) = d risale verso lo 0
            if abs(d) < soglia:
                continue                       # sotto soglia DOPO la pulizia: non e' un mover
            out.append({
                "date": oggi, "window": lbl, "from_date": prima, "ticker": tk,
                "score_from": int(old.at[tk, "score_100"]),
                "score_to": int(cur.at[tk, "score_100"]),
                "delta": int(round(d)),        # balzo PULITO (al netto del bonus scaduto)
                "rank_from": int(old.at[tk, "rank"]),
                "rank_to": int(cur.at[tk, "rank"]),
                "driver": _driver(old.loc[tk], cur.loc[tk]),
            })
    if not out:
        return pd.DataFrame()
    return pd.DataFrame(out).sort_values(["window", "delta"], ascending=[True, False])


def load() -> pd.DataFrame:
    if not os.path.exists(HISTORY):
        return pd.DataFrame()
    return pd.read_csv(HISTORY)


def append(hist: pd.DataFrame = None, verbose: bool = True) -> int:
    """Storicizza i big movers dell'ultima seduta. Idempotente sulla coppia (date, window)."""
    mv = compute(hist)
    old = load()
    # sostituisco TUTTA la seduta invece di duplicarla (rerun dello stesso giorno, ricalcolo dopo una
    # correzione dei prezzi). Per seduta, non per (seduta, finestra): 24/11, un ricalcolo senza movimenti
    # su una finestra lasciava le righe vecchie (SNDK del 19/11 col prezzo sbagliato)
    h = ranking_history.load() if hist is None else hist
    oggi = pd.to_datetime(h["date"]).max().strftime("%Y-%m-%d") if len(h) else None
    if len(old) and oggi:
        old = old[old["date"] != oggi]
    if not len(mv):
        if oggi and len(old) < len(load()):
            old.to_csv(HISTORY, index=False)
        if verbose:
            print("  big_movers: nessun movimento sopra soglia")
        return 0
    if len(old):
        mv = pd.concat([old, mv], ignore_index=True)
    mv = mv.sort_values(["date", "window", "delta"], ascending=[True, True, False])
    mv.to_csv(HISTORY, index=False)
    if verbose:
        n = len(compute(hist))
        print(f"  big_movers: {n} movimenti sopra soglia ({len(mv)} eventi in archivio)")
    return len(mv)


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--append", action="store_true", help="storicizza i movimenti")
    a = ap.parse_args()
    if a.append:
        append()
    else:
        mv = compute()
        if not len(mv):
            print("Nessun big mover (servono almeno 2 sedute nello storico).")
        else:
            for w in mv["window"].unique():
                sub = mv[mv["window"] == w]
                print(f"\n=== finestra {w} ({sub['from_date'].iloc[0]} -> {sub['date'].iloc[0]}) ===")
                print(f"  {'ticker':8}{'score':>12}{'delta':>7}{'rank':>14}   driver")
                for _, r in sub.iterrows():
                    print(f"  {r.ticker:8}{r.score_from:>5} -> {r.score_to:<4}{r.delta:>+6}"
                          f"{r.rank_from:>7} -> #{r.rank_to:<4}   {r.driver}")
