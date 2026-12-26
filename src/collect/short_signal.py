"""
short_signal.py — Segnale BEARISH da short interest (l'unica faccia negativa dello smart money).

Analisi (2026-09-03, guidata dall'utente): il LIVELLO e la CORRELAZIONE dello short interest
NON predicono i rendimenti S&P500. MA un'ESPLOSIONE dello short da' un PAYOFF ASIMMETRICO
SFAVOREVOLE: rendimento atteso piu' basso e perdite piu' profonde quando va male. Non e' "il
titolo scendera'" (e' ~50/50), ma "il payoff e' contro di te" -> segnale DIFENSIVO: penalizza,
non shorta. L'analisi PRE-POST (ret 3m dopo - 3m prima, isola l'effetto dello spike dal trend)
mostra che l'effetto e' ROBUSTO solo da >=200% (200-300%: -7.9%, 72% negativi); sotto e' rumore.
(Il days-to-cover NON aggiunge potere discriminante su dati robusti -> si usa solo lo spike.)

Legge lo storico short_interest_hist.csv (da src/collect/short_interest.py, FINRA bisettimanale)
ed estrae il segnale ATTIVO: titoli con spike >=SPIKE_MIN nell'ultima rilevazione recente.
"""
import pandas as pd

from src.paths import data

HIST = data("short_interest_hist.csv")
SPIKE_MIN = 200.0     # % aumento short = esplosione (payoff sfavorevole). 200%, non 125%: l'analisi
                      # PRE-POST (ret 3m dopo - prima) mostra che l'effetto e' ROBUSTO solo da 200%
                      # (200-300%: -7.9%, 72% negativi, media~mediana). I bin 125-150% (-3.0% ma
                      # n=23, SE 5.8) e 150-200% (-0.6%, piatto) sono dentro il rumore campionario.
SIGNAL_DAYS = 91      # DURATA del malus: 3 MESI dalla data dello spike. L'event study per finestra
                      # (tutti gli spike >=200%, n=71; EFFECT = alpha post - alpha pre, market-neutral)
                      # mostra l'effetto negativo PERSISTENTE fino a 3 mesi, che crolla solo a 6:
                      # 1m -4.5%, 2m -4.4%, 3m -4.7%, 6m -1.4%. A 3m e' ancora pieno, a 6m sparisce ->
                      # il malus ha base fino a 3 mesi. (Rivisto 2026-10: prima l'EFFECT usava i
                      # rendimenti grezzi, non market-neutral, e dava 3m -5.9%/6m -2.6%; con l'alpha
                      # i valori calano un po' ma la forma e' la stessa.) Prima il segnale durava di
                      # fatto ~2 settimane (moriva alla rilevazione FINRA successiva).
GLITCH_MAX = 2000     # change_pct oltre = glitch spin-off, escluso


def current_signal(asof=None) -> pd.DataFrame:
    """Titoli con SHORT WARNING attivo: spike >=SPIKE_MIN negli ultimi SIGNAL_DAYS giorni (3 mesi).
    Il segnale NON muore alla rilevazione FINRA successiva: dura 3 mesi dallo spike, come
    l'effetto misurato (si approfondisce fino a 3m). -> DataFrame [ticker, date, change_pct,
    days_to_cover, short_qty]
    (una riga per ticker, lo spike piu' recente). Vuoto se storico assente."""
    try:
        si = pd.read_csv(HIST)
    except FileNotFoundError:
        return pd.DataFrame(columns=["ticker", "date", "change_pct", "days_to_cover", "short_qty"])
    si["date"] = pd.to_datetime(si["date"], errors="coerce")
    now = pd.Timestamp(asof).normalize() if asof is not None else pd.Timestamp.today()   # asof: seduta passata
    cut = now - pd.Timedelta(days=SIGNAL_DAYS)
    sp = si[(si["change_pct"] >= SPIKE_MIN) & (si["change_pct"] <= GLITCH_MAX) & (si["date"] >= cut)
            & (si["date"] <= now)]
    return sp.sort_values("date").groupby("ticker").tail(1).copy()   # spike piu' recente per ticker


if __name__ == "__main__":
    sig = current_signal()
    print(f"SHORT WARNING attivi (spike >={SPIKE_MIN}% ultima rilevazione recente): {len(sig)}")
    for _, r in sig.sort_values("change_pct", ascending=False).iterrows():
        print(f"  {r['ticker']:6} short +{r['change_pct']:.0f}%  d-t-c {r['days_to_cover']:.1f}  ({r['date'].date()})")
