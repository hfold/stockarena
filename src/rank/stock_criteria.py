"""
stock_criteria.py — I 10 CRITERI DEL BUSINESS per la pagina del titolo (14/12/2026, chiesto dall'utente sull'esempio di
Mercurio Finance). Ogni criterio e' un si'/no contro una soglia, con il numero che lo prova: NON entra nel ranking
(test del 14/12 su 2021-2026: qualita' nel ciclo, diluizione, cassa e crescita dell'attivo non predicono il mese dopo),
e' un riassunto di lungo periodo dei bilanci da leggere accanto ai fattori.

Fonte: data/fundamentals_pit/ (bilanci EDGAR dal 2009, ultima versione di ogni periodo) + prezzo e capitalizzazione del
ranking + prezzi mensili dal 2009 (data/history/prices_monthly.csv.gz) uniti al price cache giornaliero + 8-K item 4.01/4.02 (data/audit_events.csv e filings_edgar.csv).
Esercizi: quelli annuali (durata 350-380 giorni), gli ultimi 10.

  1 Consistent earnings   nessun anno in perdita OPERATIVA negli ultimi 10 (oltre l'1% dei ricavi; netto per banche
                          e assicurazioni; dal 16/12) e ricavi non in calo in 5 anni
  2 Durable advantage     rendimento operativo sul capitale TANGIBILE (utile operativo / attivo - cassa - avviamento -
                          immateriali - passivo corrente): media 10 anni >= 12% e nessun anno sotto zero
  3 Return on capital     utile netto / (patrimonio + debito a lungo), media 10 anni >= 10%
  4 Real cash             cassa libera (flusso operativo - investimenti) positiva in almeno 4 degli ultimi 5 anni
                          (la cassa sotto l'utile e' nel criterio 8)
  5 Margins that hold     margine operativo dell'ultimo anno >= 80% della mediana a 10 anni e >= 70% dei 3 anni migliori
  6 Retained earnings     valore di Borsa creato per ogni dollaro di utile trattenuto (utile - dividendi - riacquisti),
                          >= 1, sugli ultimi 10 esercizi (prezzi mensili dal 2009); le azioni emesse nel periodo non contano
                          come valore creato; trattenuto sotto il 10% degli utili = non calcolabile (AAPL: rapporto vuoto)
  7 Use of cash           azioni in circolazione: oltre +2% l'anno = no, tra 0 e +2% = senza esito; in calo o ferme = si',
                          ma se i riacquisti pesano (>= 5% degli utili) si giudica il prezzo PAGATO contro il valore di
                          ALLORA (value() coi bilanci gia' usciti e il tasso di allora): almeno meta' della spesa con
                          la capitalizzazione entro +20% del valore = si', altrimenti senza esito (mai no: il valore con
                          crescita al massimo 3.5% non tiene il passo di chi cresce molto)
  8 Clean accounts        nessun segnale: ristrutturazioni/svalutazioni in 3 dei 5 anni, crediti o magazzino saliti oltre
                          il 25% in rapporto ai ricavi in 3 anni, utile sopra la cassa operativa in 3 dei 5 anni, cambio di
                          revisore o bilanci corretti (8-K 4.01/4.02) negli ultimi 3 anni, fondo pensione scoperto oltre
                          il 10% della capitalizzazione
  9 Prudent debt          debito netto <= 4 anni di cassa libera e (utile operativo + 1/3 leasing) >= 4 volte
                          (interessi + 1/3 leasing): la quota interessi dell'affitto, come il rapporto SEC
 10 Margin of safety      capitalizzazione sotto il 70% del valore (vedi value(): cassa del proprietario di un anno normale,
                          crescita solo se dimostrata, al massimo 3.5%, tasso max(decennale USA, 5.5%), meno il debito
                          netto). Giudizio sul prezzo: conveniente sotto il 70%, in linea fino al valore, caro sopra
  9 (prova di resistenza) con debito netto, l'utile operativo che ripete il calo annuo peggiore dei 10 anni deve coprire
                          ancora 2 volte gli oneri fissi

Due giudizi separati, come il manuale di Mercurio: QUALITA' (criteri 1-9: eccellente = nessun no, buono = un solo no
fuori da 1-3, non supera) e PREZZO (conveniente / in linea / caro), incrociati in: da approfondire, in attesa, possibile
trappola, da escludere.

Banche e assicurazioni (niente utile operativo): 2, 4, 5, 9 senza esito, valore sull'utile netto (anche le utility). Senza almeno 5 esercizi: criteri del ciclo senza esito.

Uso:  python -m src.rank.stock_criteria        -> web/criteria/<TICKER>.json
"""
import json
import os

import numpy as np
import pandas as pd

from src.paths import data, web

OUT = web("criteria")                  # cartella: un file <TICKER>.json per titolo (~2 KB, come web/prices/)
AUDIT = data("audit_events.csv")
MIN_RATE = 0.055
SPLIT = (np.log(1 / 1.45), np.log(1.45))   # salto annuo delle azioni oltre x1.45 (o sotto /1.45) = split non rettificato
                                           # (3:2 o piu'); sotto e' emissione o riacquisto vero (O +15%/anno)
BUYBACK_BAND = 1.2     # criterio 7: riacquisti "sensati" con la capitalizzazione fino al 20% sopra il valore di allora
GROWTH_SHARE = 1 / 3   # quota della crescita dimostrata (10 anni) messa nel valore...
GROWTH_CAP = 0.035     # ...al massimo 3.5% l'anno per sempre. Taratura sul manuale di Mercurio (11/11/2026, valore per
                       # azione): AAPL 240 (loro 272), GOOGL 365 (365), TSLA 24 (26.2): sempre dal lato prudente
SAFETY = 0.70          # conveniente sotto il 70% della stima centrale (Mercurio: AAPL 183/272, GOOGL 261/365)
LOSS_ON_OI = True      # perdite per la crescita dimostrata (value) contate sull'utile operativo
LOSS_TOL = 0.01        # ...e solo se la perdita operativa supera l'1% dei ricavi
CYCLE_BASE = "margin"  # chi non dimostra (dal 17/12, deciso con l'utente): margine mediano dei 10 anni x ricavi medi degli
                       # ultimi 5 ("margin"); prima la mediana della cassa dei 10 anni ("median"), che mescolava l'azienda
                       # piccola di 10 anni fa con quella di oggi (MU: $6.8B contro $78.9B del picco 2026; col margine $11.0B).
                       # Prova su 250 titoli: fair value mediano +16%, nessun closer look in piu' o in meno (chi non dimostra
                       # boccia gia' il criterio 1 o il 3)
TAX = 0.21             # per riportare gli interessi al lordo delle tasse (cassa prima dei creditori)
NI_VALUED = ("Utilities",)
# sottosettori GICS dove la cassa operativa segue prestiti, depositi e premi (non e' cassa per i soci): banche,
# assicurazioni (non i broker), banche d'affari, credito al consumo, holding (BRK), mutui. Gli altri finanziari
# (V, MA, borse, broker assicurativi, gestori) hanno conti da azienda normale; le banche depositarie del sottosettore
# "Asset Management & Custody Banks" (BK, STT, NTRS) si riconoscono dall'assenza dell'utile operativo
BALANCE_SHEET = ("Bank", "Reinsurance", "Life & Health Insurance", "Property & Casualty Insurance", "Multi-line Insurance",
                 "Investment Banking", "Consumer Finance", "Multi-Sector Holdings", "Mortgage")   # oltre a banche e assicurazioni: valutate sull'utile, la cassa libera e' tutta investimenti

REV = ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "SalesRevenueNet",
       "RevenueFromContractWithCustomerIncludingAssessedTax", "RevenuesNetOfInterestExpense",
       "RegulatedAndUnregulatedOperatingRevenue", "OperatingLeaseLeaseIncome", "InterestAndDividendIncomeOperating"]
FLOW = {
    "ni": ["NetIncomeLoss", "ProfitLoss"], "oi": ["OperatingIncomeLoss"],
    "cfo": ["NetCashProvidedByUsedInOperatingActivities", "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations"],
    # crediti ceduti (cartolarizzazione) incassati fra gli INVESTIMENTI: si riportano nella cassa operativa (17/12, ADM
    # 2016-2020 e BG 2021-2022 avevano la cassa operativa negativa da anni pur guadagnando: ADM 2018 -$4.8B -> $3.1B)
    "sec_in": ["ProceedsFromCollectionOfRetainedInterestInSecuritizedReceivables"],
    "sec_out": ["PaymentsToAcquireRetainedInterestInSecuritizedReceivables"],
    "cfi": ["NetCashProvidedByUsedInInvestingActivities", "NetCashProvidedByUsedInInvestingActivitiesContinuingOperations"],
    "capex": ["PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets",
              "PaymentsToAcquireOtherPropertyPlantAndEquipment", "PaymentsForCapitalImprovements"],
    "da": ["DepreciationDepletionAndAmortization", "DepreciationAndAmortization", "DepreciationAmortizationAndAccretionNet"],
    "dep": ["Depreciation"], "amort": ["AmortizationOfIntangibleAssets"],
    "div": ["PaymentsOfDividends", "PaymentsOfDividendsCommonStock"], "rep": ["PaymentsForRepurchaseOfCommonStock"],
    "sbc": ["ShareBasedCompensation"], "int": ["InterestExpense", "InterestExpenseNonoperating", "InterestExpenseDebt", "InterestExpenseOperating",
                                                         "InterestExpenseBorrowings", "InterestExpenseLongTermDebt", "InterestPaidNet"],
    "lease": ["OperatingLeaseCost", "LeaseCost", "OperatingLeasePayments"],
    "restr": ["RestructuringCharges"],
    "impair": ["GoodwillImpairmentLoss", "AssetImpairmentCharges", "ImpairmentOfLongLivedAssetsHeldForUse"],
    "sh": ["WeightedAverageNumberOfDilutedSharesOutstanding"],
}
INST = {
    "assets": ["Assets"], "cash": ["CashAndCashEquivalentsAtCarryingValue"], "lc": ["LiabilitiesCurrent"],
    "eq": ["StockholdersEquity", "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"],
    "gw": ["Goodwill"], "intang": ["IntangibleAssetsNetExcludingGoodwill", "FiniteLivedIntangibleAssetsNet"],
    # debito: dal 17/12 anche le voci coi leasing finanziari e i titoli di debito (85 titoli che pagano interessi
    # risultavano a debito zero: YUM dal 2016 scrive LongTermDebtAndCapitalLeaseObligations, ORCL LongTermNotesPayable)
    "ltd": ["LongTermDebt", "LongTermDebtNoncurrent", "LongTermDebtAndCapitalLeaseObligations", "LongTermNotesPayable",
            "UnsecuredLongTermDebt"],
    "ltdc": ["LongTermDebtCurrent", "LongTermDebtAndCapitalLeaseObligationsCurrent", "DebtCurrent", "NotesPayableCurrent"],
    "dtot": ["LongTermDebtAndCapitalLeaseObligationsIncludingCurrentMaturities", "DebtAndCapitalLeaseObligations",
             "DebtLongtermAndShorttermCombinedAmount"],
    # pezzi del debito (REIT e chi non da' un totale), solo se mancano ltd e dtot: NotesPayable e' gia' il totale delle
    # obbligazioni (MAA: 5.41 = non garantito 5.04 + garantito 0.36), altrimenti la somma dei pezzi
    "d_np": ["NotesPayable"], "d_sn": ["SeniorNotes", "SeniorLongTermNotes"], "d_sec": ["SecuredDebt"],
    "d_uns": ["UnsecuredDebt"], "d_cv": ["ConvertibleDebt"], "d_onp": ["OtherNotesPayable"], "d_ob": ["OtherBorrowings"],
    "d_cp": ["CommercialPaper"],
    "ar": ["AccountsReceivableNetCurrent", "ReceivablesNetCurrent", "AccountsNotesAndLoansReceivableNetCurrent",
           "AccountsAndOtherReceivablesNetCurrent"], "inv": ["InventoryNet"], "pension": ["DefinedBenefitPlanFundedStatusOfPlan"],
}


def _latest(d: pd.DataFrame) -> pd.DataFrame:
    """Ultima versione depositata di ogni (voce, periodo)."""
    return d.sort_values("filed").drop_duplicates(["tag", "unit", "start", "end"], keep="last")


def _fy_ends(d: pd.DataFrame) -> set | None:
    """Mesi di chiusura degli esercizi: fine dei periodi di 350-380 giorni presenti in un 10-K (anche come anno di
    confronto). Serve a scartare i 12 mesi mobili che alcuni mettono nei 10-Q (AMZN a ogni trimestre: 56 periodi).
    None (= tutti) se non c'e' nessun 10-K da cui leggerli."""
    if "form" not in d.columns:
        return None
    a = d[d["start"].notna() & d["form"].astype(str).str.startswith("10-K")]
    e = pd.to_datetime(a["end"])
    dur = (e - pd.to_datetime(a["start"])).dt.days
    out = set(e[(dur >= 350) & (dur <= 380)].dt.to_period("M"))
    return out or None


def _annual(d: pd.DataFrame, ends: set | None = None) -> dict:
    """{voce: Series per fine esercizio} dai periodi di 350-380 giorni che chiudono un esercizio (ends, da _fy_ends:
    None = tutti); per piu' tag della stessa voce il primo che ha il dato in quell'anno (ricavi: il piu' grande)."""
    a = d[d["start"].notna()].copy()
    a["e"] = pd.to_datetime(a["end"]); a["dur"] = (a["e"] - pd.to_datetime(a["start"])).dt.days
    a = a[(a["dur"] >= 350) & (a["dur"] <= 380)]
    a["fy"] = a["e"].dt.to_period("M")
    if ends is not None:
        a = a[a["fy"].isin(ends)]
    out = {}
    rv = a[a["tag"].isin(REV)].groupby("fy")["val"].max()
    if len(rv):
        out["rev"] = rv
    for k, tags in FLOW.items():
        parts = [a[a["tag"] == t].groupby("fy")["val"].last() for t in tags]
        s = pd.Series(dtype=float)
        for p in parts:
            s = s.combine_first(p)
        if len(s):
            out[k] = s.sort_index()
    if "cfo" in out and "sec_in" in out:                  # cassa dei crediti ceduti: vedi FLOW["sec_in"]
        adj = out["sec_in"].sub(out.get("sec_out", pd.Series(dtype=float)), fill_value=0)
        out["cfo"] = out["cfo"].add(adj.reindex(out["cfo"].index).fillna(0))
    return out


def _instant(d: pd.DataFrame, fys) -> dict:
    """{voce: Series ai fine esercizio} per i valori a una data."""
    i = d[d["start"].isna()].copy()
    i["fy"] = pd.to_datetime(i["end"]).dt.to_period("M")
    out = {}
    for k, tags in INST.items():
        s = pd.Series(dtype=float)
        for t in tags:
            s = s.combine_first(i[i["tag"] == t].groupby("fy")["val"].last())
        if len(s):
            out[k] = s.sort_index()
    return out


def _g(x: dict, k: str, fy, default=np.nan):
    s = x.get(k)
    return float(s[fy]) if s is not None and fy in s.index and pd.notna(s[fy]) else default


def _debt_parts(I: dict, fy) -> float:
    """Debito dai pezzi (REIT e chi non da' un totale): NotesPayable + commercial paper, altrimenti la somma di
    obbligazioni senior, garantito, non garantito, convertibili, altri titoli e prestiti, commercial paper. NaN se nessuno."""
    np_ = _g(I, "d_np", fy)
    if np.isfinite(np_):
        return np_ + _g(I, "d_cp", fy, 0)
    v = [_g(I, k, fy) for k in ("d_sn", "d_sec", "d_uns", "d_cv", "d_onp", "d_ob", "d_cp")]
    v = [x for x in v if np.isfinite(x)]
    return float(sum(v)) if v else np.nan


def _debt_lt(I: dict, fy) -> float:
    """Debito a lungo termine: la voce dedicata, altrimenti il totale meno la quota entro l'anno, altrimenti i pezzi
    (0 se non c'e' niente)."""
    v = _g(I, "ltd", fy)
    if np.isfinite(v):
        return v
    t = _g(I, "dtot", fy)
    if np.isfinite(t):
        return max(t - _g(I, "ltdc", fy, 0), 0.0)
    p = _debt_parts(I, fy)
    return p if np.isfinite(p) else 0.0


def _debt_tot(I: dict, fy) -> float:
    """Debito totale: lungo + entro l'anno, altrimenti la voce del totale, altrimenti i pezzi, altrimenti la sola
    quota entro l'anno."""
    v = _g(I, "ltd", fy)
    if np.isfinite(v):
        return v + _g(I, "ltdc", fy, 0)
    t = _g(I, "dtot", fy)
    if np.isfinite(t):
        return t
    p = _debt_parts(I, fy)
    return p if np.isfinite(p) else _g(I, "ltdc", fy, 0)


def _cap_debt(I: dict, fy, fin: bool) -> float:
    """Debito nel capitale investito (criterio 3 e crescita dimostrata): zero per banche e assicurazioni, dove le
    obbligazioni sono raccolta da prestare come i depositi (materia prima, non capitale): li' conta il patrimonio.
    JPM: 435 miliardi di obbligazioni contro 362 di patrimonio, col debito il rendimento cadrebbe dal 13% al 6%."""
    return 0.0 if fin else _debt_lt(I, fy)


def _pct(v, nd=0):
    return "-" if v is None or not np.isfinite(v) else f"{v * 100:+.{nd}f}%".replace("+-", "-")


def _crit(k, ok, value, thr, detail=""):
    """Un criterio. I testi sono stringhe o coppie (inglese, italiano): l'italiano va in v_it / th_it / d_it (17/12,
    sito in due lingue); l'inglese resta in v / th / d, da cui la pagina legge anche alcuni numeri."""
    out = {"k": k, "ok": ok}
    for key, x in (("v", value), ("th", thr), ("d", detail)):
        if isinstance(x, tuple):
            out[key], out[key + "_it"] = x
        else:
            out[key] = x
    return out


# SPIEGAZIONE DI OGNI REQUISITO (17/12, tooltip della "i" nella pagina), per etichetta inglese; le etichette che
# cambiano coi numeri (prova di resistenza) si riconoscono dall'inizio
REQ_HELP = {
    "No operating loss year in the last 10": (
        "An operating loss year is a fiscal year with operating income (revenue minus operating costs, before interest, "
        "taxes and gains or losses on investments) below zero by more than 1% of revenue. Looks at the last 10 fiscal "
        "years. A net loss caused only by items below operating income, such as the write-down of a stake in another "
        "company or a one-off tax, does not count: it says nothing about the business itself. Write-downs of goodwill "
        "and restructuring charges are inside operating income, so they do count.",
        "Anno in perdita operativa = esercizio con utile operativo (ricavi meno costi della gestione, prima di interessi, "
        "tasse e utili o perdite su partecipazioni) sotto zero per più dell'1% dei ricavi. Guarda gli ultimi 10 esercizi. "
        "Una perdita netta dovuta solo a voci sotto l'utile operativo, come la svalutazione di una quota in un'altra "
        "società o una tassa una tantum, non conta: non dice niente sul business. Le svalutazioni dell'avviamento e le "
        "ristrutturazioni stanno dentro l'utile operativo, quindi contano."),
    "No loss year in the last 10": (
        "A loss year is a fiscal year with net income (the bottom line of the income statement) below zero. Looks at the "
        "last 10 fiscal years. Banks and insurers are judged on net income: operating income is not used for "
        "these accounts.",
        "Anno in perdita = esercizio con utile netto (l'ultima riga del conto economico) sotto zero. Guarda gli ultimi 10 "
        "esercizi. Per banche e assicurazioni conta l'utile netto: l'utile operativo non si usa per questi bilanci."),
    "Revenue not shrinking over 5 years": (
        "Average yearly growth of total revenue between the last fiscal year and five years before: (last / five years "
        "ago)^(1/5) - 1. Passes if not negative, that is last year's revenue is not below that of five years earlier; "
        "the years in between do not count.",
        "Crescita media annua dei ricavi totali tra l'ultimo esercizio e cinque anni prima: (ultimo / cinque anni "
        "prima)^(1/5) - 1. Passa se non è negativa, cioè se i ricavi dell'ultimo anno non sono sotto quelli di cinque "
        "anni prima; gli anni in mezzo non contano."),
    "10-year average return on tangible capital at least 12%": (
        "Operating income / tangible capital, where tangible capital = assets - cash - goodwill - intangibles - current "
        "liabilities: the capital the business really needs to run. A high return year after year means rivals cannot "
        "compete it away. Average of the last 10 years.",
        "Utile operativo / capitale tangibile, dove capitale tangibile = attivo - cassa - avviamento - immateriali - "
        "passività correnti: il capitale che serve davvero all'azienda per lavorare. Un rendimento alto anno dopo anno "
        "vuol dire che i concorrenti non riescono a portarglielo via. Media degli ultimi 10 anni."),
    "No year below zero": (
        "The same return on tangible capital must be positive in every one of the 10 years: an advantage that holds in "
        "bad years too. Shows the worst year.",
        "Lo stesso rendimento sul capitale tangibile deve essere positivo in tutti i 10 anni: un vantaggio che regge "
        "anche negli anni difficili. Mostra l'anno peggiore."),
    "10-year average return on capital at least 10%": (
        "Net income / (equity + long-term debt): how much the company earns on all the money invested in it, by "
        "shareholders and lenders. Average of the last 10 years.",
        "Utile netto / (patrimonio + debito a lungo termine): quanto guadagna l'azienda su tutto il denaro investito, "
        "dai soci e dai creditori. Media degli ultimi 10 anni."),
    "Free cash flow positive in at least 4 of the last 5 years": (
        "Free cash flow = operating cash flow - capital expenditure: the cash left after the investments needed to keep "
        "and grow the business. Shows the years it was negative.",
        "Flusso di cassa libero = flusso di cassa operativo - investimenti: la cassa che resta dopo gli investimenti "
        "che servono a mantenere e far crescere l'azienda. Mostra gli anni in cui è stato negativo."),
    "Last-year operating margin at least 80% of the 10-year median": (
        "Operating margin = operating income / revenue. Last year's margin against its median over 10 years: at least "
        "80%, so margins have not fallen well below normal.",
        "Margine operativo = utile operativo / ricavi. Il margine dell'ultimo anno contro la sua mediana dei 10 anni: "
        "almeno l'80%, cioè i margini non sono scesi molto sotto il normale."),
    "Last-year operating margin at least 70% of the best 3 years": (
        "Last year's margin against the best 3 consecutive years (their median): at least 70%. A margin that collapsed "
        "from its peak does not hold, even if it is still close to a low median.",
        "Il margine dell'ultimo anno contro i 3 anni consecutivi migliori (la loro mediana): almeno il 70%. Un margine "
        "crollato dal picco non tiene, anche se resta vicino a una mediana bassa."),
    "At least $1 of market value created per $1 retained": (
        "Earnings kept in the business (net income - dividends - buybacks) over the last fiscal years, against the "
        "market value created in the same period (new shares issued do not count as value created). No verdict when "
        "the company keeps less than 10% of its earnings. It moves mostly with the share price.",
        "Utili tenuti in azienda (utile netto - dividendi - riacquisti) negli ultimi esercizi, contro il valore di "
        "mercato creato nello stesso periodo (le nuove azioni emesse non contano come valore creato). Nessun giudizio se "
        "l'azienda trattiene meno del 10% degli utili. Si muove soprattutto col prezzo dell'azione."),
    "Shares flat or falling (up to +2% a year: no verdict)": (
        "Average yearly change in shares outstanding over the last 5 years. Falling or flat = yes; growing more than 2% "
        "a year (stock pay, new issues) = no; in between = no verdict.",
        "Variazione media annua delle azioni in circolazione negli ultimi 5 anni. In calo o ferme = sì; in crescita "
        "oltre il 2% l'anno (compensi in azioni, nuove emissioni) = no; in mezzo = nessun giudizio."),
    "At least half of buybacks at fair prices (value at the time)": (
        "When buybacks are material, the price paid is checked: at least half of the money spent with the market cap "
        "no more than 20% above the value estimated at the time (same method as the margin of safety, with the accounts "
        "and rates known then). Otherwise no verdict: a value growing at most 3.5% cannot keep up with fast growers.",
        "Se i riacquisti sono rilevanti si controlla il prezzo pagato: almeno metà della spesa con la capitalizzazione "
        "al massimo 20% sopra il valore stimato allora (stesso metodo del margine di sicurezza, coi bilanci e i tassi "
        "noti allora). Altrimenti nessun giudizio: un valore che cresce al massimo del 3.5% non sta dietro a chi cresce in fretta."),
    "Restructuring or write-downs above 5% of operating income in fewer than 3 of the last 5 years": (
        "Restructuring charges and write-downs count in a year when above 5% of operating income. In 3 or more of the "
        "last 5 years they are not one-offs but a recurring cost presented as exceptional.",
        "Ristrutturazioni e svalutazioni contano in un anno se superano il 5% dell'utile operativo. In 3 o più degli "
        "ultimi 5 anni non sono più eccezioni ma un costo ricorrente presentato come straordinario."),
    "Receivables not up more than 25% as a share of revenue in 3 years": (
        "Customer receivables as a share of revenue, now against 3 years ago. Up more than 25% can mean sales booked "
        "before being collected.",
        "Crediti verso i clienti in rapporto ai ricavi, oggi contro 3 anni fa. Saliti oltre il 25% possono voler dire "
        "vendite registrate prima di essere incassate."),
    "Inventory not up more than 25% as a share of revenue in 3 years": (
        "Inventory as a share of revenue, now against 3 years ago. Up more than 25% can mean goods that do not sell.",
        "Magazzino in rapporto ai ricavi, oggi contro 3 anni fa. Salito oltre il 25% può voler dire merce che non si vende."),
    "Earnings above operating cash in fewer than 3 of the last 5 years": (
        "Net income above operating cash flow means earnings that do not turn into cash. Allowed in at most 2 of the "
        "last 5 years.",
        "Utile netto sopra il flusso di cassa operativo vuol dire utili che non diventano cassa. Ammesso al massimo in "
        "2 degli ultimi 5 anni."),
    "No auditor change or restatement in 3 years (8-K 4.01 / 4.02)": (
        "Filings to the SEC in the last 3 years: an 8-K with item 4.01 means the auditor changed, item 4.02 means past "
        "financial statements are no longer reliable and get restated.",
        "Comunicazioni alla SEC degli ultimi 3 anni: un 8-K con la voce 4.01 vuol dire cambio di revisore, la voce 4.02 "
        "che i bilanci passati non sono più affidabili e vengono riemessi."),
    "Pension deficit at most 10% of market cap": (
        "Pension promises to employees not covered by the plan's assets. A deficit above 10% of market cap is a hidden debt.",
        "Pensioni promesse ai dipendenti non coperte dalle attività del fondo. Un buco oltre il 10% della "
        "capitalizzazione è un debito nascosto."),
    "Net debt at most 4 years of free cash flow": (
        "Net debt (debt - cash) divided by free cash flow (median of the last 5 years): the years needed to repay it. "
        "Net cash passes.",
        "Debito netto (debito - cassa) diviso il flusso di cassa libero (mediana degli ultimi 5 anni): gli anni che "
        "servono per ripagarlo. Con cassa netta passa."),
    "Operating income at least 4 times fixed charges (interest + 1/3 of rent)": (
        "Operating income plus the interest part of rent, divided by the fixed charges: interest plus one third of "
        "lease costs, as in the SEC fixed-charge ratio.",
        "Utile operativo più la parte di interessi degli affitti, diviso gli oneri fissi: interessi più un terzo dei "
        "costi di leasing, come nel rapporto della SEC sugli oneri fissi."),
    "Stress test": (
        "If operating income fell again by its worst yearly drop of the last 10 years, the fixed charges must still be "
        "covered at least 2 times. Not needed with net cash.",
        "Se l'utile operativo scendesse di nuovo quanto nel suo calo annuo peggiore degli ultimi 10 anni, gli oneri "
        "fissi devono restare coperti almeno 2 volte. Con cassa netta non serve."),
}


def _bn(x: float) -> str:
    """Dollari in miliardi per le note di calcolo: $2333B, $23.4B, $450M; negativi col segno davanti (-$95B)."""
    a, sg = abs(x), "-" if x < 0 else ""
    if a < 0.5e6:
        return "$0"
    if a >= 100e9:
        return f"{sg}${a / 1e9:.0f}B"
    if a >= 1e9:
        return f"{sg}${a / 1e9:.1f}B"
    return f"{sg}${a / 1e6:.0f}M"


def _calc(*lines) -> tuple:
    """Calcolo di un requisito coi numeri del titolo (17/12, dettaglio espandibile nella pagina): righe (inglese,
    italiano), le vuote saltate -> (testo inglese, testo italiano), una riga per a capo."""
    ls = [x for x in lines if x]
    return "\n".join(x[0] for x in ls), "\n".join(x[1] for x in ls)


def _ok(ok, need=None) -> tuple:
    """Riga finale del calcolo: la soglia (inglese, italiano) e l'esito."""
    en, it = need if need else (None, None)
    pe, pi = ("no verdict", "nessun giudizio") if ok is None else (("passes", "passa") if ok else ("fails", "non passa"))
    return (f"{en}: {pe}." if en else pe.capitalize() + ".", f"{it}: {pi}." if it else pi.capitalize() + ".")


def _yrs(pairs, fmt) -> str:
    """'2016 3.1% · 2017 2.3% · ...' per le serie annuali del calcolo."""
    return " · ".join(f"{y} {fmt(v)}" if v is not None and np.isfinite(v) else f"{y} n/a" for y, v in pairs)


def _anni(n: int) -> str:
    return f"{n} anno" if n == 1 else f"{n} anni"


def _shn(x: float) -> str:
    return f"{x / 1e9:.2f}B" if x >= 1e9 else f"{x / 1e6:.0f}M"


def _req(label, value, ok, vh=None) -> dict:
    """Un requisito del criterio (17/12, la pagina li elenca uno per riga): cosa serve, il dato dell'azienda, superato
    (True/False) o non giudicabile (None), e la chiave della spiegazione (hk -> REQ_HELP, scritta una volta sola in
    criteria_help.json invece che in ogni titolo). Testi stringhe o coppie (inglese, italiano) come in _crit.
    vh = il calcolo del dato di QUESTO titolo, coi suoi numeri (tooltip della "i" accanto al valore)."""
    out = {"ok": None if ok is None else bool(ok)}
    en = label[0] if isinstance(label, tuple) else label
    hk = en if en in REQ_HELP else next((k for k in REQ_HELP if en.startswith(k)), None)
    if hk:
        out["hk"] = hk
    for key, x in (("t", label), ("v", value), ("vh", vh)):
        if x is None:
            continue
        if isinstance(x, tuple):
            out[key], out[key + "_it"] = x
        else:
            out[key] = x
    return out


def _with(c: dict, reqs: list, note=None) -> dict:
    """Aggiunge al criterio i requisiti (r) e una nota con il resto dei numeri (n / n_it)."""
    c["r"] = reqs
    if note:
        if isinstance(note, tuple):
            c["n"], c["n_it"] = note
        else:
            c["n"] = note
    return c


def _p1(v):
    return f"{v * 100:.1f}%"


def _join(parts, sep="; ") -> tuple:
    """Unisce testi a due lingue (coppie) o solo inglesi in una coppia (inglese, italiano)."""
    return (sep.join(p[0] if isinstance(p, tuple) else p for p in parts),
            sep.join(p[1] if isinstance(p, tuple) else p for p in parts))


def _owner_cash(A: dict, f) -> float:
    """Cassa del proprietario di un esercizio: flusso operativo - investimenti di mantenimento (il minore tra capex e
    ammortamenti) - compensi in azioni."""
    cfo, maint, sbc = _owner_parts(A, f)
    return cfo - maint - sbc if np.isfinite(cfo) else np.nan


def _owner_parts(A: dict, f) -> tuple:
    """(flusso operativo, investimenti di mantenimento, compensi in azioni) di un esercizio: i pezzi di _owner_cash,
    mostrati anche nel calcolo del fair value della pagina (17/12)."""
    cfo = _g(A, "cfo", f)
    cx, da = _g(A, "capex", f, 0), _g(A, "da", f)
    if not np.isfinite(da):
        da = _g(A, "dep", f, 0) + _g(A, "amort", f, 0) or np.nan
    maint = min(cx, da) if np.isfinite(da) and da > 0 else cx
    return cfo, maint, _g(A, "sbc", f, 0)


def _loss_year(A: dict, f, earnings_based: bool = False) -> bool:
    """Anno in perdita, per il criterio 1 e per la crescita dimostrata del valore: sull'UTILE OPERATIVO, perche' una
    svalutazione di partecipazioni o una posta fuori gestione (AMZN 2022, Rivian; la tassa una tantum della riforma
    fiscale USA 2017) non dice che il business perde. Le straordinarie che si ripetono sono gia' nel criterio 8, gli
    interessi nel 9. Una perdita operativa sotto l'1% dei ricavi non conta (DECK 2017, IT 2017: pochi milioni).
    Chi non ha l'utile operativo o earnings_based: utile netto (value: banche, assicurazioni e utility; criterio 1: banche
    e assicurazioni, le utility sull'operativo). Criterio 1 dal 16/12, value dal 15/12."""
    oi = _g(A, "oi", f)
    if LOSS_ON_OI and not earnings_based and np.isfinite(oi):
        rv = _g(A, "rev", f)
        return bool(oi < -LOSS_TOL * rv if np.isfinite(rv) and rv > 0 else oi < 0)
    x = _g(A, "ni", f)
    return bool(np.isfinite(x) and x < 0)


def value(A: dict, I: dict, fys: list, rate: float, earnings_based: bool = False, fin: bool = False) -> dict | None:
    """Stima centrale del valore per i soci con i bilanci di fys (gli ultimi 10; servono almeno 5), come il manuale di
    Mercurio: cassa del proprietario di un anno "normale", crescita solo se dimostrata, debito netto sottratto.
      - dimostra di saper reinvestire = nessun anno in perdita e utile / (patrimonio + debito) medio >= 10%
      - base: mediana degli ultimi 3 anni se dimostra, altrimenti mediana dei 10 (anno normale lungo il ciclo: chi e'
        diventato redditizio da poco, o e' al picco, non viene pagato sull'anno migliore)
      - crescita: un terzo della minore tra crescita della cassa del proprietario (mediana primi 3 / ultimi 3 anni) e dei
        ricavi, al massimo 3.5%, solo se dimostra; zero altrimenti
      - valore = base x (1 + g) / (tasso - g) - debito netto. La base e' al lordo degli interessi (cassa prima dei
        creditori), il debito si toglie una volta sola.
    Banche, assicurazioni e utility (earnings_based): base = utile netto, gia' dopo gli interessi, debito non sottratto
    (per le banche e' materia prima, per le utility e' finanziato dalle tariffe), crescita zero."""
    fys = list(fys)[-10:]
    if len(fys) < 5:
        return None
    if earnings_based:
        flow = {f: _g(A, "ni", f) for f in fys}
    else:
        flow = {f: _owner_cash(A, f) + _g(A, "int", f, 0) * (1 - TAX) for f in fys}
    oc = pd.Series(flow, dtype=float).dropna()
    if len(oc) < 5:
        return None
    loss_years = [f.year for f in fys if _loss_year(A, f, earnings_based)]
    losses = len(loss_years)
    roc = []
    for f in fys:
        e_, dbt, x = _g(I, "eq", f), _cap_debt(I, f, fin), _g(A, "ni", f)
        if np.isfinite(e_) and e_ + dbt > 0 and np.isfinite(x):
            roc.append(x / (e_ + dbt))
    proven = losses == 0 and len(roc) >= 5 and float(np.mean(roc)) >= 0.10
    gh, g_oc, g_rev = [], np.nan, np.nan
    m0, m1 = float(oc.iloc[:3].median()), float(oc.iloc[-3:].median())
    if m0 > 0 and m1 > 0:
        g_oc = (m1 / m0) ** (1 / (len(oc) - 3)) - 1
        gh.append(g_oc)
    rv = A.get("rev")
    if rv is not None:
        r_ = rv.reindex(fys).dropna()
        if len(r_) >= 5 and r_.iloc[0] > 0 and r_.iloc[-1] > 0:
            g_rev = (r_.iloc[-1] / r_.iloc[0]) ** (1 / (len(r_) - 1)) - 1
            gh.append(g_rev)
    hist = min(gh) if gh else np.nan
    # banche, assicurazioni e utility: crescita zero, perche' per crescere trattengono capitale (patrimonio di vigilanza,
    # rete da finanziare) e quella parte dell'utile non e' cassa per i soci (JPM con crescita: 32 volte gli utili)
    g = float(np.clip(hist * GROWTH_SHARE, 0, GROWTH_CAP)) if proven and np.isfinite(hist) and not earnings_based else 0.0
    base = m1 if proven else float(oc.median())
    kind, mg_med, rev5, rev5_n = ("3y" if proven else "cycle"), np.nan, np.nan, 0
    if not proven and not earnings_based and CYCLE_BASE == "margin" and rv is not None:
        r_ = rv.reindex(oc.index)
        ok_ = r_ > 0
        r5 = rv.reindex(fys[-5:]).dropna()
        if ok_.sum() >= 5 and len(r5):
            mg_med, rev5, rev5_n = float((oc[ok_] / r_[ok_]).median()), float(r5.mean()), len(r5)
            # margine mediano negativo con la mediana della cassa positiva (APA: perdite negli anni dei ricavi alti):
            # si tiene la mediana della cassa, per non perdere un valore che c'e'
            if mg_med * rev5 > 0 or base <= 0:
                base, kind = mg_med * rev5, "margin"
    last = fys[-1]
    debt, cash = _debt_tot(I, last), _g(I, "cash", last, 0)
    net = 0.0 if earnings_based else debt - cash
    central = base * (1 + g) / (rate - g) - net if base > 0 else np.nan
    return {"central": central, "base": base, "g": g, "hist": hist, "proven": proven, "net": net,
            "years": len(oc), "earnings": earnings_based,
            # i pezzi del calcolo, per il passo passo della pagina (17/12)
            "flows": oc, "g_oc": g_oc, "g_rev": g_rev, "debt": debt, "cash": cash, "last": last,
            # perche' non dimostra (17/12, MU: "non ha saputo reinvestire, cosa vuol dire?")
            "loss_years": loss_years, "roc_avg": float(np.mean(roc)) if roc else np.nan, "roc_n": len(roc),
            "kind": kind, "mg_med": mg_med, "rev5": rev5, "rev5_n": rev5_n}


def market_caps(A: dict, px: pd.Series | None, mcap: float) -> dict:
    """{esercizio: (capitalizzazione media dell'anno, capitalizzazione a fine anno)}, ricostruite da quella di oggi
    coi prezzi rettificati (media dell'anno o ultimo prezzo), la variazione delle azioni (salti oltre x1.45 = split,
    ignorati: i prezzi rettificati li hanno gia') e i dividendi staccati da allora (i prezzi rettificati li tolgono dal
    passato, la capitalizzazione di allora li conteneva). Solo esercizi coperti dai prezzi (almeno 10 punti nell'anno:
    mensili prima del price cache, giornalieri dopo)."""
    if px is None or not len(px) or not mcap or not np.isfinite(mcap) or "ni" not in A:
        return {}
    fys = sorted(A["ni"].index)
    sh = A.get("sh", pd.Series(dtype=float))
    p_now = float(px.iloc[-1])
    yr = {}
    for f in fys:
        e = f.to_timestamp(how="end"); s0 = e - pd.DateOffset(years=1)
        w = px[(px.index > s0) & (px.index <= e)]
        if len(w) >= 10 and (w.index[-1] - w.index[0]).days >= 300 and (e - w.index[-1]).days <= 31:
            yr[f] = (float(w.mean()), float(w.iloc[-1]))

    def sh_ratio(f):                                       # azioni(f) / azioni(ultimo), senza i salti da split
        r = 1.0
        for a, b in zip(fys[fys.index(f):], fys[fys.index(f) + 1:]):
            x0, x1 = (float(sh[a]) if a in sh.index else np.nan), (float(sh[b]) if b in sh.index else np.nan)
            if np.isfinite(x0) and np.isfinite(x1) and x0 > 0 and SPLIT[0] < np.log(x1 / x0) < SPLIT[1]:
                r *= x0 / x1
        return r

    est = {f: (mcap * m / p_now * sh_ratio(f), mcap * e / p_now * sh_ratio(f)) for f, (m, e) in yr.items()}
    out = {}
    for f in est:                                          # + dividendi staccati da allora (rendimento sulla stima)
        later = [y for y in fys if y > f and y in est]
        after = sum(_g(A, "div", y, 0) / est[y][0] for y in later)
        out[f] = (est[f][0] * np.exp(after + 0.5 * _g(A, "div", f, 0) / est[f][0]), est[f][1] * np.exp(after))
    return out


def _quarters(d: pd.DataFrame, A: dict, f) -> list:
    """Riacquisti dell'esercizio f trimestre per trimestre: [(inizio, fine, spesa)] dai progressivi dei 10-Q (3, 6, 9 mesi
    e l'anno dal 10-K, stessa data di inizio). Senza i progressivi: un solo blocco con tutto l'anno."""
    total = _g(A, "rep", f, 0)
    e = f.to_timestamp(how="end")
    r = d[d["tag"].isin(FLOW["rep"]) & d["start"].notna()].copy()
    r["s"], r["e"] = pd.to_datetime(r["start"]), pd.to_datetime(r["end"])
    yr = r[(r["e"].dt.to_period("M") == f) & ((r["e"] - r["s"]).dt.days.between(350, 380))]
    if len(yr):
        s0 = yr["s"].iloc[0]
        ytd = r[(r["s"] == s0) & (r["e"] <= yr["e"].iloc[0])].sort_values("e").drop_duplicates("e", keep="last")
        if len(ytd) >= 2:
            out, prev, ps = [], 0.0, s0
            for _, x in ytd.iterrows():
                out.append((ps, x["e"], float(x["val"]) - prev))
                prev, ps = float(x["val"]), x["e"] + pd.Timedelta(days=1)
            return [q for q in out if q[2] > 0]
    return [(e - pd.DateOffset(years=1) + pd.Timedelta(days=1), e, total)] if total > 0 else []


def buybacks_vs_value(A: dict, I: dict, px: pd.Series | None, mcap: float, rates, earnings_based: bool = False,
                      d: pd.DataFrame | None = None, filed: dict | None = None, fin: bool = False) -> list:
    """Riacquisti degli ultimi 5 esercizi, trimestre per trimestre, contro il valore stimato IN QUEL MOMENTO:
    [(fine trimestre, spesa, capitalizzazione media del trimestre, valore)].
    - spesa: dai progressivi dei 10-Q (senza: l'anno intero come un blocco)
    - capitalizzazione: quella media dell'esercizio (market_caps) x prezzo medio del trimestre / prezzo medio dell'anno
    - valore: value() coi soli bilanci annuali gia' depositati a inizio trimestre (filed: esercizio -> data del primo
      10-K) e il tasso di allora."""
    caps = market_caps(A, px, mcap)
    if not caps:
        return []
    fys = sorted(A["ni"].index)
    filed = filed or {}
    out = []
    for f in fys[-5:]:
        if _g(A, "rep", f, 0) <= 0 or f not in caps:
            continue
        e = f.to_timestamp(how="end")
        yr = px[(px.index > e - pd.DateOffset(years=1)) & (px.index <= e)]
        qs = _quarters(d, A, f) if d is not None else []
        if not qs:
            qs = [(e - pd.DateOffset(years=1) + pd.Timedelta(days=1), e, _g(A, "rep", f, 0))]
        for q0, q1, spent in qs:
            w = px[(px.index >= q0) & (px.index <= q1 + pd.Timedelta(days=3))]
            cap = caps[f][0] * (float(w.mean()) / float(yr.mean()) if len(w) and len(yr) else 1.0)
            # bilanci noti a inizio trimestre (senza la data di deposito: tutti gli esercizi chiusi prima di f)
            prior = [x for x in fys if x < f and (x not in filed or filed[x] <= q0)]
            v = value(A, I, prior, rates(q0), earnings_based, fin)
            if v is None:
                continue
            out.append((pd.Timestamp(q1), spent, cap, v["central"] if np.isfinite(v["central"]) else 0.0))
    return out


def _first_filed(d: pd.DataFrame) -> dict:
    """{esercizio: data del primo 10-K che lo riporta} (dall'utile netto annuale)."""
    a = d[d["tag"].isin(FLOW["ni"]) & d["start"].notna()].copy()
    if "form" in a.columns:
        a = a[a["form"].astype(str).str.startswith("10-K")]
    e = pd.to_datetime(a["end"])
    a = a[(e - pd.to_datetime(a["start"])).dt.days.between(350, 380)]
    a["fy"] = pd.to_datetime(a["end"]).dt.to_period("M")
    return {k: pd.Timestamp(v) for k, v in a.groupby("fy")["filed"].min().items()}


def _fv_steps(tk: str, A: dict, V: dict, rate: float, central: float, mcap: float, sh_now: float) -> tuple:
    """Il calcolo del fair value passo per passo coi numeri del titolo (17/12, tooltip della "i" del criterio 10):
    (inglese, italiano), un passo per riga."""
    b, g, fl, last = V["base"], V["g"], V["flows"], V["last"]
    en, it = [f"How we get to {tk}'s fair value, step by step:"], [f"Come si arriva al fair value di {tk}, passo per passo:"]
    y = last.year
    if V["earnings"]:
        en.append(f"1. Banks, insurers and utilities start from net income, already after interest; debt is not subtracted. "
                  f"{y}: {_bn(fl.iloc[-1])}.")
        it.append(f"1. Banche, assicurazioni e utility partono dall'utile netto, già dopo gli interessi; il debito non si "
                  f"toglie. {y}: {_bn(fl.iloc[-1])}.")
    else:
        cfo, maint, sbc = _owner_parts(A, last)
        ia = fl.iloc[-1] - (cfo - maint - sbc)
        en.append(f"1. Owner cash of each year = operating cash flow - maintenance investment (the lower of investment and "
                  f"depreciation) - stock pay + interest after tax (debt comes off once, at the end). "
                  f"{y}: {_bn(cfo)} - {_bn(maint)} - {_bn(sbc)} + {_bn(ia)} = {_bn(fl.iloc[-1])}.")
        it.append(f"1. Cassa del proprietario di ogni anno = flusso operativo - investimenti di mantenimento (il minore tra "
                  f"investimenti e ammortamenti) - compensi in azioni + interessi al netto delle tasse (il debito si toglie "
                  f"una volta sola, alla fine). {y}: {_bn(cfo)} - {_bn(maint)} - {_bn(sbc)} + {_bn(ia)} = {_bn(fl.iloc[-1])}.")
    if V["proven"]:
        l3 = ", ".join(f"{k.year} {_bn(v)}" for k, v in fl.iloc[-3:].items())
        en.append(f"2. Normal year: it has proven it reinvests well (no loss year, return on capital at least 10%), so the "
                  f"median of the last 3 years ({l3}) = {_bn(b)}.")
        it.append(f"2. Anno normale: ha dimostrato di saper reinvestire (nessun anno in perdita, rendimento del capitale "
                  f"almeno 10%), quindi la mediana degli ultimi 3 anni ({l3}) = {_bn(b)}.")
    else:
        # quale delle due condizioni manca, coi numeri del titolo
        ly, ra, rn = V.get("loss_years") or [], V.get("roc_avg", np.nan), V.get("roc_n", 0)
        w_en, w_it = [], []
        if ly:
            w_en.append(f"{len(ly)} operating loss year{'s' if len(ly) > 1 else ''}: {', '.join(map(str, ly))}")
            w_it.append(f"{len(ly)} {'anni' if len(ly) > 1 else 'anno'} in perdita operativa: {', '.join(map(str, ly))}")
        if rn < 5:
            w_en.append("return on capital measurable in fewer than 5 years")
            w_it.append("rendimento del capitale misurabile in meno di 5 anni")
        elif np.isfinite(ra) and ra < 0.10:
            w_en.append(f"average return on capital {_pct(ra)}, below 10%")
            w_it.append(f"rendimento medio del capitale {_pct(ra)}, sotto il 10%")
        w_en, w_it = " and ".join(w_en) or "conditions not met", " e ".join(w_it) or "condizioni non soddisfatte"
        head_en = (f"2. Normal year: proving it reinvests well takes no operating loss year in the last 10 and an average "
                   f"return on capital of at least 10%. Not proven ({w_en}), so ")
        head_it = (f"2. Anno normale: per dimostrare di saper reinvestire servono nessun anno in perdita operativa negli ultimi "
                   f"10 e un rendimento medio del capitale di almeno il 10%. Non dimostrato ({w_it}), quindi ")
        if V.get("kind") == "margin":
            # 17/12: il ciclo si toglie dal margine, non dalla dimensione dell'azienda
            n5 = V["rev5_n"]
            en.append(head_en + f"the cycle is taken out of the margin: median owner cash margin of {V['years']} years "
                      f"{_p1(V['mg_med'])} × average revenue of the last {n5} years {_bn(V['rev5'])} = {_bn(b)}.")
            it.append(head_it + f"il ciclo si toglie dal margine: margine mediano della cassa del proprietario dei "
                      f"{V['years']} anni {_p1(V['mg_med'])} × ricavi medi degli ultimi {n5} anni {_bn(V['rev5'])} = {_bn(b)}.")
        else:
            en.append(head_en + f"the median of {V['years']} years (the whole cycle, good and bad years) = {_bn(b)}.")
            it.append(head_it + f"la mediana di {V['years']} anni (il ciclo intero, anni buoni e cattivi) = {_bn(b)}.")
    if g > 0:
        parts_en = " and ".join(x for x in ([f"revenue {_p1(V['g_rev'])}"] if np.isfinite(V["g_rev"]) else []) +
                                ([f"owner cash {_p1(V['g_oc'])}"] if np.isfinite(V["g_oc"]) else []))
        parts_it = " e ".join(x for x in ([f"ricavi {_p1(V['g_rev'])}"] if np.isfinite(V["g_rev"]) else []) +
                              ([f"cassa del proprietario {_p1(V['g_oc'])}"] if np.isfinite(V["g_oc"]) else []))
        cap = V["hist"] * GROWTH_SHARE > GROWTH_CAP
        en.append(f"3. Growth: the lower of {parts_en} a year over 10 years = {_p1(V['hist'])}; a third is "
                  f"{_p1(V['hist'] * GROWTH_SHARE)}" + (f", capped at {_p1(GROWTH_CAP)}" if cap else "") + f" → {_p1(g)}.")
        it.append(f"3. Crescita: la minore tra {parts_it} l'anno in 10 anni = {_p1(V['hist'])}; un terzo è "
                  f"{_p1(V['hist'] * GROWTH_SHARE)}" + (f", al massimo {_p1(GROWTH_CAP)}" if cap else "") + f" → {_p1(g)}.")
    elif V["proven"] and not V["earnings"]:
        # 17/12: crescita zero perche' la minore delle due e' negativa (o non misurabile): dire quale e perche'
        gr, go = V["g_rev"], V["g_oc"]
        parts_en = " and ".join(x for x in ([f"revenue {_pct(gr, 1)}"] if np.isfinite(gr) else []) +
                                ([f"owner cash {_pct(go, 1)}"] if np.isfinite(go) else []))
        parts_it = " e ".join(x for x in ([f"ricavi {_pct(gr, 1)}"] if np.isfinite(gr) else []) +
                              ([f"cassa del proprietario {_pct(go, 1)}"] if np.isfinite(go) else []))
        n_ = len(fl)
        f0, f1 = fl.index[0].year, fl.index[-1].year
        m0, m1 = float(fl.iloc[:3].median()), float(fl.iloc[-3:].median())
        oc_en = (f"owner cash went from {_bn(m0)} (median {f0}-{fl.index[2].year}) to {_bn(m1)} (median "
                 f"{fl.index[-3].year}-{f1})")
        oc_it = (f"la cassa del proprietario è passata da {_bn(m0)} (mediana {f0}-{fl.index[2].year}) a {_bn(m1)} (mediana "
                 f"{fl.index[-3].year}-{f1})")
        if not np.isfinite(V["hist"]):
            en.append("3. Growth: zero, no growth measurable (owner cash not positive at the start or the end).")
            it.append("3. Crescita: zero, nessuna crescita misurabile (cassa del proprietario non positiva all'inizio o alla fine).")
        elif np.isfinite(go) and go <= V["hist"] and (not np.isfinite(gr) or gr > 0):
            en.append(f"3. Growth: the lower of {parts_en} a year over {n_} years = {_pct(V['hist'], 1)}, so zero: {oc_en}. "
                      f"More revenue did not bring more cash to shareholders.")
            it.append(f"3. Crescita: la minore tra {parts_it} l'anno in {n_} anni = {_pct(V['hist'], 1)}, quindi zero: {oc_it}. "
                      f"Più ricavi non hanno portato più cassa ai soci.")
        else:
            en.append(f"3. Growth: the lower of {parts_en} a year over {n_} years = {_pct(V['hist'], 1)}, so zero: "
                      f"revenue has shrunk.")
            it.append(f"3. Crescita: la minore tra {parts_it} l'anno in {n_} anni = {_pct(V['hist'], 1)}, quindi zero: "
                      f"i ricavi sono scesi.")
    else:
        why_en = ("banks, insurers and utilities keep capital to grow, and that part of earnings is not cash for shareholders"
                  if V["earnings"] else "it has not proven it reinvests well, see step 2: we pay no growth")
        why_it = ("banche, assicurazioni e utility per crescere trattengono capitale, e quella parte degli utili non è cassa "
                  "per i soci" if V["earnings"] else "non ha dimostrato di saper reinvestire, vedi il punto 2: non paghiamo "
                  "crescita")
        en.append(f"3. Growth: zero ({why_en}).")
        it.append(f"3. Crescita: zero ({why_it}).")
    en.append(f"4. Rate: the 10-year Treasury yield, at least {_p1(MIN_RATE)} → {_p1(rate)}.")
    it.append(f"4. Tasso: il rendimento del Treasury a 10 anni, almeno {_p1(MIN_RATE)} → {_p1(rate)}.")
    pv = b * (1 + g) / (rate - g)
    w_en, w_it = ("those earnings", "quell'utile") if V["earnings"] else ("that cash", "quella cassa")
    if g > 0:
        en.append(f"5. Value of {w_en}, growing forever: {_bn(b)} × (1 + {_p1(g)}) / ({_p1(rate)} - {_p1(g)}) = {_bn(pv)}.")
        it.append(f"5. Valore di {w_it} che cresce per sempre: {_bn(b)} × (1 + {_p1(g)}) / ({_p1(rate)} - {_p1(g)}) = {_bn(pv)}.")
    else:
        en.append(f"5. Value of {w_en}, the same every year forever: {_bn(b)} / {_p1(rate)} = {_bn(pv)}.")
        it.append(f"5. Valore di {w_it}, uguale ogni anno per sempre: {_bn(b)} / {_p1(rate)} = {_bn(pv)}.")
    n6 = 6
    if not V["earnings"]:
        if V["net"] > 0:
            en.append(f"6. Minus net debt: debt {_bn(V['debt'])} - cash {_bn(V['cash'])} = {_bn(V['net'])} → {_bn(central)}.")
            it.append(f"6. Meno il debito netto: debito {_bn(V['debt'])} - cassa {_bn(V['cash'])} = {_bn(V['net'])} → {_bn(central)}.")
        else:
            en.append(f"6. Plus net cash: cash {_bn(V['cash'])} - debt {_bn(V['debt'])} = {_bn(-V['net'])} → {_bn(central)}.")
            it.append(f"6. Più la cassa netta: cassa {_bn(V['cash'])} - debito {_bn(V['debt'])} = {_bn(-V['net'])} → {_bn(central)}.")
        n6 = 7
    # 17/12: prima il confronto col prezzo (subito dal fair value totale), poi per azione con la soglia del 70%
    diff = mcap / central - 1
    en.append(f"{n6}. Against the price: market cap {_bn(mcap)} / fair value {_bn(central)} - 1 = {_pct(diff)}.")
    it.append(f"{n6}. Rispetto al prezzo: capitalizzazione {_bn(mcap)} / fair value {_bn(central)} - 1 = {_pct(diff)}.")
    if np.isfinite(sh_now) and sh_now > 0:
        vps = central / sh_now
        en.append(f"{n6 + 1}. A share: {_bn(central)} / {sh_now / 1e9:.2f}B shares = ${vps:.2f} (price ${mcap / sh_now:.2f}); "
                  f"cheap below ${vps:.2f} × 70% = ${vps * SAFETY:.2f}.")
        it.append(f"{n6 + 1}. Per azione: {_bn(central)} / {sh_now / 1e9:.2f} miliardi di azioni = ${vps:.2f} (prezzo "
                  f"${mcap / sh_now:.2f}); conveniente sotto ${vps:.2f} × 70% = ${vps * SAFETY:.2f}.")
    return "\n".join(en), "\n".join(it)


def evaluate(tk: str, d: pd.DataFrame, price: float, mcap: float, rate: float, px: pd.Series | None,
             audit: list, sector: str, rates=None, sub: str = "") -> dict | None:
    rates = rates or (lambda _: rate)
    ends = _fy_ends(d)                          # dal deposito completo: la versione piu' recente puo' venire da un 10-Q
    filed = _first_filed(d)                     # quando ogni esercizio e' diventato noto (criterio 7)
    d = _latest(d)
    A = _annual(d, ends)
    ni = A.get("ni")
    if ni is None or len(ni) < 3:
        return None
    fys = list(ni.index[-10:])
    I = _instant(d, fys)
    n = len(fys)
    last = fys[-1]
    fin = (sector == "Financials" and "oi" not in A) or any(x in str(sub) for x in BALANCE_SHEET)
    C, warn = [], []

    # 1 Consistent earnings
    nis = np.array([_g(A, "ni", f) for f in fys])
    lossy = [_loss_year(A, f, fin) for f in fys]           # sull'utile operativo (netto per banche e assicurazioni)
    losses = int(sum(lossy))
    rev = A.get("rev")
    cagr = np.nan
    if rev is not None:
        r = rev.reindex(fys).dropna()
        if len(r) >= 6 and r.iloc[-6] > 0 and r.iloc[-1] > 0:
            cagr = (r.iloc[-1] / r.iloc[-6]) ** (1 / 5) - 1
    ok = None if n < 5 else bool(losses == 0 and (not np.isfinite(cagr) or cagr >= 0))
    C.append(_crit(1, ok, (f"{losses} loss year{'' if losses == 1 else 's'} of {n}",
                           f"{losses} {'anno' if losses == 1 else 'anni'} in perdita su {n}"),
                   ("0 loss years, revenue not shrinking", "0 anni in perdita, ricavi non in calo"),
                   (f"revenue {_pct(cagr, 1)}/year over 5 years", f"ricavi {_pct(cagr, 1)}/anno sui 5 anni") if np.isfinite(cagr)
                   else ("revenue history too short", "storico dei ricavi troppo breve")))
    ly = [str(f.year) for f, x in zip(fys, lossy) if x]
    lab1 = (("No loss year in the last 10", "Nessun anno in perdita negli ultimi 10") if fin else
            ("No operating loss year in the last 10", "Nessun anno in perdita operativa negli ultimi 10"))
    if fin:
        k1 = _calc(("A loss year = net income below zero (banks and insurers are judged on net income).",
                    "Anno in perdita = utile netto sotto zero (banche e assicurazioni si giudicano sull'utile netto)."),
                   (f"Net income: {_yrs([(f.year, x) for f, x in zip(fys, nis)], _bn)}.",
                    f"Utile netto: {_yrs([(f.year, x) for f, x in zip(fys, nis)], _bn)}."),
                   (f"Loss years: {', '.join(ly)}.", f"Anni in perdita: {', '.join(ly)}.") if ly else None,
                   _ok(None if n < 5 else not ly, ("Needs none", "Non ne serve nessuno")))
    else:
        def _m1(f):
            oi_, rv_ = _g(A, "oi", f), _g(A, "rev", f)
            return oi_ / rv_ if np.isfinite(oi_) and np.isfinite(rv_) and rv_ > 0 else np.nan
        nly = [(f.year, x) for f, x, l in zip(fys, nis, lossy) if x < 0 and not l]
        k1 = _calc(("An operating loss year = operating income below zero by more than 1% of revenue.",
                    "Anno in perdita operativa = utile operativo sotto zero per più dell'1% dei ricavi."),
                   (f"Operating income as % of revenue: {_yrs([(f.year, _m1(f)) for f in fys], _p1)}.",
                    f"Utile operativo in % dei ricavi: {_yrs([(f.year, _m1(f)) for f in fys], _p1)}."),
                   ((f"Net loss in {', '.join(f'{y} ({_bn(x)})' for y, x in nly)} from items below operating income "
                     f"(investments, taxes, interest): not counted.",
                     f"Perdita netta nel {', '.join(f'{y} ({_bn(x)})' for y, x in nly)} per voci sotto l'utile operativo "
                     f"(partecipazioni, tasse, interessi): non conta.") if nly else None),
                   (f"Operating loss years: {', '.join(ly)}.", f"Anni in perdita operativa: {', '.join(ly)}.") if ly else None,
                   _ok(None if n < 5 else not ly, ("No year below -1%", "Nessun anno sotto -1%")))
    k2 = None
    if np.isfinite(cagr):
        rr = rev.reindex(fys).dropna()
        y0, y1 = rr.index[-6].year, rr.index[-1].year
        k2 = _calc((f"Average yearly revenue growth = (revenue {y1} / revenue {y0})^(1/5) - 1; the years in between do not count.",
                    f"Crescita media annua dei ricavi = (ricavi {y1} / ricavi {y0})^(1/5) - 1; gli anni in mezzo non contano."),
                   (f"({_bn(rr.iloc[-1])} / {_bn(rr.iloc[-6])})^(1/5) - 1 = {_pct(cagr, 1)} a year.",
                    f"({_bn(rr.iloc[-1])} / {_bn(rr.iloc[-6])})^(1/5) - 1 = {_pct(cagr, 1)} l'anno."),
                   _ok((cagr >= 0) if n >= 5 else None, ("Needs 0% or more", "Serve 0% o più")))
    _with(C[-1], [
        _req(lab1,
             (f"none in {n} years", f"nessuno in {n} anni") if not ly else
             (f"{len(ly)} loss year{'s' if len(ly) > 1 else ''}: {', '.join(ly)}",
              f"{len(ly)} {'anni' if len(ly) > 1 else 'anno'} in perdita: {', '.join(ly)}"),
             None if n < 5 else not ly, k1),
        _req(("Revenue not shrinking over 5 years", "Ricavi non in calo sui 5 anni"),
             (f"{_pct(cagr, 1)} a year", f"{_pct(cagr, 1)} l'anno") if np.isfinite(cagr) else ("history too short", "storico troppo breve"),
             (cagr >= 0) if np.isfinite(cagr) and n >= 5 else None, k2)])

    # 2 Durable advantage: rendimento operativo sul capitale tangibile
    rot, rot_f, rot_p, rot_av = [], [], None, None
    for f in fys:
        oi, a_, ca, gw, it, lc = (_g(A, "oi", f), _g(I, "assets", f), _g(I, "cash", f, 0), _g(I, "gw", f, 0),
                                  _g(I, "intang", f, 0), _g(I, "lc", f, 0))
        if np.isfinite(oi) and np.isfinite(a_):
            cap = a_ - ca - gw - it - lc
            rot.append(oi / cap if cap > 0 else (1.0 if oi > 0 else -1.0))
            rot_f.append(f.year)
            rot_p = (f.year, oi, a_, ca, gw, it, lc, cap)
    if fin or len(rot) < 5:
        C.append(_crit(2, None, "-", ("operating return on tangible capital: 10-year average >= 12%, no year below 0",
                                      "rendimento operativo sul capitale tangibile: media dei 10 anni >= 12%, nessun anno sotto 0"),
                       ("not measured for banks and insurers (lending and premiums, not operating capital)", "non misurato per banche e assicurazioni (prestiti e premi, non capitale operativo)") if fin else ("fewer than 5 years of data", "meno di 5 anni di dati")))
    else:
        av, wr = float(np.mean(np.clip(rot, -1, 1))), float(min(rot))
        rot_av = av
        C.append(_crit(2, bool(av >= 0.12 and wr >= 0), (f"{_pct(av)} average, worst {_pct(wr)}", f"{_pct(av)} di media, peggiore {_pct(wr)}"),
                       ("10-year average >= 12%, no year below 0", "media dei 10 anni >= 12%, nessun anno sotto 0"),
                       (f"{len(rot)} years; tangible capital = assets - cash - goodwill - intangibles - current liabilities",
                        f"{len(rot)} anni; capitale tangibile = attivo - cassa - avviamento - immateriali - passività correnti")))
        wy = rot_f[int(np.argmin(rot))]
        yy = _yrs(list(zip(rot_f, rot)), _pct)
        y_, oi_, a_, ca_, gw_, it_, lc_, cap_ = rot_p
        lp = (f"{y_}: {_bn(oi_)} / ({_bn(a_)} - {_bn(ca_)} - {_bn(gw_)} - {_bn(it_)} - {_bn(lc_)}) = {_bn(oi_)} / {_bn(cap_)} = "
              f"{_pct(oi_ / cap_) if cap_ > 0 else 'n/a'}.")
        k2a = _calc(("Return on tangible capital = operating income / (assets - cash - goodwill - intangibles - current liabilities): "
                     "the capital the business really needs to work.",
                     "Rendimento sul capitale tangibile = utile operativo / (attivo - cassa - avviamento - immateriali - passività "
                     "correnti): il capitale che serve davvero all'azienda per lavorare."),
                    (lp, lp), (f"By year: {yy}.", f"Per anno: {yy}."),
                    (f"Average of {len(rot)} years = {_pct(av)}.", f"Media di {len(rot)} anni = {_pct(av)}."),
                    _ok(av >= 0.12, ("Needs at least 12%", "Serve almeno 12%")))
        k2b = _calc((f"By year: {yy}.", f"Per anno: {yy}."), (f"Lowest: {wy} {_pct(wr)}.", f"Il più basso: {wy} {_pct(wr)}."),
                    _ok(wr >= 0, ("Needs 0% or more every year", "Serve 0% o più ogni anno")))
        _with(C[-1], [
            _req(("10-year average return on tangible capital at least 12%", "Rendimento medio sul capitale tangibile dei 10 anni almeno 12%"),
                 _pct(av), av >= 0.12, k2a),
            _req(("No year below zero", "Nessun anno sotto zero"),
                 (f"worst {_pct(wr)} ({wy})", f"peggiore {_pct(wr)} ({wy})"), wr >= 0, k2b)])

    # 3 Return on capital
    roc, roc_f, roc_p = [], [], None
    for f in fys:
        e_, dbt, x = _g(I, "eq", f), _cap_debt(I, f, fin), _g(A, "ni", f)
        if np.isfinite(e_) and e_ + dbt > 0 and np.isfinite(x):
            roc.append(x / (e_ + dbt))
            roc_f.append(f.year)
            roc_p = (f.year, x, e_, dbt)
    # anni con i numeri ma capitale (patrimonio + debito) non positivo: il rapporto non ha senso e l'anno si scarta;
    # va detto, non "mancano i dati" (YUM aveva 10 anni ma patrimonio negativo e debito letto a zero)
    neg = sum(1 for f in fys if np.isfinite(_g(I, "eq", f)) and np.isfinite(_g(A, "ni", f))
              and _g(I, "eq", f) + _cap_debt(I, f, fin) <= 0)
    if len(roc) < 5:
        why = ((f"capital (equity + long-term debt) not positive in {neg} of {len(fys)} years",
                f"capitale (patrimonio + debito a lungo termine) non positivo in {neg} anni su {len(fys)}") if neg
               else ("fewer than 5 years of data", "meno di 5 anni di dati"))
        C.append(_crit(3, None, "-", ("10-year average >= 10%", "media dei 10 anni >= 10%"), why))
    else:
        av = float(np.mean(roc))
        C.append(_crit(3, bool(av >= 0.10), (f"{_pct(av)} average", f"{_pct(av)} di media"),
                       (("net income / equity, 10-year average >= 10%", "utile netto / patrimonio, media dei 10 anni >= 10%") if fin else
                        ("net income / (equity + long-term debt), 10-year average >= 10%",
                         "utile netto / (patrimonio + debito a lungo termine), media dei 10 anni >= 10%")),
                       (f"last year {_pct(roc[-1])}, {len(roc)} years", f"ultimo anno {_pct(roc[-1])}, {len(roc)} anni")))
        y_, ni_, eq_, ltd_ = roc_p
        yy = _yrs(list(zip(roc_f, roc)), _pct)
        if fin:
            lp = f"{y_}: {_bn(ni_)} / {_bn(eq_)} = {_pct(ni_ / eq_)}."
            k3h = ("Return on capital = net income / equity. For banks and insurers the bonds are funding to lend out, like "
                   "deposits, not capital invested: only the equity counts.",
                   "Rendimento del capitale = utile netto / patrimonio. Per banche e assicurazioni le obbligazioni sono raccolta "
                   "da prestare, come i depositi, non capitale investito: conta solo il patrimonio.")
        else:
            lp = f"{y_}: {_bn(ni_)} / ({_bn(eq_)} + {_bn(ltd_)}) = {_pct(ni_ / (eq_ + ltd_))}."
            k3h = ("Return on capital = net income / (equity + long-term debt): what it earns on all the money invested in it.",
                   "Rendimento del capitale = utile netto / (patrimonio + debito a lungo termine): quanto guadagna su tutto il "
                   "denaro investito.")
        k3 = _calc(k3h,
                   (lp, lp), (f"By year: {yy}.", f"Per anno: {yy}."),
                   (f"Average of {len(roc)} years = {_pct(av)}.", f"Media di {len(roc)} anni = {_pct(av)}."),
                   _ok(av >= 0.10, ("Needs at least 10%", "Serve almeno 10%")))
        _with(C[-1], [_req(("10-year average return on capital at least 10%", "Rendimento medio del capitale dei 10 anni almeno 10%"),
                           (f"{_pct(av)} (last year {_pct(roc[-1])})", f"{_pct(av)} (ultimo anno {_pct(roc[-1])})"),
                           av >= 0.10, k3)])

    # 4 Real cash
    f5 = fys[-5:]
    FCF4 = ("free cash flow positive in at least 4 of the last 5 years", "flusso di cassa libero positivo in almeno 4 degli ultimi 5 anni")
    fcf = np.array([_g(A, "cfo", f) - _g(A, "capex", f, 0) for f in f5])
    ni5 = np.array([_g(A, "ni", f) for f in f5])
    if fin:
        C.append(_crit(4, None, "-", FCF4,
                       ("not measured: the cash flow of banks and insurers moves with loans, deposits and premiums",
                        "non misurato: la cassa di banche e assicurazioni si muove con prestiti, depositi e premi")))
    elif np.isfinite(fcf).sum() < 4:
        C.append(_crit(4, None, "-", FCF4, ("no cash-flow data", "nessun dato sui flussi di cassa")))
    else:
        # solo il segno: la cassa sotto l'utile e' gia' un segnale del criterio 8 (non contarla due volte)
        pos = int((fcf[np.isfinite(fcf)] > 0).sum())
        conv = np.nansum(fcf) / np.nansum(ni5) if np.nansum(ni5) > 0 else np.nan
        C.append(_crit(4, bool(pos >= 4), (f"positive {pos} of {len(f5)} years", f"positivo {pos} anni su {len(f5)}"),
                       ("positive in at least 4 of the last 5 years", "positivo in almeno 4 degli ultimi 5 anni"),
                       (f"5-year free cash flow = {conv * 100:.0f}% of earnings", f"cassa libera dei 5 anni = {conv * 100:.0f}% degli utili")
                       if np.isfinite(conv) else ("earnings not positive over 5 years", "utili non positivi sui 5 anni")))
        ny = [str(f.year) for f, x in zip(f5, fcf) if np.isfinite(x) and x <= 0]
        yl = [(f"{f.year}: {_bn(_g(A, 'cfo', f))} - {_bn(_g(A, 'capex', f, 0))} = {_bn(x)}",) * 2 if np.isfinite(x) else
              (f"{f.year}: n/a", f"{f.year}: n/d") for f, x in zip(f5, fcf)]
        k4 = _calc(("Free cash flow = operating cash flow - investment (capital expenditure): the cash left after the "
                    "investment needed to keep and grow the business.",
                    "Flusso di cassa libero = flusso operativo - investimenti: la cassa che resta dopo gli investimenti che "
                    "servono a mantenere e far crescere l'azienda."),
                   *yl, (f"Positive in {pos} of {len(f5)} year{'s' if len(f5) != 1 else ''}.", f"Positivo in {_anni(pos)} su {len(f5)}."),
                   _ok(pos >= 4, ("Needs at least 4", "Ne servono almeno 4")))
        _with(C[-1], [_req(("Free cash flow positive in at least 4 of the last 5 years", "Flusso di cassa libero positivo in almeno 4 degli ultimi 5 anni"),
                           (f"{pos} of {len(f5)}" + (f" (negative: {', '.join(ny)})" if ny else ""),
                            f"{pos} su {len(f5)}" + (f" (negativo: {', '.join(ny)})" if ny else "")), pos >= 4, k4)])

    # 5 Margins that hold: l'ultimo anno contro la mediana a 10 anni E contro i 3 anni migliori (un margine crollato
    # dal picco non "tiene" anche se resta vicino a una mediana bassa: TSLA 4.6% con mediana 5.5% ma 12.4% nel 2021-23)
    mgf = [f for f in fys if np.isfinite(_g(A, "oi", f)) and _g(A, "rev", f) > 0]
    mg = [_g(A, "oi", f) / _g(A, "rev", f) for f in mgf]
    if fin or len(mg) < 5:
        C.append(_crit(5, None, "-", ("last-year operating margin >= 80% of its 10-year median and >= 70% of its best 3 years",
                                      "margine operativo dell'ultimo anno >= 80% della mediana dei 10 anni e >= 70% dei 3 anni migliori"),
                       ("not measured for banks and insurers (lending and premiums, not operating capital)", "non misurato per banche e assicurazioni (prestiti e premi, non capitale operativo)") if fin else ("fewer than 5 years of data", "meno di 5 anni di dati")))
    else:
        med, lm = float(np.median(mg)), mg[-1]
        i3 = max(range(len(mg) - 2), key=lambda i: float(np.median(mg[i:i + 3])))
        best3 = float(np.median(mg[i3:i3 + 3]))
        y3 = f"{mgf[i3].year}-{mgf[i3 + 2].year}"
        ok_med = lm >= 0.8 * med if med > 0 else lm >= med
        ok_pk = lm >= 0.7 * best3 if best3 > 0 else True
        C.append(_crit(5, bool(ok_med and ok_pk), (f"{lm * 100:.1f}% last year", f"{lm * 100:.1f}% l'ultimo anno"),
                       ("at least 80% of the 10-year median and 70% of the best 3 years",
                        "almeno l'80% della mediana dei 10 anni e il 70% dei 3 anni migliori"),
                       (f"10-year median {med * 100:.1f}%, best 3 years {best3 * 100:.1f}%",
                        f"mediana dei 10 anni {med * 100:.1f}%, 3 anni migliori {best3 * 100:.1f}%")))
        # valore = confronto con la soglia, la soglia spiegata tra parentesi; il calcolo coi numeri nel tooltip (17/12)
        t_med = 0.8 * med if med > 0 else med
        sg = lambda ok: ">" if ok else "<"
        y_last, nm = mgf[-1].year, len(mg)
        yy = _yrs([(f.year, m) for f, m in zip(mgf, mg)], _p1)
        defm = ("Operating margin = operating income / revenue.", "Margine operativo = utile operativo / ricavi.")
        r5 = [_req(("Last-year operating margin at least 80% of the 10-year median", "Margine operativo dell'ultimo anno almeno all'80% della mediana dei 10 anni"),
                   (f"{_p1(lm)} {sg(ok_med)} {_p1(t_med)} ({'80% of the median' if med > 0 else 'median'})",
                    f"{_p1(lm)} {sg(ok_med)} {_p1(t_med)} ({'80% della mediana' if med > 0 else 'mediana'})"), ok_med,
                   _calc(defm, (f"By year: {yy}.", f"Per anno: {yy}."),
                         (f"Median of {nm} years = {_p1(med)}" + (f"; 80% of it = {_p1(t_med)}." if med > 0 else "."),
                          f"Mediana di {nm} anni = {_p1(med)}" + (f"; l'80% = {_p1(t_med)}." if med > 0 else ".")),
                         (f"{y_last}: {_p1(lm)} {sg(ok_med)} {_p1(t_med)}.", f"{y_last}: {_p1(lm)} {sg(ok_med)} {_p1(t_med)}."),
                         _ok(ok_med, ("Needs at least 80% of the median", "Serve almeno l'80% della mediana"))))]
        if best3 > 0:
            t_pk = 0.7 * best3
            b3 = ", ".join(_p1(m) for m in mg[i3:i3 + 3])
            r5.append(_req(("Last-year operating margin at least 70% of the best 3 years", "Margine operativo dell'ultimo anno almeno al 70% dei 3 anni migliori"),
                           (f"{_p1(lm)} {sg(ok_pk)} {_p1(t_pk)} (70% of the best 3 years)",
                            f"{_p1(lm)} {sg(ok_pk)} {_p1(t_pk)} (70% dei 3 anni migliori)"), ok_pk,
                           _calc(defm, (f"By year: {yy}.", f"Per anno: {yy}."),
                                 (f"Best 3 consecutive years: {y3} ({b3}), median {_p1(best3)}; 70% of it = {_p1(t_pk)}.",
                                  f"I 3 anni consecutivi migliori: {y3} ({b3}), mediana {_p1(best3)}; il 70% = {_p1(t_pk)}."),
                                 (f"{y_last}: {_p1(lm)} {sg(ok_pk)} {_p1(t_pk)}.", f"{y_last}: {_p1(lm)} {sg(ok_pk)} {_p1(t_pk)}."),
                                 _ok(ok_pk, ("Needs at least 70% of the best 3 years", "Serve almeno il 70% dei 3 anni migliori")))))
        else:
            r5.append(_req(("Last-year operating margin at least 70% of the best 3 years", "Margine operativo dell'ultimo anno almeno al 70% dei 3 anni migliori"),
                           (f"{_p1(lm)} (best 3 years at a loss: not needed)", f"{_p1(lm)} (3 anni migliori in perdita: non serve)"), True))
        _with(C[-1], r5)

    # 6 Retained earnings (valore creato per dollaro trattenuto) sugli esercizi coperti dai prezzi
    c6 = None
    PER1 = (">= $1 of market value per $1 retained", ">= $1 di valore di mercato per $1 trattenuto")
    caps = market_caps(A, px, mcap)
    fy_in = [f for f in fys if f in caps]
    if len(fy_in) >= 3:
        f0 = fy_in[0]
        # trattenuto = utile - dividendi - riacquisti; le azioni emesse nel periodo valutate al prezzo di partenza non
        # sono valore creato (capitale nuovo): la capitalizzazione di partenza si alza della crescita delle azioni
        # (senza gli split), mai si abbassa
        grow = 1.0
        sh_ok = [f for f in fys if f >= f0 and np.isfinite(_g(A, "sh", f))]
        for a, b in zip(sh_ok, sh_ok[1:]):
            x0, x1 = _g(A, "sh", a), _g(A, "sh", b)
            if x0 > 0 and x1 > 0 and SPLIT[0] < np.log(x1 / x0) < SPLIT[1]:
                grow *= x1 / x0
        earned = sum(_g(A, "ni", f, 0) for f in fy_in[1:])
        retained = sum(_g(A, "ni", f, 0) - _g(A, "div", f, 0) - _g(A, "rep", f, 0) for f in fy_in[1:])
        created = mcap - caps[f0][1] * max(grow, 1.0)
        span = f"fiscal {fy_in[1].year}-{last.year}"
        span_it = f"esercizi {fy_in[1].year}-{last.year}"
        if earned > 0 and retained < 0.10 * earned:
            c6 = _crit(6, None, "-", PER1,
                       (f"{span}: kept only {max(retained, 0) / earned * 100:.0f}% of earnings "
                        f"(the rest paid out as dividends and buybacks): too little retained to judge",
                        f"{span_it}: trattenuto solo il {max(retained, 0) / earned * 100:.0f}% degli utili "
                        f"(il resto distribuito come dividendi e riacquisti): troppo poco per giudicare"))
        elif retained > 0:
            per = created / retained
            c6 = _crit(6, bool(per >= 1), (f"${per:.2f} per $1 retained", f"${per:.2f} per $1 trattenuto"), PER1,
                       (f"{span}: retained ${retained / 1e9:.1f}B (earnings - dividends - buybacks), market value "
                        f"{'+' if created >= 0 else '-'}${abs(created) / 1e9:.1f}B since fiscal {f0.year} "
                        f"(new shares not counted; mostly price: read with momentum)",
                        f"{span_it}: trattenuti ${retained / 1e9:.1f}B (utili - dividendi - riacquisti), valore di mercato "
                        f"{'+' if created >= 0 else '-'}${abs(created) / 1e9:.1f}B dall'esercizio {f0.year} "
                        f"(nuove azioni escluse; soprattutto prezzo: da leggere col momentum)"))
            # valore con la divisione tra parentesi, il calcolo coi numeri nel tooltip (17/12)
            base, divs = caps[f0][1] * max(grow, 1.0), sum(_g(A, "div", f, 0) for f in fy_in[1:])
            reps = sum(_g(A, "rep", f, 0) for f in fy_in[1:])
            sgn = "-" if per < 0 else ""
            nsh = (f" The {f0.year} value is adjusted (+{(grow - 1) * 100:.0f}%) for the shares issued since: new capital, "
                   f"not value created." if grow > 1.005 else "")
            nsh_it = (f" Quella del {f0.year} è corretta (+{(grow - 1) * 100:.0f}%) per le azioni emesse dopo: capitale "
                      f"nuovo, non valore creato." if grow > 1.005 else "")
            _with(c6, [_req(("At least $1 of market value created per $1 retained", "Almeno $1 di valore di mercato creato per $1 trattenuto"),
                            (f"{sgn}${abs(per):.2f} ({_bn(created)} / {_bn(retained)})",
                             f"{sgn}${abs(per):.2f} ({_bn(created)} creati / {_bn(retained)} trattenuti)"), per >= 1,
                            _calc((f"Market value created = market cap today - market cap at the end of fiscal {f0.year}.",
                                   f"Valore di mercato creato = capitalizzazione di oggi - capitalizzazione a fine esercizio {f0.year}."),
                                  (f"{_bn(mcap)} - {_bn(base)} = {_bn(created)}.", f"{_bn(mcap)} - {_bn(base)} = {_bn(created)}."),
                                  (nsh.strip(), nsh_it.strip()) if nsh else None,
                                  (f"Retained = earnings - dividends - buybacks, {span}.", f"Trattenuti = utili - dividendi - riacquisti, {span_it}."),
                                  (f"{_bn(earned)} - {_bn(divs)} - {_bn(reps)} = {_bn(retained)}.", f"{_bn(earned)} - {_bn(divs)} - {_bn(reps)} = {_bn(retained)}."),
                                  (f"{_bn(created)} / {_bn(retained)} = {sgn}${abs(per):.2f} per $1 retained. It moves mostly with the price: read it with momentum.",
                                   f"{_bn(created)} / {_bn(retained)} = {sgn}${abs(per):.2f} per $1 trattenuto. Si muove soprattutto col prezzo: da leggere insieme al momentum."),
                                  _ok(per >= 1, ("Needs at least $1", "Serve almeno $1"))))])
        else:
            c6 = _crit(6, None, "-", PER1, ("no earnings retained in the period", "nessun utile trattenuto nel periodo"))
    C.append(c6 or _crit(6, None, "-", PER1, ("not enough price history", "storico dei prezzi insufficiente")))

    # valore di oggi (serve al 7 e al 10): vedi value()
    ebased = fin or sector in NI_VALUED
    V = value(A, I, fys, rate, ebased, fin)
    central = V["central"] if V else np.nan

    # 7 Use of cash: azioni in circolazione
    sh = A.get("sh")
    shs = sh.reindex(fys).dropna() if sh is not None else pd.Series(dtype=float)
    # crescita annua sugli ultimi 5 anni dagli scarti anno su anno; un salto da split non rettificato nei bilanci
    # vecchi (NVDA, ORLY) si salta
    yoy = np.log((shs / shs.shift(1)).iloc[-5:].dropna()) if len(shs) >= 4 else pd.Series(dtype=float)
    yoy = yoy[(yoy > SPLIT[0]) & (yoy < SPLIT[1]) & np.isfinite(yoy)]
    g = float(np.exp(yoy.mean()) - 1) if len(yoy) >= 3 else np.nan
    det = []      # (17/12 tolta la riga "riacquisti + dividendi / compensi in azioni sulla cassa libera": non decideva niente)
    if not np.isfinite(g):
        C.append(_crit(7, None, "-", ("shares outstanding flat or falling", "azioni in circolazione ferme o in calo"),
                       ("share count not comparable (split?)", "numero di azioni non confrontabile (frazionamento?)")))
    else:
        ok = True if g <= 0.0 else (False if g > 0.02 else None)
        val, val_it = f"shares {_pct(g, 1)}/year", f"azioni {_pct(g, 1)}/anno"
        # riacquisti contro il valore di ALLORA (non il prezzo di oggi, che il management non ha pagato), se pesano:
        # almeno meta' della spesa entro +20% del valore = si', altrimenti senza esito. Mai "no": il valore di allora,
        # con la crescita al massimo 3.5%, non tiene il passo di chi cresce molto (NVDA: tutti i riacquisti "sopra")
        bb = buybacks_vs_value(A, I, px, mcap, rates, ebased, d, filed, fin)
        spent = sum(x[1] for x in bb)
        earned5 = sum(max(_g(A, "ni", f, 0), 0) for f in f5)
        if ok and bb and earned5 > 0 and spent >= 0.05 * earned5:
            fair = sum(x[1] for x in bb if x[3] > 0 and x[2] <= BUYBACK_BAND * x[3]) / spent
            ok = True if fair >= 0.5 else None
            yrs = f"{bb[0][0].year}-{bb[-1][0].year}" if len(bb) > 1 else f"{bb[0][0].year}"
            prem = [x[2] / x[3] - 1 for x in bb if x[3] > 0]
            val += f", {fair * 100:.0f}% of buybacks at fair prices"
            val_it += f", {fair * 100:.0f}% dei riacquisti a prezzi giusti"
            det.insert(0, (f"buybacks {yrs}: ${spent / 1e9:.1f}B, {fair * 100:.0f}% spent with the market cap at most "
                           f"{(BUYBACK_BAND - 1) * 100:.0f}% above the value estimated at the time"
                           + (f" (paid {_pct(float(np.median(prem)))} vs value, median quarter)" if prem else ""),
                           f"riacquisti {yrs}: ${spent / 1e9:.1f}B, {fair * 100:.0f}% spesi con la capitalizzazione al massimo "
                           f"{(BUYBACK_BAND - 1) * 100:.0f}% sopra il valore stimato allora"
                           + (f" (pagati {_pct(float(np.median(prem)))} rispetto al valore, trimestre mediano)" if prem else "")))
        raw = (shs / shs.shift(1)).iloc[-5:].dropna()
        ch = [(f.year, x - 1) for f, x in raw.items()]
        skipped = len(raw) > len(yoy)
        s6 = shs.iloc[-6:]
        k7a = _calc(("Diluted average shares outstanding, by year.", "Azioni medie diluite in circolazione, per anno."),
                    (_yrs([(f.year, x) for f, x in s6.items()], _shn), _yrs([(f.year, x) for f, x in s6.items()], _shn)),
                    (f"Change per year: {_yrs(ch, lambda v: _pct(v, 1))}.", f"Variazione annua: {_yrs(ch, lambda v: _pct(v, 1))}."),
                    ("A jump from a split not adjusted in old reports is skipped.",
                     "Un salto da frazionamento non rettificato nei bilanci vecchi non si conta.") if skipped else None,
                    (f"Average = {_pct(g, 1)} a year.", f"Media = {_pct(g, 1)} l'anno."),
                    ("Falling or flat = passes; up to +2% a year = no verdict; above +2% = fails.",
                     "In calo o ferme = passa; fino a +2% l'anno = nessun giudizio; oltre +2% = non passa."),
                    _ok(True if g <= 0 else (False if g > 0.02 else None)))
        r7 = [_req(("Shares flat or falling (up to +2% a year: no verdict)", "Azioni ferme o in calo (fino a +2% l'anno: nessun giudizio)"),
                   (f"{_pct(g, 1)} a year", f"{_pct(g, 1)} l'anno"), True if g <= 0 else (False if g > 0.02 else None), k7a)]
        if g <= 0 and bb and earned5 > 0 and spent >= 0.05 * earned5:
            fair_amt = fair * spent
            k7b = _calc(("Each quarter's buybacks against the value we would have estimated then (only the reports already "
                         "filed, the rate of that time): fair = market cap at most 20% above that value.",
                         "I riacquisti di ogni trimestre contro il valore che avremmo stimato allora (solo i bilanci già "
                         "depositati, il tasso di allora): giusti = capitalizzazione al massimo il 20% sopra quel valore."),
                        (f"Buybacks {yrs}: {_bn(spent)} in {len(bb)} quarters.", f"Riacquisti {yrs}: {_bn(spent)} in {len(bb)} trimestri."),
                        (f"At fair prices: {_bn(fair_amt)} / {_bn(spent)} = {fair * 100:.0f}%.",
                         f"A prezzi giusti: {_bn(fair_amt)} / {_bn(spent)} = {fair * 100:.0f}%."),
                        (f"Median quarter: paid {_pct(float(np.median(prem)))} vs value.",
                         f"Trimestre mediano: pagati {_pct(float(np.median(prem)))} rispetto al valore.") if prem else None,
                        ("At least half = passes; less = no verdict (never fails: a value growing at most 3.5% cannot keep up "
                         "with fast growers).", "Almeno metà = passa; meno = nessun giudizio (mai non passa: un valore che "
                         "cresce al massimo del 3.5% non tiene il passo di chi cresce molto)."),
                        _ok(True if fair >= 0.5 else None))
            r7.append(_req(("At least half of buybacks at fair prices (value at the time)", "Almeno metà dei riacquisti a prezzi giusti (valore di allora)"),
                           (f"{fair * 100:.0f}% ({_bn(fair_amt)} of {_bn(spent)})", f"{fair * 100:.0f}% ({_bn(fair_amt)} su {_bn(spent)})"),
                           True if fair >= 0.5 else None, k7b))
        C.append(_crit(7, ok, (val, val_it),
                       ("shares above +2%/year = no; buybacks at least half at fair prices (value at the time) = yes",
                        "azioni oltre +2%/anno = no; riacquisti almeno per metà a prezzi giusti (valore di allora) = sì"),
                       _join(det)))
        _with(C[-1], r7)          # 17/12: il dettaglio dei riacquisti e' nel calcolo del requisito, niente nota
        if g > 0.02:
            warn.append((f"Dilution: shares {_pct(g, 1)} a year", f"Diluizione: azioni {_pct(g, 1)} l'anno"))

    # 8 Clean accounts
    flags = []
    # ristrutturazioni e svalutazioni contano se ricorrenti (3 anni su 5) E rilevanti: oltre il 5% dell'utile operativo
    # (o dell'utile netto per banche e assicurazioni; l'1% dei ricavi se l'utile non e' positivo). Prima bastava un
    # importo qualsiasi: 195 bandiere su 261, KO bocciata per spese minime
    def _material(f):
        x = _g(A, "restr", f, 0) + _g(A, "impair", f, 0)
        ref = _g(A, "ni" if fin else "oi", f)
        lim = 0.05 * ref if np.isfinite(ref) and ref > 0 else 0.01 * _g(A, "rev", f, np.inf)
        return x > 0 and x > lim
    oneoff = sum(1 for f in f5 if _material(f))
    refn = ("net income", "utile netto") if fin else ("operating income", "utile operativo")
    def _oo(f, k):
        x = _g(A, "restr", f, 0) + _g(A, "impair", f, 0)
        ref = _g(A, "ni" if fin else "oi", f)
        pc = f" ({x / ref * 100:.0f}%)" if np.isfinite(ref) and ref > 0 and x > 0 else ""
        return f"{f.year} {_bn(x)}{pc}" + (" *" if _material(f) else "")
    k8a = _calc((f"Restructuring + write-downs each year, and their weight on {refn[0]}; material (*) = above 5% "
                 f"(1% of revenue if {refn[0]} is not positive).",
                 f"Ristrutturazioni + svalutazioni di ogni anno e il loro peso sull'{refn[1]}; rilevanti (*) = oltre il 5% "
                 f"(l'1% dei ricavi se l'{refn[1]} non è positivo)."),
                (" · ".join(_oo(f, 0) for f in f5) + ".",) * 2,
                (f"Material in {oneoff} of 5 years.", f"Rilevanti in {_anni(oneoff)} su 5."),
                _ok(oneoff < 3, ("Needs fewer than 3", "Ne servono meno di 3")))
    r8 = [_req(("Restructuring or write-downs above 5% of operating income in fewer than 3 of the last 5 years",
                "Ristrutturazioni o svalutazioni oltre il 5% dell'utile operativo in meno di 3 degli ultimi 5 anni"),
               (f"{oneoff} of 5", f"{oneoff} su 5"), oneoff < 3, k8a)]
    if oneoff >= 3:
        flags.append((f"restructuring or write-downs above 5% of operating income in {oneoff} of the last 5 years",
                      f"ristrutturazioni o svalutazioni oltre il 5% dell'utile operativo in {oneoff} degli ultimi 5 anni"))
    if len(fys) >= 4 and rev is not None:
        f3 = fys[-4]
        r1, r0 = _g(A, "rev", last), _g(A, "rev", f3)
        for k, lab, lab_it in (("ar", "receivables", "crediti"), ("inv", "inventory", "magazzino")):
            x1, x0 = _g(I, k, last), _g(I, k, f3)
            # peso sui ricavi salito oltre il 25% (giorni di incasso/scorta): la differenza in punti puniva chi cresce
            # in fretta (AAPL: crediti dal 7.7% al 9.2% dei ricavi, +19%, non e' un segnale)
            if all(np.isfinite([x1, x0, r1, r0])) and x0 > 0 and r0 > 0:
                bad = x1 / r1 > 0.05 and (x1 / r1) / (x0 / r0) > 1.25
                kk = _calc((f"{lab.capitalize()} / revenue, now and 3 years ago: a rising share can mean sales booked before "
                            f"the cash comes in, or goods that do not sell.",
                            f"{lab_it.capitalize()} / ricavi, oggi e 3 anni fa: un peso che sale può voler dire vendite registrate "
                            f"prima di incassare, o merce che non si vende."),
                           (f"{f3.year}: {_bn(x0)} / {_bn(r0)} = {x0 / r0 * 100:.1f}%.", f"{f3.year}: {_bn(x0)} / {_bn(r0)} = {x0 / r0 * 100:.1f}%."),
                           (f"{last.year}: {_bn(x1)} / {_bn(r1)} = {x1 / r1 * 100:.1f}%.", f"{last.year}: {_bn(x1)} / {_bn(r1)} = {x1 / r1 * 100:.1f}%."),
                           (f"Change: {_pct((x1 / r1) / (x0 / r0) - 1)}.", f"Variazione: {_pct((x1 / r1) / (x0 / r0) - 1)}."),
                           ("Fails only if up more than 25% and above 5% of revenue.",
                            "Non passa solo se sale oltre il 25% ed è sopra il 5% dei ricavi."),
                           _ok(not bad))
                r8.append(_req((f"{lab.capitalize()} not up more than 25% as a share of revenue in 3 years",
                                f"{lab_it.capitalize()} non {'salito' if k == 'inv' else 'saliti'} oltre il 25% in rapporto ai ricavi in 3 anni"),
                               (f"{x0 / r0 * 100:.0f}% → {x1 / r1 * 100:.0f}% of revenue", f"{x0 / r0 * 100:.0f}% → {x1 / r1 * 100:.0f}% dei ricavi"), not bad, kk))
            if all(np.isfinite([x1, x0, r1, r0])) and x0 > 0 and r0 > 0 and x1 / r1 > 0.05 and (x1 / r1) / (x0 / r0) > 1.25:
                flags.append((f"{lab} from {x0 / r0 * 100:.0f}% to {x1 / r1 * 100:.0f}% of revenue in 3 years",
                              f"{lab_it} dal {x0 / r0 * 100:.0f}% al {x1 / r1 * 100:.0f}% dei ricavi in 3 anni"))
    acc = sum(1 for f in f5 if np.isfinite(_g(A, "ni", f)) and np.isfinite(_g(A, "cfo", f)) and _g(A, "ni", f) > _g(A, "cfo", f))
    if not fin:
        ec = [(f"{f.year}: net income {_bn(_g(A, 'ni', f))}, operating cash {_bn(_g(A, 'cfo', f))}"
               + (" *" if _g(A, 'ni', f) > _g(A, 'cfo', f) else ""),
               f"{f.year}: utile netto {_bn(_g(A, 'ni', f))}, cassa operativa {_bn(_g(A, 'cfo', f))}"
               + (" *" if _g(A, 'ni', f) > _g(A, 'cfo', f) else ""))
              for f in f5 if np.isfinite(_g(A, "ni", f)) and np.isfinite(_g(A, "cfo", f))]
        k8c = _calc(("Earnings that do not turn into cash can be flattered by accounting choices; * = earnings above cash.",
                     "Utili che non diventano cassa possono essere abbelliti da scelte contabili; * = utile sopra la cassa."),
                    *ec, (f"Earnings above cash in {acc} of 5 years.", f"Utile sopra la cassa in {_anni(acc)} su 5."),
                    _ok(acc < 3, ("Needs fewer than 3", "Ne servono meno di 3")))
        r8.append(_req(("Earnings above operating cash in fewer than 3 of the last 5 years", "Utili sopra la cassa operativa in meno di 3 degli ultimi 5 anni"),
                       (f"{acc} of 5", f"{acc} su 5"), acc < 3, k8c))
    if acc >= 3 and not fin:
        flags.append((f"earnings above operating cash in {acc} of the last 5 years",
                      f"utili sopra la cassa operativa in {acc} degli ultimi 5 anni"))
    for ev in audit:
        flags.append((ev, ev.replace("restatement: past statements no longer reliable", "riemissione: bilanci passati non più affidabili")
                      .replace("auditor change", "cambio di revisore")))
    au = [(ev, ev.replace("restatement: past statements no longer reliable", "riemissione: bilanci passati non più affidabili")
           .replace("auditor change", "cambio di revisore")) for ev in audit]
    k8d = _calc(("8-K filings of the last 3 years: item 4.01 (auditor change) and 4.02 (past statements no longer reliable).",
                 "Depositi 8-K degli ultimi 3 anni: punto 4.01 (cambio di revisore) e 4.02 (bilanci passati non più affidabili)."),
                ("None found.", "Nessuno trovato.") if not au else _join(au),
                _ok(not au, ("Needs none", "Non ne serve nessuno")))
    r8.append(_req(("No auditor change or restatement in 3 years (8-K 4.01 / 4.02)", "Nessun cambio di revisore o riemissione dei conti in 3 anni (8-K 4.01 / 4.02)"),
                   ("none", "nessuno") if not au else _join(au), not au, k8d))
    pen = _g(I, "pension", last)
    if np.isfinite(pen) and mcap:
        k8e = _calc(("Pension deficit = plan obligations minus plan assets, from the balance sheet.",
                     "Buco nei fondi pensione = obblighi dei piani meno le loro attività, dallo stato patrimoniale."),
                    ((f"{_bn(-pen)} / market cap {_bn(mcap)} = {-pen / mcap * 100:.1f}%.",
                      f"{_bn(-pen)} / capitalizzazione {_bn(mcap)} = {-pen / mcap * 100:.1f}%.") if pen < 0 else
                     ("Plans in surplus or balanced: no deficit.", "Piani in attivo o in pari: nessun buco.")),
                    _ok(not pen < -0.10 * mcap, ("Needs at most 10%", "Serve al massimo il 10%")))
        r8.append(_req(("Pension deficit at most 10% of market cap", "Buco nei fondi pensione al massimo il 10% della capitalizzazione"),
                       (f"${-pen / 1e9:.1f}B ({-pen / mcap * 100:.0f}%)", f"${-pen / 1e9:.1f}B ({-pen / mcap * 100:.0f}%)") if pen < 0
                       else ("no deficit", "nessun buco"), not pen < -0.10 * mcap, k8e))
    if np.isfinite(pen) and mcap and pen < -0.10 * mcap:
        flags.append((f"pension deficit ${-pen / 1e9:.1f}B ({-pen / mcap * 100:.0f}% of market cap)",
                      f"buco nei fondi pensione ${-pen / 1e9:.1f}B ({-pen / mcap * 100:.0f}% della capitalizzazione)"))
    C.append(_crit(8, not flags, ("no flag", "nessun segnale") if not flags else
                   (f"{len(flags)} flag{'s' if len(flags) > 1 else ''}", f"{len(flags)} {'segnali' if len(flags) > 1 else 'segnale'}"),
                   ("no accounting red flag", "nessun segnale d'allarme nei conti"), _join(flags) if flags else
                   ("checked: recurring and material one-offs, receivables/inventory vs revenue, earnings vs cash, auditor change or restatement (8-K 4.01/4.02), pension deficit",
                    "controllati: poste straordinarie ricorrenti e rilevanti, crediti/magazzino rispetto ai ricavi, utili rispetto alla cassa, cambio di revisore o riemissione dei conti (8-K 4.01/4.02), buco nei fondi pensione")))
    _with(C[-1], r8)

    # 9 Prudent debt
    debt = _debt_tot(I, last)
    net = debt - _g(I, "cash", last, 0)
    fcfm = float(np.nanmedian(fcf)) if np.isfinite(fcf).any() else np.nan
    oi_l = _g(A, "oi", last)
    lease = _g(A, "lease", last, 0) / 3
    charges = _g(A, "int", last, 0) + lease
    # copertura degli oneri fissi (rapporto SEC "earnings to fixed charges"): (utile operativo + quota interessi dei
    # leasing) / (interessi + quota interessi dei leasing), quota = 1/3 del costo dei leasing operativi (gia' dedotto
    # nell'utile operativo, quindi si riaggiunge sopra). TSLA 2025: (4.36 + 0.59) / (0.34 + 0.59) = 5.3x (Mercurio 6.1x);
    # col leasing intero 2.9x, cioe' l'affitto contato tutto come debito
    if fin:
        C.append(_crit(9, None, "-", ("net debt <= 4 years of free cash flow, fixed charges covered >= 4x",
                                      "debito netto <= 4 anni di cassa libera, oneri fissi coperti >= 4 volte"),
                       ("not measured: debt is the raw material of banks and insurers",
                        "non misurato: il debito è la materia prima di banche e assicurazioni")))
    else:
        lev = net / fcfm if (np.isfinite(fcfm) and fcfm > 0) else (np.inf if net > 0 else -1)
        cov = (oi_l + lease) / charges if charges > 0 and np.isfinite(oi_l) else (np.inf if np.isfinite(oi_l) and oi_l > 0 else np.nan)
        # prova di resistenza (manuale Mercurio): l'utile operativo ripete il calo annuo peggiore dei 10 anni; con debito
        # netto deve coprire ancora almeno 2 volte gli oneri fissi
        ois = A.get("oi", pd.Series(dtype=float))
        seq = ois[ois.index <= last].iloc[-11:]
        drops = [(b / a - 1, f) for (a, b, f) in zip(seq.values[:-1], seq.values[1:], seq.index[1:]) if a > 0]
        worst, wfy = min(drops, default=(0.0, None))
        worst = min(worst, 0.0)
        oi_s = oi_l * (1 + worst) if np.isfinite(oi_l) else np.nan
        cov_s = (oi_s + lease) / charges if charges > 0 and np.isfinite(oi_s) else np.nan
        stress_ok = net <= 0 or not np.isfinite(cov_s) or cov_s >= 2
        ok = bool(lev <= 4 and (not np.isfinite(cov) or cov >= 4) and stress_ok) if np.isfinite(lev) or lev == np.inf else None
        lv = ("net cash", "cassa netta") if net <= 0 else ((f"{lev:.1f} years of free cash flow", f"{lev:.1f} anni di cassa libera")
                                                         if np.isfinite(lev) else ("debt with no free cash flow", "debito senza cassa libera"))
        dt = [(f"operating income {cov:.1f}x interest + lease interest (1/3 of rent)",
               f"utile operativo {cov:.1f} volte interessi + interessi dei leasing (1/3 degli affitti)") if np.isfinite(cov)
              else ("no interest or lease charges", "nessun onere per interessi o leasing")]
        if wfy is not None and worst < 0 and np.isfinite(cov_s):
            dt.append((f"stress test: if operating income fell again {_pct(worst)} (as in {wfy.year}), coverage {cov_s:.1f}x",
                       f"prova di resistenza: se l'utile operativo scendesse di nuovo {_pct(worst)} (come nel {wfy.year}), copertura {cov_s:.1f} volte"))
        cash_l = _g(I, "cash", last, 0)
        fy5 = _yrs([(f.year, x) for f, x in zip(f5, fcf)], _bn)
        k9a = _calc(("Net debt = debt - cash; years to repay it with free cash flow (median of the last 5 years).",
                     "Debito netto = debito - cassa; gli anni per ripagarlo col flusso di cassa libero (mediana degli ultimi 5 anni)."),
                    (f"{last.year}: {_bn(debt)} - {_bn(cash_l)} = {_bn(net)}.", f"{last.year}: {_bn(debt)} - {_bn(cash_l)} = {_bn(net)}."),
                    (("More cash than debt (net cash).", "Più cassa che debito (cassa netta).") if net <= 0 else
                     (f"Free cash flow: {fy5}; median {_bn(fcfm)}.", f"Flusso di cassa libero: {fy5}; mediana {_bn(fcfm)}.")),
                    ((f"{_bn(net)} / {_bn(fcfm)} = {lev:.1f} years.", f"{_bn(net)} / {_bn(fcfm)} = {lev:.1f} anni.")
                     if net > 0 and np.isfinite(lev) else None),
                    _ok(lev <= 4, ("Needs at most 4 years", "Servono al massimo 4 anni")))
        lr = _g(A, "lease", last, 0)
        k9b = _calc(("Fixed charges = interest + 1/3 of rent (the interest part of leases); rent is already deducted from "
                     "operating income, so it is added back on top.",
                     "Oneri fissi = interessi + 1/3 degli affitti (la quota interessi dei leasing); gli affitti sono già tolti "
                     "dall'utile operativo, quindi sopra si riaggiungono."),
                    (f"{last.year}: interest {_bn(_g(A, 'int', last, 0))} + rent {_bn(lr)} / 3 = {_bn(charges)}.",
                     f"{last.year}: interessi {_bn(_g(A, 'int', last, 0))} + affitti {_bn(lr)} / 3 = {_bn(charges)}."),
                    ((f"(operating income {_bn(oi_l)} + {_bn(lease)}) / {_bn(charges)} = {cov:.1f}x.",
                      f"(utile operativo {_bn(oi_l)} + {_bn(lease)}) / {_bn(charges)} = {cov:.1f} volte.") if np.isfinite(cov) and charges > 0
                     else ("No interest or rent charges.", "Nessun onere per interessi o affitti.")),
                    _ok(cov >= 4 if np.isfinite(cov) else True, ("Needs at least 4 times", "Servono almeno 4 volte")))
        r9 = [_req(("Net debt at most 4 years of free cash flow", "Debito netto al massimo 4 anni di cassa libera"), lv, lev <= 4, k9a),
              _req(("Operating income at least 4 times fixed charges (interest + 1/3 of rent)",
                    "Utile operativo almeno 4 volte gli oneri fissi (interessi + 1/3 degli affitti)"),
                   (f"{cov:.1f}x", f"{cov:.1f} volte") if np.isfinite(cov) else ("no charges", "nessun onere"),
                   cov >= 4 if np.isfinite(cov) else True, k9b)]
        if net <= 0:
            r9.append(_req(("Stress test: fixed charges still covered 2 times after the worst drop in operating income",
                            "Prova di resistenza: oneri fissi coperti ancora 2 volte dopo il calo peggiore dell'utile operativo"),
                           ("not needed: net cash", "non serve: cassa netta"), True,
                           _calc(("The stress test repeats the worst yearly drop in operating income of the last 10 years and "
                                  "checks that fixed charges are still covered 2 times.",
                                  "La prova di resistenza ripete il calo annuo peggiore dell'utile operativo degli ultimi 10 anni "
                                  "e controlla che gli oneri fissi siano coperti ancora 2 volte."),
                                 (f"With net cash ({_bn(-net)}) it is not needed.", f"Con cassa netta ({_bn(-net)}) non serve."),
                                 _ok(True))))
        elif wfy is not None and worst < 0 and np.isfinite(cov_s):
            r9.append(_req((f"Stress test: fixed charges still covered 2 times if operating income fell again {_pct(worst)} (as in {wfy.year})",
                            f"Prova di resistenza: oneri fissi coperti ancora 2 volte se l'utile operativo scendesse di nuovo {_pct(worst)} (come nel {wfy.year})"),
                           (f"{cov_s:.1f}x", f"{cov_s:.1f} volte"), cov_s >= 2,
                           _calc(("The stress test repeats the worst yearly drop in operating income of the last 10 years.",
                                  "La prova di resistenza ripete il calo annuo peggiore dell'utile operativo degli ultimi 10 anni."),
                                 (f"Worst drop: {wfy.year} {_pct(worst)}.", f"Calo peggiore: {wfy.year} {_pct(worst)}."),
                                 (f"Operating income after the same drop: {_bn(oi_l)} × (1 {_pct(worst)}) = {_bn(oi_s)}.",
                                  f"Utile operativo dopo lo stesso calo: {_bn(oi_l)} × (1 {_pct(worst)}) = {_bn(oi_s)}."),
                                 (f"({_bn(oi_s)} + {_bn(lease)}) / {_bn(charges)} = {cov_s:.1f}x.",
                                  f"({_bn(oi_s)} + {_bn(lease)}) / {_bn(charges)} = {cov_s:.1f} volte."),
                                 _ok(cov_s >= 2, ("Needs at least 2 times", "Servono almeno 2 volte")))))
        C.append(_crit(9, ok, lv, ("net debt <= 4 years of free cash flow, fixed charges covered >= 4x, >= 2x in the stress test",
                                   "debito netto <= 4 anni di cassa libera, oneri fissi coperti >= 4 volte, >= 2 volte nella prova di resistenza"),
                       _join(dt)))
        _with(C[-1], r9)

    # 10 Margin of safety + giudizio sul prezzo
    sh_now = mcap / price if mcap and price else np.nan
    CHEAP = (f"price at or below the cheap threshold ({_pct(SAFETY - 1)})", f"prezzo alla soglia di convenienza o sotto ({_pct(SAFETY - 1)})")
    price_v = {"v": "n/a"}
    if V and mcap and np.isfinite(central) and central > 0:
        diff = mcap / central - 1
        pv = "cheap" if mcap <= central * SAFETY else ("in line" if mcap <= central else "expensive")
        how = ("net income" if ebased else "owner cash") + (" (last 3 years)" if V["proven"] else
               " (normal margin x average revenue of 5 years)" if V.get("kind") == "margin" else f" ({V['years']}-year median, full cycle)")
        gtxt = (f"growth {V['g'] * 100:.1f}%/year (a third of the {V['hist'] * 100:.0f}% shown in 10 years, at most {GROWTH_CAP * 100:.1f}%)"
                if V["g"] > 0 else ("zero growth (no growth shown)" if V["proven"] else "zero growth (earnings or returns not proven)"))
        how_it = ("utile netto" if ebased else "cassa del proprietario") + (" (ultimi 3 anni)" if V["proven"] else
                  " (margine normale x ricavi medi di 5 anni)" if V.get("kind") == "margin" else f" (mediana di {V['years']} anni, ciclo intero)")
        gtxt_it = (f"crescita {V['g'] * 100:.1f}%/anno (un terzo del {V['hist'] * 100:.0f}% mostrato in 10 anni, al massimo {GROWTH_CAP * 100:.1f}%)"
                   if V["g"] > 0 else ("crescita zero (nessuna crescita mostrata)" if V["proven"] else "crescita zero (utili o rendimenti non dimostrati)"))
        pv_it = {"cheap": "conveniente", "in line": "in linea", "expensive": "caro"}[pv]
        c10 = _crit(10, bool(mcap <= central * SAFETY), (f"price {_pct(diff)} vs value", f"prezzo {_pct(diff)} rispetto al valore"), CHEAP,
                    (f"{pv}: value ${central / 1e9:.0f}B (cheap below ${central * SAFETY / 1e9:.0f}B) vs market cap ${mcap / 1e9:.0f}B; "
                     f"{how} ${V['base'] / 1e9:.1f}B/year at {rate * 100:.1f}%, {gtxt}"
                     + (f", net debt ${V['net'] / 1e9:.0f}B subtracted" if V["net"] > 0 else ""),
                     f"{pv_it}: valore ${central / 1e9:.0f}B (conveniente sotto ${central * SAFETY / 1e9:.0f}B) contro capitalizzazione ${mcap / 1e9:.0f}B; "
                     f"{how_it} ${V['base'] / 1e9:.1f}B/anno al {rate * 100:.1f}%, {gtxt_it}"
                     + (f", debito netto ${V['net'] / 1e9:.0f}B sottratto" if V["net"] > 0 else "")))
        # 17/12: niente definizione generica ne' nota: il calcolo coi numeri del titolo nella "i" accanto al valore
        _with(c10, [_req(("Market cap at most 70% of our fair value", "Capitalizzazione al massimo il 70% del nostro fair value"),
                         (f"${mcap / 1e9:.0f}B vs fair value ${central / 1e9:.0f}B ({_pct(diff)})",
                          f"${mcap / 1e9:.0f}B contro fair value ${central / 1e9:.0f}B ({_pct(diff)})"), mcap <= central * SAFETY,
                         _fv_steps(tk, A, V, rate, central, mcap, sh_now))])
        price_v = {"v": pv, "diff": round(diff, 4), "g": round(V["g"], 4), "base": V.get("kind", "3y" if V["proven"] else "cycle"),
                   "value_ps": round(central / sh_now, 2) if np.isfinite(sh_now) else None,
                   "cheap_ps": round(central * SAFETY / sh_now, 2) if np.isfinite(sh_now) else None,
                   # per i NUMERI CHIAVE della pagina (17/12): la base del fair value (cassa del proprietario di un anno
                   # normale, o utile netto per banche/assicurazioni/utility), l'ultimo anno, i due multipli sulla base,
                   # la crescita dei ricavi in 10 anni e il rendimento medio sul capitale tangibile (criterio 2)
                   "flow": round(V["base"], 0), "flow_last": round(float(V["flows"].iloc[-1]), 0),
                   "flow_fy": int(V["flows"].index[-1].year), "earn": bool(ebased),
                   "mcap": round(float(mcap), 0), "fv": round(float(central), 0),
                   "mcap_x": round(mcap / V["base"], 1) if V["base"] > 0 else None,
                   "fv_x": round(central / V["base"], 1) if V["base"] > 0 else None,
                   "g_rev": round(V["g_rev"], 4) if np.isfinite(V["g_rev"]) else None,
                   "rot": round(rot_av, 4) if rot_av is not None else None}
    elif V and mcap and V["base"] > 0 and np.isfinite(central):
        # la cassa c'e' ma il debito netto la supera: per i soci non resta niente, quindi caro (non "non stimabile").
        # Prima del 17/12 non capitava perche' il debito di ECHO e PODD non si leggeva
        nv = V["base"] * (1 + V["g"]) / (rate - V["g"])
        c10 = _crit(10, False, ("net debt above the value", "debito netto oltre il valore"), CHEAP,
                    (f"business value {_bn(nv)} minus net debt {_bn(V['net'])} = {_bn(central)}: nothing left for shareholders, "
                     f"market cap {_bn(mcap)}",
                     f"valore dell'attività {_bn(nv)} meno debito netto {_bn(V['net'])} = {_bn(central)}: ai soci non resta niente, "
                     f"capitalizzazione {_bn(mcap)}"))
        price_v = {"v": "expensive", "why": "net debt above value", "earn": ebased, "mcap": round(float(mcap), 0)}
    elif V:
        c10 = _crit(10, None, "-", CHEAP,
                    (("net income" if ebased else "owner cash") + " not positive over the cycle: value not estimable",
                     ("utile netto non positivo" if ebased else "cassa del proprietario non positiva") + " lungo il ciclo: valore non stimabile"))
        price_v = {"v": "n/a", "why": "no owner cash"}
    else:
        c10 = _crit(10, None, "-", CHEAP, ("fewer than 5 years of data", "meno di 5 anni di dati"))
    C.append(c10)
    if sector == "Real Estate":
        warn.append(("Real estate: valued like an industrial company (owner cash), a rough fit for property owners",
                     "Immobiliare: valutata come un'azienda industriale (cassa del proprietario), una stima approssimativa per chi possiede immobili"))

    # giudizio sulla qualita' (criteri 1-9): eccellente = nessun no; buono = un solo no, fuori da 1-3 (il business);
    # non supera altrimenti. Non giudicabile senza l'1 e il 3 o con meno di 4 criteri misurati (banche: al massimo 5)
    q = [c for c in C if c["k"] <= 9]
    qmeas = [c for c in q if c["ok"] is not None]
    qno = [c["k"] for c in q if c["ok"] is False]
    # gia' deciso anche con pochi criteri misurati: un no fra 1-3 o due no qualsiasi = fails comunque vadano gli
    # altri (17/12: BEN, L, RKT erano n/a con 3 criteri misurati e il 3 gia' non superato)
    if any(k <= 3 for k in qno) or len(qno) >= 2:
        quality = "fails"
    elif len(qmeas) < 4 or any(c["ok"] is None for c in q if c["k"] in (1, 3)):
        quality = "n/a"
    elif not qno:
        quality = "excellent"
    elif len(qno) == 1 and qno[0] > 3:
        quality = "good"
    else:
        quality = "fails"
    pv = price_v["v"]
    if quality == "n/a" or pv == "n/a":
        verdict = "n/a"
    elif quality in ("excellent", "good"):
        verdict = "closer look" if pv in ("cheap", "in line") else "wait"
    else:
        verdict = "possible trap" if pv in ("cheap", "in line") else "exclude"

    # profilo e avvisi
    meas = [c for c in C if c["ok"] is not None]
    cyc = losses >= 2 or (len(mg) >= 5 and np.std(mg) > 0.5 * abs(np.mean(mg)))
    prof = "cyclical" if cyc else ("steady" if losses == 0 and n >= 8 else "mixed")
    ttm = _ttm_ni(d)
    if ttm is not None and nis[-1] > 0 and ttm < 0.7 * nis[-1]:
        warn.append((f"Recent deterioration: last-12-month earnings {_pct(ttm / nis[-1] - 1)} vs last annual report",
                     f"Peggioramento recente: utili degli ultimi 12 mesi {_pct(ttm / nis[-1] - 1)} rispetto all'ultimo bilancio annuale"))
    return {"fy": f"{fys[0].year}-{last.year}", "n": n, "pass": sum(1 for c in meas if c["ok"]), "measured": len(meas),
            "profile": prof, "warn": [w[0] for w in warn], "warn_it": [w[1] for w in warn], "c": C,
            "quality": {"v": quality, "pass": sum(1 for c in qmeas if c["ok"]), "measured": len(qmeas), "no": qno},
            "price": price_v, "verdict": verdict,
            # per i controlli sui dati (criteria_checks), tolta prima di scrivere il file del titolo
            "diag": {"int": _g(A, "int", last, 0), "debt": _debt_tot(I, last),
                     "debt_prev": _debt_tot(I, fys[-2]) if n >= 2 else None, "fin": bool(fin),
            # anni con cassa operativa negativa, utile positivo e investimenti IN ENTRATA per almeno meta' della cassa
            # mancante: incassi dei clienti finiti fra gli investimenti (crediti ceduti con una voce che non leggiamo, FLEX)
            "cash_inv": [f.year for f in fys if _g(A, "cfo", f) < 0 and _g(A, "ni", f) > 0
                         and _g(A, "cfi", f) >= 0.5 * -_g(A, "cfo", f)]}}


def _ttm_ni(d: pd.DataFrame):
    """Utile degli ultimi 12 mesi da annuale + trimestrali (come la ranking), None se non ricostruibile."""
    q = d[d["tag"].isin(FLOW["ni"]) & d["start"].notna()].copy()
    if not len(q):
        return None
    q["e"] = pd.to_datetime(q["end"]); q["dur"] = (q["e"] - pd.to_datetime(q["start"])).dt.days
    q = q.sort_values("filed").drop_duplicates(["start", "end"], keep="last")
    ann = q[(q["dur"] >= 350) & (q["dur"] <= 380)].sort_values("e")
    ytd = q[(q["dur"] >= 80) & (q["dur"] < 350)].sort_values("e")
    if not len(ann) or not len(ytd):
        return None
    a = ann.iloc[-1]
    y = ytd.iloc[-1]
    if y["e"] <= a["e"]:
        return None
    prev = q[(abs((q["e"] - (y["e"] - pd.DateOffset(years=1))).dt.days) <= 12) & (abs(q["dur"] - y["dur"]) <= 12)]
    if not len(prev):
        return None
    return float(a["val"] + y["val"] - prev.iloc[-1]["val"])


def _audit_events(today: pd.Timestamp) -> dict:
    """{ticker: [testo]} 8-K item 4.01 (cambio di revisore) e 4.02 (bilanci passati non affidabili) degli ultimi 3 anni."""
    from src.collect import filings
    parts = [filings.load()]
    if os.path.exists(AUDIT):
        parts.append(pd.read_csv(AUDIT))
    f = pd.concat(parts, ignore_index=True)
    dt = pd.to_datetime(f["date"])
    f = f[(f["form"] == "8-K") & (dt >= today - pd.DateOffset(years=3)) & (dt <= today + pd.Timedelta(days=1))]
    out = {}
    for _, r in f.drop_duplicates(["ticker", "accession"]).iterrows():
        items = set(str(r["items"]).split(","))
        if "4.02" in items:
            out.setdefault(r["ticker"], []).append(f"restatement: past statements no longer reliable (8-K 4.02, {r['date']})")
        if "4.01" in items:
            out.setdefault(r["ticker"], []).append(f"auditor change (8-K 4.01, {r['date']})")
    return out


def _rates():
    """Tasso alla data: max(decennale USA del mese, 5.5%), per il valore di allora del criterio 7."""
    try:
        m = pd.read_csv(data("macro/monthly.csv"), index_col=0, parse_dates=True)["GS10"].dropna() / 100
        return lambda t: max(float(m[m.index <= t].iloc[-1]) if (m.index <= t).any() else MIN_RATE, MIN_RATE)
    except Exception:
        return lambda t: MIN_RATE


def _rate() -> float:
    try:
        m = pd.read_csv(data("macro/monthly.csv"), index_col=0)
        y = m["GS10"].dropna().iloc[-1] / 100
        return max(float(y), MIN_RATE)
    except Exception:
        return MIN_RATE


VERDICTS = data("history/criteria_verdicts.csv")


def _session_day(today: pd.Timestamp) -> str:
    """Seduta a cui si riferiscono i verdetti: l'ultima data del ranking (il giro di recupero delle 04:15 UTC gira il
    giorno dopo la seduta)."""
    try:
        return str(pd.read_csv(data("ranking_history.csv"), usecols=["date"])["date"].max())[:10]
    except Exception:
        return today.strftime("%Y-%m-%d")


INDEX = web("criteria_index.json")    # etichette di tutti i titoli in un file solo, per la lista STOCKS (16/12)


def write_index(out: dict, asof: str, path: str = None) -> int:
    """INDICE DELLE ETICHETTE (16/12, pagina STOCKS): per ogni titolo qualita', prezzo contro il fair value, scarto,
    verdetto e profilo degli utili. ~30 KB invece dei ~500 file di criteria/ che la lista non puo' scaricare."""
    path = path or INDEX
    st = {tk: {"q": r["quality"]["v"], "p": r["price"]["v"], "d": r["price"].get("diff"), "v": r["verdict"],
               "pr": r.get("profile")} for tk, r in sorted(out.items())}
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"asof": asof, "stocks": st}, f, separators=(",", ":"))
    return len(st)


def record_verdicts(out: dict, day: str, path: str = None) -> int:
    """STORICO DEI VERDETTI (15/12, portafoglio LONG TERM): una riga per titolo e seduta con qualita', prezzo, scarto
    dal valore e verdetto. Rifare la stessa seduta sostituisce le sue righe."""
    path = path or VERDICTS
    rows = pd.DataFrame([{"date": day, "ticker": tk, "quality": r["quality"]["v"], "price": r["price"]["v"],
                          "diff": r["price"].get("diff"), "verdict": r["verdict"]} for tk, r in sorted(out.items())])
    if os.path.exists(path):
        old = pd.read_csv(path)
        rows = pd.concat([old[old["date"].astype(str) != day], rows], ignore_index=True)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    rows.to_csv(path, index=False)
    return len(rows)


def main():
    from src.collect import fundamentals_pit as FP
    from src.collect import prices_long
    from src.rank import price_cache
    rk = pd.read_csv(data("sp500_factor_ranking.csv"))
    try:
        cons = pd.read_csv(data("sp500_constituents.csv"))
        subs = dict(zip(cons["Symbol"].str.replace(".", "-", regex=False), cons["GICS Sub-Industry"]))
    except Exception:
        subs = {}
    px = price_cache.load()
    pm = prices_long.update()            # mensili dal 2009 (si riscaricano una volta al mese o per titoli nuovi)
    rate = _rate()
    rates = _rates()
    today = pd.Timestamp.today().normalize()
    audit = _audit_events(today)
    out, skipped = {}, []
    for _, r in rk.iterrows():
        tk = r["ticker"]
        d = FP.load([tk])
        if not len(d):
            skipped.append(tk); continue
        try:
            res = evaluate(tk, d, r.get("price"), r.get("marketCap"), rate,
                           prices_long.long_series(px[tk] if tk in px.columns else None, pm[tk] if tk in pm.columns else None),
                           audit.get(tk, []), r.get("GICS Sector", ""), rates, subs.get(tk, ""))
        except Exception as e:
            print(f"  [WARN] criteri {tk}: {e}")
            res = None
        if res:
            out[tk] = res
        else:
            skipped.append(tk)
    os.makedirs(OUT, exist_ok=True)
    diag = {tk: res.pop("diag") for tk, res in out.items() if "diag" in res}
    years = {tk: res["n"] for tk, res in out.items()}
    for tk in skipped:                                    # chi non ha criteri: quanti esercizi ha l'archivio
        d = FP.load([tk])
        years[tk] = len(_annual(_latest(d), _fy_ends(d)).get("ni", [])) if len(d) else 0
    meta = {"asof": today.strftime("%Y-%m-%d"), "rate": round(rate, 4)}
    for tk, res in out.items():
        with open(os.path.join(OUT, f"{tk}.json"), "w", encoding="utf-8") as f:
            json.dump({**meta, **res}, f, separators=(",", ":"), ensure_ascii=False)
    for name in os.listdir(OUT):                          # titoli usciti dall'indice o senza piu' dati
        if name.endswith(".json") and name[:-5] not in out:
            os.remove(os.path.join(OUT, name))
    record_verdicts(out, _session_day(today))
    try:                                                  # debito non letto, storia mancante (17/12): mai bloccante
        from src.rank import criteria_checks
        criteria_checks.run(diag, years, _session_day(today), today)
    except Exception as e:
        print(f"  [WARN] controlli sui criteri non fatti: {e}")
    write_index(out, meta["asof"])
    with open(web("criteria_help.json"), "w", encoding="utf-8") as f:     # spiegazioni dei requisiti (tooltip)
        json.dump({**{k: list(v) for k, v in REQ_HELP.items()}, "_tpl": req_templates(out)}, f, ensure_ascii=False,
                  separators=(",", ":"))
    with open(web("criteria_bench.json"), "w", encoding="utf-8") as f:    # mediane per i NUMERI CHIAVE
        json.dump(bench(out, dict(zip(rk["ticker"], rk.get("GICS Sector", pd.Series(dtype=str))))), f,
                  separators=(",", ":"))
    kb = sum(os.path.getsize(os.path.join(OUT, n)) for n in os.listdir(OUT)) / 1e3
    print(f"criteria/: {len(out)} titoli, {len(skipped)} senza dati sufficienti {skipped[:10]}, "
          f"tasso {rate * 100:.2f}%, {kb:.0f} KB")

def req_templates(out: dict) -> dict:
    """SCHEMA DEI REQUISITI (17/12, utente: "stesso formato anche senza giudizio"): per ogni criterio le righe dei
    requisiti [[titolo, titolo_it, chiave della spiegazione]] prese dal primo titolo dove il criterio e' misurato con
    il maggior numero di righe. La pagina le usa per i criteri senza requisiti (non misurati o non stimabili)."""
    tpl = {}
    for tk in sorted(out):
        for c in out[tk].get("c", []):
            r = c.get("r") or []
            if c.get("ok") is None or not r or len(r) <= len(tpl.get(str(c["k"]), [])):
                continue
            tpl[str(c["k"])] = [[q.get("t", ""), q.get("t_it", q.get("t", "")), q.get("hk", "")] for q in r]
    return tpl


BENCH_KEYS = ("mcap_x", "fv_x", "g_rev", "rot", "g")


def bench(out: dict, secs: dict) -> dict:
    """MEDIANE DEI NUMERI CHIAVE (17/12): per settore e per tutto l'S&P 500, separate per base del fair value (c = cassa
    del proprietario, e = utile netto di banche, assicurazioni e utility: i multipli non sono confrontabili tra le due).
    {"all": {"c": {chiave: [mediana, n]}}, "sec": {settore: {"c": {...}}}}; per "g" anche la quota sopra zero"""
    rows = []
    for tk, r in out.items():
        p = r.get("price") or {}
        if p.get("flow") is None or not p["flow"] > 0:
            continue
        rows.append({"sec": secs.get(tk) or "", "b": "e" if p.get("earn") else "c", **{k: p.get(k) for k in BENCH_KEYS}})
    df = pd.DataFrame(rows)

    def med(g):
        o = {}
        for k in BENCH_KEYS:
            x = pd.to_numeric(g[k], errors="coerce").dropna() if k in g else pd.Series(dtype=float)
            if len(x) >= 5:
                o[k] = [round(float(x.median()), 4), int(len(x))]
                if k == "g":                              # crescita nel fair value: spesso zero, conta chi ne ha
                    o[k].append(round(float((x > 0).mean()), 3))
        return o
    res = {"all": {}, "sec": {}}
    if not len(df):
        return res
    for b, g in df.groupby("b"):
        res["all"][b] = med(g)
    for (sc_, b), g in df.groupby(["sec", "b"]):
        if sc_:
            res["sec"].setdefault(sc_, {})[b] = med(g)
    return res


def backfill(days: list) -> dict:
    """VERDETTI DI SEDUTE PASSATE (16/12, per far partire SOLID AND FAIR da settembre): stesso evaluate() del giro
    giornaliero, ma coi soli bilanci depositati entro quel giorno, prezzo e capitalizzazione del registro di quella
    seduta (data/history/market_*.csv via input_history), membri e settori di allora, tasso del mese e 8-K fino a quel
    giorno. Scrive in criteria_verdicts.csv (la stessa seduta si sostituisce). Ritorna {giorno: titoli valutati}."""
    from src.collect import fundamentals_pit as FP, prices_long, input_history as IH
    from src.rank import price_cache
    px, pm, rates = price_cache.load(), prices_long.load(), _rates()
    try:                                                  # stesso universo del giro di quel giorno: i titoli nel ranking
        rh = pd.read_csv(data("ranking_history.csv"), usecols=["date", "ticker"])
    except Exception:
        rh = pd.DataFrame(columns=["date", "ticker"])
    done = {}
    for day in days:
        T = pd.Timestamp(day)
        mk, mem = IH.market_on(day), IH.members_on(day)
        if mk is None or mem is None:                     # prima del registro (parte il 03/09): il primo dei 5 giorni
            for k in range(1, 6):                         # dopo, prezzo e capitalizzazione riportati alla chiusura del giorno
                nx = (T + pd.Timedelta(days=k)).strftime("%Y-%m-%d")
                mk, mem = IH.market_on(nx), IH.members_on(nx)
                if mk is not None and mem is not None:
                    mk = mk.copy()
                    for i, r in mk.iterrows():
                        c = px[r["ticker"]].dropna() if r["ticker"] in px.columns else None
                        a = c[c.index <= T] if c is not None else None
                        b = c[c.index <= pd.Timestamp(nx)] if c is not None else None
                        if a is not None and len(a) and len(b):
                            mk.at[i, "marketCap"] = r["marketCap"] * float(a.iloc[-1]) / float(b.iloc[-1])
                            mk.at[i, "price"] = float(a.iloc[-1])
                    break
        if mk is None or mem is None:
            print(f"  [WARN] {day}: registro di mercato o membri mancanti, salto")
            continue
        sym = mem["Symbol"].str.replace(".", "-", regex=False)
        sec, sub = dict(zip(sym, mem["GICS Sector"])), dict(zip(sym, mem["GICS Sub-Industry"]))
        audit = _audit_events(T)
        ranked = set(rh.loc[rh["date"].astype(str).str[:10] == day, "ticker"])
        out = {}
        for _, r in mk.iterrows():
            tk = r["ticker"]
            if tk not in sec or (ranked and tk not in ranked):
                continue
            d = FP.load([tk])
            if len(d):
                d = d[d["filed"].astype(str) <= day]
            if not len(d):
                continue
            s = prices_long.long_series(px[tk] if tk in px.columns else None, pm[tk] if tk in pm.columns else None)
            s = s[s.index <= T] if s is not None else None
            try:
                res = evaluate(tk, d, r.get("price"), r.get("marketCap"), rates(T), s, audit.get(tk, []), sec[tk], rates,
                               sub.get(tk, ""))
            except Exception as e:
                print(f"  [WARN] criteri {tk} {day}: {e}")
                res = None
            if res:
                out[tk] = res
        record_verdicts(out, day)
        done[day] = len(out)
        print(f"  verdetti {day}: {len(out)} titoli", flush=True)
    return done


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 2 and sys.argv[1] == "backfill":
        backfill(sys.argv[2:])
    else:
        main()
