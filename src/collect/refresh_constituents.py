"""
refresh_constituents.py — Rigenera data/sp500_constituents.csv dalla lista Wikipedia.

L'universo dei titoli (sp500_constituents.csv) era una lista STATICA committata una volta:
si disallineava dalla realta' a ogni modifica dell'indice (aggiunte, rimozioni, scissioni).
Caso scatenante: WBD (Warner Bros. Discovery) si e' scisso in due societa' a ottobre 2026,
Yahoo ha smesso di quotarlo, e il sanity check "ticker fermo da 3 sedute" bloccava OGNI deploy
finche' WBD non veniva tolto a mano. Aggiornando l'universo dalla fonte, i titoli usciti
dall'indice spariscono da soli e non serve piu' intervenire a mano.

Fonte: "List of S&P 500 companies" su Wikipedia (prima tabella). Lo SCHEMA e' identico a
quello storico del CSV (Symbol, Security, GICS Sector, GICS Sub-Industry, Headquarters
Location, Date added, CIK, Founded), quindi i consumatori a valle (factor_ranking che legge
Symbol+GICS Sector+CIK) non cambiano.

Sicurezza: Wikipedia respinge le richieste senza User-Agent browser. Si usa un UA GENERICO
(NON la mail dell'utente, come invece richiede EDGAR): Wikipedia e' un servizio non correlato,
nessun dato personale va mandato li'.

Robustezza: si scrive il CSV SOLO se il parse produce un numero di titoli plausibile (>=480):
se Wikipedia cambia layout o la richiesta fallisce, meglio tenere la lista vecchia che
sovrascriverla con spazzatura (che azzererebbe l'universo e romperebbe il ranking).

Uso:  python -m src.collect.refresh_constituents
"""
import argparse
import io
import os
import ssl
import urllib.request

import certifi
import pandas as pd

from src.paths import data

OUT = data("sp500_constituents.csv")
URL = "https://en.wikipedia.org/wiki/List_of_S%26P_500_companies"
# UA generico: NON la mail dell'utente (Wikipedia e' un servizio non correlato a noi).
UA = "Mozilla/5.0 (compatible; sp500-universe-refresh)"
COLS = ["Symbol", "Security", "GICS Sector", "GICS Sub-Industry",
        "Headquarters Location", "Date added", "CIK", "Founded"]
MIN_TITOLI = 480          # sotto questa soglia il parse e' sospetto -> non sovrascrivo
_SSL = ssl.create_default_context(cafile=certifi.where())


def fetch() -> pd.DataFrame:
    """Scarica e parsa la tabella dei costituenti. Alza se lo schema non e' quello atteso."""
    req = urllib.request.Request(URL, headers={"User-Agent": UA})
    html = urllib.request.urlopen(req, timeout=30, context=_SSL).read().decode("utf-8")
    tabs = pd.read_html(io.StringIO(html))
    # la prima tabella e' quella dei costituenti (ha la colonna Symbol)
    df = next((t for t in tabs if "Symbol" in t.columns), None)
    if df is None:
        raise RuntimeError("tabella costituenti non trovata su Wikipedia (layout cambiato?)")
    mancanti = [c for c in COLS if c not in df.columns]
    if mancanti:
        raise RuntimeError(f"colonne attese mancanti nella tabella Wikipedia: {mancanti}")
    df = df[COLS].copy()
    # il Symbol su Wikipedia usa il punto per le dual-class (BRK.B); il resto del sistema usa
    # il punto anch'esso (price_cache/yfinance). Lascio com'e': coerente con lo storico.
    df["Symbol"] = df["Symbol"].astype(str).str.strip()
    return df


def refresh(dry_run: bool = False) -> int:
    """Scarica, confronta con la lista esistente, scrive (se non dry-run). Ritorna il numero
    di titoli nel nuovo universo. Chiamabile dall'orchestrator senza argparse."""
    nuovo = fetch()
    if len(nuovo) < MIN_TITOLI:
        raise RuntimeError(f"solo {len(nuovo)} titoli dal parse (<{MIN_TITOLI}): "
                           f"non sovrascrivo l'universo (tengo la lista esistente)")

    vecchio = pd.read_csv(OUT) if os.path.exists(OUT) else None
    if vecchio is not None:
        old_set, new_set = set(vecchio["Symbol"]), set(nuovo["Symbol"])
        usciti = sorted(old_set - new_set)
        entrati = sorted(new_set - old_set)
        print(f"[constituents] {len(vecchio)} -> {len(nuovo)} titoli")
        if usciti:
            print(f"  usciti  ({len(usciti)}): {', '.join(usciti)}")
        if entrati:
            print(f"  entrati ({len(entrati)}): {', '.join(entrati)}")
        if not usciti and not entrati:
            print("  nessuna variazione nell'universo")
    else:
        print(f"[constituents] prima generazione: {len(nuovo)} titoli")

    if dry_run:
        print("  (dry-run: non scrivo)")
    else:
        nuovo.to_csv(OUT, index=False)
        print(f"  scritto {OUT}")
    return len(nuovo)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="mostra il diff senza scrivere")
    args = ap.parse_args()
    refresh(dry_run=args.dry_run)


if __name__ == "__main__":
    main()
