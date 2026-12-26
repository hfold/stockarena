"""
verify_buyback_llm.py — Verifica degli annunci buyback candidati con un LLM (modulo src.llm, Groq).

La regex in refresh_buyback.py trova i candidati negli 8-K, ma sui casi limite sbaglia: importi
cumulati, consuntivi di riacquisti gia' eseguiti, numeri che sono ricavi o boilerplate, resoconti
GIORNALIERI di riacquisto (es. News Corp, quotata anche in Australia, deposita ogni giorno un 8-K col
"daily share buy-back notice": e' l'esecuzione di un programma esistente, non un annuncio nuovo).
L'LLM fa da GIUDICE sul testo: quali candidati sono VERI nuovi programmi, e con quale importo.

Sostituisce verify_buyback_gemini (credito Gemini esaurito): stesso compito, fornitore gratuito.
Differenze:
  - verifica TUTTI i candidati (prima solo quelli >= 3% della market cap: gli altri entravano nello
    storico senza controllo, ma dal momento che la soglia non conta piu' per il segnale ogni annuncio
    vale +1 smart money);
  - gruppi da BATCH candidati per chiamata (limite Groq di 8.000 token/minuto);
  - main() ritorna True/False: se la verifica FALLISCE il chiamante NON deve salvare i candidati
    nello storico (prima entravano non verificati, in silenzio).

Uso:  python -m src.collect.verify_buyback_llm        # verifica buyback_edgar.csv sul posto
"""
import pandas as pd

from src.llm import available, chat_json
from src.paths import data

CACHE = data("buyback_edgar.csv")
BATCH = 10

PROMPT = """You are a rigorous financial analyst. Below are CANDIDATES from SEC 8-K filings, each with an id,
ticker, the amount found by a regex ($ millions), the filing date and a text excerpt.

The PERIOD UNDER REVIEW is: {period}. For EACH candidate answer two questions:
  (1) Does the excerpt announce a NEW share repurchase (buyback) program, i.e. the board has just
      AUTHORIZED / APPROVED / INCREASED a program (not a pre-existing one)?
  (2) Does this new announcement fall within the period under review?
Only if BOTH are true -> is_new_announcement = true.

Set is_new_announcement = false (and amount_musd = 0) in ALL these cases:
- It is the cumulative total already authorized ("previously authorized... $X", "existing $X program",
  "under a $X authorization").
- It reports repurchases ALREADY EXECUTED or a retrospective summary ("repurchased $X", "returned $X
  to shareholders", "reduced shares by X%", "during the nine months ... completed its prior program and
  commenced its new $X program"): describing a program as completed, commenced or in progress means it
  was announced EARLIER.
- The program is described as effective from, or authorized on, a date BEFORE the period under review
  ("authorized a new program of up to $X, effective July 1" in an October filing): it is context.
- It is a DAILY or PERIODIC buy-back notice / execution report under an existing program (e.g. "daily
  share buy-back notice", "Appendix 3E", "Appendix 3F").
- The number is revenue, sales, earnings, assets under management, cash, or boilerplate.
- The new program was announced OUTSIDE the period under review and the filing only mentions it as context.

is_new_announcement = true ONLY if the board authorizes NOW a new program (e.g. "the board authorized a new
$X repurchase program", "increased the authorization by $X", "approved an additional $X") AND it is within
the period. amount_musd = amount of the NEW program or of the increase, in $ millions.

When in doubt, be CONSERVATIVE: false.

Reply ONLY with JSON: {{"results": [{{"id": 0, "ticker": "XXX", "is_new_announcement": true, "amount_musd": 0,
"reason": "very short reason"}}]}} with one entry per candidate.

CANDIDATES:
{items}
"""


def verify(cand: pd.DataFrame) -> dict | None:
    """{indice di riga: verdetto} per ogni candidato, o None se la verifica fallisce (anche parziale:
    un gruppo senza risposta rende inaffidabile tutto il run)."""
    if not available():
        print("ERRORE: nessuna chiave LLM configurata (GROQ_API_KEY o OPENROUTER_API_KEY).")
        return None
    dates = pd.to_datetime(cand["filed"], errors="coerce").dropna()
    period = (f"from {dates.min():%d %b %Y} to {dates.max():%d %b %Y}" if len(dates) else "the last month")
    out = {}
    idx = list(cand.index)
    for s in range(0, len(idx), BATCH):
        part = cand.loc[idx[s:s + BATCH]]
        lines = []
        for i, r in part.iterrows():
            snip = str(r.get("snippet", ""))[:450].replace("\n", " ")
            amt = r.get("buyback_announce_musd")
            amt = f"${amt:.0f}M" if pd.notna(amt) else "n/a"              # il backfill non ha l'importo regex
            lines.append(f'- id={i} | {r["ticker"]} | regex_amount={amt} | '
                         f'filing_date={r.get("filed")} | text: "{snip}"')
        res = chat_json([{"role": "user", "content": PROMPT.format(period=period, items="\n".join(lines))}],
                        tier="small", max_tokens=3000)
        if not res or "results" not in res:
            print("  LLM: nessuna risposta valida per un gruppo di candidati.")
            return None
        got = {int(x["id"]): x for x in res["results"] if str(x.get("id", "")).lstrip("-").isdigit()}
        if set(part.index) - set(got):
            print(f"  LLM: risposta incompleta (mancano {sorted(set(part.index) - set(got))}).")
            return None
        out.update({i: got[i] for i in part.index})
    return out


def main() -> bool:
    """Verifica i candidati in buyback_edgar.csv: azzera i falsi positivi, corregge gli importi.
    True se la verifica e' andata a buon fine (anche con zero candidati), False se e' FALLITA."""
    df = pd.read_csv(CACHE)
    cand = df[df["buyback_announce_musd"].notna()].copy()
    if not len(cand):
        print("Nessun candidato buyback da verificare.")
        return True
    print(f"Candidati da verificare con l'LLM: {len(cand)}")
    verdicts = verify(cand)
    if verdicts is None:
        print("Verifica FALLITA: cache invariata (i candidati non vanno nello storico).")
        return False
    kept, dropped, corrected = [], [], []
    for i, r in cand.iterrows():
        v = verdicts[i]
        if not v.get("is_new_announcement"):
            df.loc[i, ["buyback_announce_musd", "pct_mktcap", "filed"]] = None
            dropped.append((r["ticker"], v.get("reason", "")))
            continue
        new_amt = v.get("amount_musd")
        if new_amt and abs(new_amt - r["buyback_announce_musd"]) / r["buyback_announce_musd"] > 0.1:
            mc = r["buyback_announce_musd"] * 1e6 / r["pct_mktcap"] if pd.notna(r.get("pct_mktcap")) and r["pct_mktcap"] else None
            df.loc[i, "buyback_announce_musd"] = new_amt
            if mc:
                df.loc[i, "pct_mktcap"] = new_amt * 1e6 / mc
            corrected.append(f"{r['ticker']} ${r['buyback_announce_musd']:.0f}M->${new_amt:.0f}M")
        kept.append(r["ticker"])
    df.to_csv(CACHE, index=False)
    print(f"LLM: {len(kept)} annunci CONFERMATI {kept}, {len(dropped)} scartati.")
    for tk, reason in dropped:
        print(f"    scartato {tk}: {reason}")
    if corrected:
        print(f"  Importi corretti: {'; '.join(corrected)}")
    return True


if __name__ == "__main__":
    main()
