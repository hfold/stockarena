"""
fundamentals_pit.py — ARCHIVIO DEI BILANCI EDGAR CON LA DATA DI DEPOSITO (04/12/2026, deciso con l'utente).

Perche': refresh_fundamentals scarica gia' il file companyfacts di EDGAR (tutte le voci di tutti i bilanci) ma ne
tiene una riga per titolo, sovrascritta a ogni trimestrale. Qui se ne conserva un ESTRATTO con la data di deposito
(`filed`): serve a
  - testare fattori sul passato SENZA look-ahead: a una data si usa solo cio' che era gia' depositato;
  - voci che il ranking non legge: cassa operativa, investimenti, margine lordo, azioni in circolazione, debito,
    attivo/passivo correnti (Piotroski F-score, gross profitability, buyback veri, accrual).

Una riga per voce: ticker, tag XBRL, unita', periodo (start/end; start vuoto = valore a una data, es. l'attivo),
valore, anno/periodo fiscale, modulo (10-Q/10-K e rettifiche), data di deposito, numero del deposito. Ogni bilancio
ripete i numeri degli anni prima come confronto: si tiene il PRIMO deposito di ogni (voce, periodo) e quelli dopo
solo se il valore cambia (rettifica). Depositi dal 2009 (prima dal 2017).

File: data/fundamentals_pit/<TICKER>.csv.gz (uno per titolo: nel repo cambia solo chi ha depositato). Aggiornato da refresh_fundamentals (gia' scarica il file di chi deposita una
trimestrale); il primo riempimento:  python -m src.collect.fundamentals_pit --backfill
"""
import argparse
import os
import time

import pandas as pd

from src.paths import data

OUT = data("fundamentals_pit")          # cartella, un file .csv.gz per titolo
SINCE = "2009-01-01"                    # data di deposito minima (era 2017; dal 14/12/2026 dal 2009, primi depositi XBRL:
                                        # ~15 esercizi, anche i test a fine 2021 vedono 10 anni pieni)
FORMS = {"10-Q", "10-K", "10-Q/A", "10-K/A", "10-KT", "10-QT"}
COLS = ["ticker", "tag", "unit", "start", "end", "val", "fy", "fp", "form", "filed", "accn"]

# voci tenute (us-gaap salvo dove indicato). Piu' tag per la stessa voce: le societa' cambiano tag negli anni e
# per settore; si tengono tutti e si sceglie al momento dell'analisi.
TAGS = [
    # conto economico
    "Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "RevenueFromContractWithCustomerIncludingAssessedTax",
    "SalesRevenueNet", "RevenuesNetOfInterestExpense", "OperatingLeaseLeaseIncome", "RegulatedAndUnregulatedOperatingRevenue",
    "InterestAndDividendIncomeOperating", "InterestIncomeExpenseNet",
    "CostOfRevenue", "CostOfGoodsAndServicesSold", "GrossProfit", "OperatingIncomeLoss",
    "NetIncomeLoss", "NetIncomeLossAvailableToCommonStockholdersBasic", "ProfitLoss", "EarningsPerShareDiluted", "EarningsPerShareBasicAndDiluted",
    "InterestExpense", "ResearchAndDevelopmentExpense",
    # flussi di cassa
    "NetCashProvidedByUsedInOperatingActivities", "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations",
    "PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsForRepurchaseOfCommonStock",
    "PaymentsOfDividends", "PaymentsOfDividendsCommonStock", "ShareBasedCompensation",
    # stato patrimoniale
    "Assets", "AssetsCurrent", "Liabilities", "LiabilitiesCurrent", "StockholdersEquity",
    "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",
    "LongTermDebt", "LongTermDebtNoncurrent", "LongTermDebtCurrent", "CashAndCashEquivalentsAtCarryingValue",
    "AccountsReceivableNetCurrent", "InventoryNet",
    # azioni
    "WeightedAverageNumberOfDilutedSharesOutstanding", "CommonStockSharesOutstanding",
    "dei:EntityCommonStockSharesOutstanding",
    # 14/12/2026, per i 10 criteri della pagina titolo (stock_criteria.py):
    # avviamento e immateriali -> capitale TANGIBILE
    "Goodwill", "IntangibleAssetsNetExcludingGoodwill", "FiniteLivedIntangibleAssetsNet",
    "IndefiniteLivedIntangibleAssetsExcludingGoodwill", "IntangibleAssetsNetIncludingGoodwill",
    # ammortamenti -> cassa del proprietario
    "DepreciationDepletionAndAmortization", "DepreciationAndAmortization", "DepreciationAmortizationAndAccretionNet",
    "Depreciation", "AmortizationOfIntangibleAssets",
    # leasing (dal 2019, ASC 842) -> copertura degli oneri fissi
    "OperatingLeaseCost", "LeaseCost", "OperatingLeasePayments", "FinanceLeaseInterestExpense",
    # voci straordinarie e pensioni -> conti puliti
    "RestructuringCharges", "GoodwillImpairmentLoss", "AssetImpairmentCharges", "ImpairmentOfLongLivedAssetsHeldForUse",
    "DefinedBenefitPlanFundedStatusOfPlan",
    # tag alternativi (campione di 70 titoli: InterestExpense manca nel 10-K recente di 3 su 4, il capex di 1 su 4)
    "InterestExpenseNonoperating", "InterestExpenseDebt", "InterestExpenseOperating", "InterestExpenseBorrowings",
    "InterestExpenseLongTermDebt", "InterestPaidNet",
    "PaymentsToAcquireProductiveAssets", "PaymentsToAcquireOtherPropertyPlantAndEquipment", "PaymentsForCapitalImprovements",
    "ReceivablesNetCurrent", "AccountsNotesAndLoansReceivableNetCurrent", "AccountsAndOtherReceivablesNetCurrent",
    # 17/12/2026: altre voci del DEBITO. 85 titoli con interessi importanti risultavano senza debito (YUM, ORCL, KO,
    # PM, CMCSA, CSX, GM...): dal 2016 molti usano le voci "con i leasing finanziari" o il totale breve + lungo
    "LongTermDebtAndCapitalLeaseObligations", "LongTermDebtAndCapitalLeaseObligationsCurrent",
    "LongTermDebtAndCapitalLeaseObligationsIncludingCurrentMaturities", "DebtAndCapitalLeaseObligations",
    "DebtLongtermAndShorttermCombinedAmount", "LongTermNotesPayable", "DebtCurrent", "NotesPayableCurrent",
    # ...e i PEZZI del debito dei REIT e di chi non da' un totale (EXR, DLR, BXP, ESS: obbligazioni + garantito + non
    # garantito; O, MAA: NotesPayable; VRSN: SeniorNotes). Usati solo se mancano tutte le voci sopra
    "NotesPayable", "SeniorNotes", "SeniorLongTermNotes", "SecuredDebt", "UnsecuredDebt", "ConvertibleDebt",
    "OtherNotesPayable", "OtherBorrowings", "CommercialPaper", "UnsecuredLongTermDebt",   # CME
    # crediti ceduti incassati fra gli investimenti (ADM, BG): stock_criteria li riporta nella cassa operativa
    "ProceedsFromCollectionOfRetainedInterestInSecuritizedReceivables", "PaymentsToAcquireRetainedInterestInSecuritizedReceivables",
    # flusso degli investimenti: per il controllo "cassa operativa finita fra gli investimenti" (criteria_checks, FLEX)
    "NetCashProvidedByUsedInInvestingActivities", "NetCashProvidedByUsedInInvestingActivitiesContinuingOperations",
]
UNITS = ("USD", "USD/shares", "shares")


def extract(ticker: str, facts: dict) -> pd.DataFrame:
    """Estratto di un file companyfacts (gia' letto in json): le righe di TAGS depositate da SINCE."""
    rows = []
    for full in TAGS:
        ns, tag = full.split(":") if ":" in full else ("us-gaap", full)
        node = (facts.get("facts", {}).get(ns) or {}).get(tag)
        if not node:
            continue
        for unit in UNITS:
            for p in node.get("units", {}).get(unit, []):
                if p.get("form") not in FORMS or str(p.get("filed", "")) < SINCE or p.get("val") is None:
                    continue
                rows.append((ticker, full, unit, p.get("start"), p.get("end"), p["val"], p.get("fy"), p.get("fp"),
                             p.get("form"), p.get("filed"), p.get("accn")))
    d = pd.DataFrame(rows, columns=COLS)
    return _dedupe(d)


def _dedupe(d: pd.DataFrame) -> pd.DataFrame:
    """Per ogni (titolo, voce, unita', periodo): il primo deposito, poi solo quelli che CAMBIANO il valore."""
    if not len(d):
        return d
    d = d.sort_values(["ticker", "tag", "unit", "start", "end", "filed", "accn"], na_position="first")
    key = ["ticker", "tag", "unit", "start", "end"]
    prev = d.groupby(key, dropna=False)["val"].shift()
    d = d[prev.isna() | (d["val"] != prev)]
    return d.drop_duplicates(key + ["val"], keep="first").reset_index(drop=True)


DTYPES = {"start": str, "end": str, "filed": str, "fp": str}


def _path(ticker: str) -> str:
    return os.path.join(OUT, f"{ticker}.csv.gz")


def pred_path(ticker: str) -> str:
    """Bilanci del codice EDGAR precedente (riorganizzazioni sotto una nuova capogruppo: src/collect/predecessors.py)."""
    return os.path.join(OUT, "pred", f"{ticker}.csv.gz")


def load(tickers: list = None) -> pd.DataFrame:
    """Tutto l'archivio (o solo quei titoli) in un DataFrame, coi bilanci del codice precedente dove verificati
    (depositati prima del codice nuovo: a parita' di periodo chi legge tiene il deposito piu' recente)."""
    if not os.path.isdir(OUT):
        return pd.DataFrame(columns=COLS)
    names = [f"{t}.csv.gz" for t in tickers] if tickers else sorted(os.listdir(OUT))
    paths = [os.path.join(OUT, n) for n in names if n.endswith(".csv.gz")]
    paths += [os.path.join(OUT, "pred", n) for n in names if n.endswith(".csv.gz")]
    parts = [pd.read_csv(p, dtype=DTYPES) for p in paths if os.path.exists(p)]
    return pd.concat(parts, ignore_index=True) if parts else pd.DataFrame(columns=COLS)


def save(parts: dict) -> int:
    """parts = {ticker: estratto}: riscrive il file di quei titoli (uno per titolo, cosi' nel repo cambia solo chi
    ha depositato). Un file identico non si riscrive (gzip senza data: stessi dati -> stessi byte). Ritorna i file
    scritti."""
    os.makedirs(OUT, exist_ok=True)
    n = 0
    for tk, d in parts.items():
        if not len(d):
            continue
        d = d[COLS].sort_values(["tag", "unit", "end", "start", "filed", "accn"], na_position="first")
        p = _path(tk)
        if os.path.exists(p):
            try:
                old = pd.read_csv(p, dtype=DTYPES)
                if old.astype(str).reset_index(drop=True).equals(d.astype(str).reset_index(drop=True)):
                    continue
            except Exception:
                pass
        d.to_csv(p, index=False, compression={"method": "gzip", "mtime": 0})
        n += 1
    return n


def backfill(tickers: list = None, every: int = 50) -> None:
    """Primo riempimento: scarica il companyfacts di ogni costituente (EDGAR: max 10 richieste al secondo)."""
    import json
    from src.collect import refresh_fundamentals as rf
    cons = pd.read_csv(rf.CONSTITUENTS)[["Symbol", "CIK"]].dropna()
    cons["ticker"] = cons["Symbol"].str.replace(".", "-", regex=False)
    c2cik = dict(zip(cons["ticker"], cons["CIK"].astype(int)))
    todo = [t for t in (tickers or c2cik) if t in c2cik]
    parts, fail, t0 = {}, [], time.time()
    for i, tk in enumerate(todo, 1):
        try:
            facts = json.loads(rf._get(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{c2cik[tk]:010d}.json"))
            parts[tk] = extract(tk, facts)
        except Exception as e:
            fail.append((tk, str(e)[:80]))
        time.sleep(0.15)
        if i % every == 0 or i == len(todo):
            n = save(parts)
            parts = {}
            print(f"  [{i}/{len(todo)}] {time.time() - t0:.0f}s, {n} file scritti", flush=True)
    if fail:
        print(f"  non scaricati ({len(fail)}): {fail[:15]}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--backfill", action="store_true")
    ap.add_argument("--tickers", help="solo questi, separati da virgola")
    a = ap.parse_args()
    if a.backfill or a.tickers:
        backfill(a.tickers.split(",") if a.tickers else None)
    d = load()
    mb = sum(os.path.getsize(os.path.join(OUT, f)) for f in os.listdir(OUT)) / 1e6 if os.path.isdir(OUT) else 0
    print(f"{OUT}: {len(d)} righe, {d['ticker'].nunique() if len(d) else 0} titoli, {mb:.1f} MB")
