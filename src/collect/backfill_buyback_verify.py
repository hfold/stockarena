"""
backfill_buyback_verify.py — Verifica LLM dei candidati buyback storici.

Legge buyback_candidates.csv (ticker, filed_date, snippet — dal backfill 8-K), li fa giudicare
all'LLM (stesso giudice e stesso prompt di verify_buyback_llm, a gruppi) e salva gli annunci
CONFERMATI in buyback_history.csv (ticker, filed_date, amount_musd). Quello storico alimenta le
statistiche di rendimento buyback (buyback_stats), come insider/politici.

ATTENZIONE: RISCRIVE buyback_history.csv da zero con i soli candidati del backfill.
"""
import pandas as pd

from src.paths import data
from src.collect import verify_buyback_llm as vb

CANDIDATES = data("buyback_candidates.csv")
HISTORY = data("buyback_history.csv")


def main():
    try:
        cands = pd.read_csv(CANDIDATES)
    except FileNotFoundError:
        print(f"{CANDIDATES} mancante: lancia prima il backfill --buyback.")
        return
    if not len(cands):
        print("Nessun candidato.")
        return
    cand = cands.rename(columns={"filed_date": "filed"}).reset_index(drop=True)
    if "buyback_announce_musd" not in cand:
        cand["buyback_announce_musd"] = float("nan")
    print(f"Verifica LLM di {len(cand)} candidati buyback...")
    verdicts = vb.verify(cand)
    if verdicts is None:
        print("Verifica FALLITA: storico NON modificato.")
        return
    confirmed = [{"ticker": r["ticker"], "filed_date": r["filed"], "amount_musd": verdicts[i].get("amount_musd", 0)}
                 for i, r in cand.iterrows() if verdicts[i].get("is_new_announcement")]
    df = pd.DataFrame(confirmed, columns=["ticker", "filed_date", "amount_musd"]).drop_duplicates(subset=["ticker", "filed_date"])
    df.to_csv(HISTORY, index=False)
    print(f"\nStorico buyback: {len(df)} annunci confermati in {HISTORY}")


if __name__ == "__main__":
    main()
