"""
Factor Ranking -- S&P 500 (live)

Ranking fattoriale cross-settore su tutti i costituenti S&P 500, basato su tre
fattori con evidenza accademica robusta:

  VALUE    (economico sui fondamentali)  -> P/E, P/B, EV/EBITDA, P/S bassi
  QUALITY  (redditizio e solido)         -> ROE, ROA, margini alti, leva bassa
  MOMENTUM (chi sale continua)           -> return 12 mesi (skip ultimo mese)

Ogni fattore e' standardizzato (z-score) DENTRO il settore GICS: un P/E "basso"
per un'utility e' diverso che per un software. Lo score composito e' la media dei
tre z-score. Il top-decile e' quello che il sistema comprerebbe.

Input:  sp500_constituents.csv (Symbol, GICS Sector, CIK)
Output: sp500_factor_ranking.csv (score + fattori + ranking per ticker)

Robustezza:
  - z-score DENTRO il settore GICS -> compra i migliori di ogni settore, non "tutto
    il settore che sale" (top-decile risulta infatti spalmato su tutti gli 11 settori).
  - winsorizing 2-98 prima dello z-score -> i mega-momentum REALI del boom AI
    (MU +640%, SNDK +2500%, LRCX +175% sono prezzi veri, non errori) vengono
    schiacciati al cap e non monopolizzano il ranking, ma restano tra i primi.
  - copertura < 3 fattori -> titolo escluso (score inaffidabile).

NB: questo e' il ranking LIVE (fondamentali di oggi da yfinance). Per il backtest
storico servono fondamentali point-in-time da EDGAR (fase successiva).
"""

import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
import numpy as np
import pandas as pd
import yfinance as yf

from src.paths import data
from src.rank import price_cache
CONSTITUENTS = data("sp500_constituents.csv")
RAW_CACHE    = data("sp500_factor_raw.csv")
FUNDAMENTALS_CACHE = data("fundamentals_edgar.csv")
OUTPUT       = data("sp500_factor_ranking.csv")

# Metriche grezze da yfinance .info e loro ruolo nei fattori.
# direction "low" = valore basso e' meglio (value); "high" = alto e' meglio (quality).
VALUE_METRICS = {
    "trailingPE":                    "low",
    "priceToBook":                   "low",
    "enterpriseToEbitda":            "low",
    "priceToSalesTrailing12Months":  "low",
}
# P/E DAGLI UTILI (04/12, deciso con l'utente): il P/E viene dall'EPS dichiarato (price / eps_ttm), ma 13 titoli non ne
# hanno uno vivo (EPS per classe di azioni: V, BRK-B, HSY; voce ferma: KIM, REG) e su alcuni l'EPS e' di prima di uno
# split (BKNG P/E 0.88, SNDK 1.37). Con l'EPS mancante, o con un P/E piu' di PE_MAX_RATIO volte lontano da
# capitalizzazione / utile (stessa misura sull'utile totale: coincide entro il 10% per il 92% dei titoli), il P/E e'
# capitalizzazione / utile. NON utile / azioni diluite: le societa' a piu' classi contano le azioni in un'altra unita'
# (BRK in azioni A, prezzo della B = 1/1500) e spesso la voce manca. Segnalati in pe_note (sanity check, /gaps).
# False = regola vecchia (serve allo storico: ricalcolo di controllo).
PE_FROM_EARNINGS = True
PE_MAX_RATIO = 2.0

QUALITY_METRICS = {
    "returnOnEquity":  "high",
    "returnOnAssets":  "high",
    "profitMargins":   "high",
    "debtToEquity":    "low",   # meno leva = meglio
}

# Smart money: insider (EDGAR Form 4, ultimo mese) + politici (House PTR, ultima
# settimana), fusi a segno. Cache prodotti da refresh_insider.py / refresh_congress.py.
INSIDER_CACHE = data("insider_edgar.csv")
BUYBACK_CACHE = data("buyback_edgar.csv")
CONGRESS_CACHE = data("congress_edgar.csv")
# SOGLIA RIMOSSA (2026-09-05): era 0.03 (annuncio > 3% della market cap). L'analisi su 74
# annunci mostra che non seleziona i casi migliori — anzi, il contrario:
#   alpha 3m:  >=3% -> -1.3% (n=34)   |   <3% -> +10.7% (n=10)
#   correlazione dimensione/alpha: -0.29 a 3m (NEGATIVA)
# Gli annunci enormi in rapporto alla societa' arrivano tipicamente da aziende in difficolta'
# (prezzo gia' sceso, poca crescita in cui investire): la fascia >5% ha alpha -6.7% e batte
# l'indice solo il 32% delle volte. Apple ($100B ma 2.1% della sua cap) restava esclusa pur
# avendo fatto alpha +19.5% a 3 mesi.
# Ora conta la PRESENZA dell'annuncio, non la sua dimensione: 25 titoli invece di 18.
# NB il campione sotto soglia e' piccolo (10-12 casi, dominati da pochi vincenti), quindi
# "gli annunci piccoli funzionano" NON e' dimostrato; solido e' che quelli grandi non
# funzionano. Per questo la soglia si toglie e non si inverte: invertirla su 10 casi sarebbe
# overfitting. Da rivedere con un backfill 8-K piu' lungo (ora sono 6 mesi).
INSIDER_BUY_MIN_MUSD = 5.0    # acquisto insider rilevante se netto >= $5M (in $ milioni)


def _price_factors(px: pd.Series) -> dict:
    """Calcola i fattori basati sui PREZZI da una serie giornaliera (dal price_cache).
    px = prezzi giornalieri (index datetime, gia' droppati i NaN)."""
    rec = {"momentum_12m": None, "momentum_6m": None, "mom_ewma": None,
           "volatility": None, "max_drawdown": None, "price_by_year": "{}"}
    if len(px) > 260:
        # Momentum su finestre di CALENDARIO (non n. righe): un mese ~21 trading days ma la
        # finestra "12 mesi fa" e "6 mesi fa" vanno ancorate alle DATE, non a un conteggio fisso
        # di righe (che con festivi/weekend scivola su un punto diverso e falsa il momentum).
        end = px.index[-1]
        p_now = float(px.iloc[-1])
        # ~1 mese fa (fine finestra 12m, skip ultimo mese) e ~12/~6 mesi fa: ultimo prezzo <= data target
        def _at(months):
            target = end - pd.DateOffset(months=months)
            s = px[px.index <= target]
            return float(s.iloc[-1]) if len(s) else None
        p_end = _at(1)      # ~1 mese fa
        p_12m = _at(13)     # ~13 mesi fa (inizio finestra 12m con skip)
        p_6m  = _at(6)      # ~6 mesi fa (no skip)
        rec["momentum_12m"] = (p_end / p_12m - 1) if (p_end and p_12m and p_12m > 0) else None
        rec["momentum_6m"]  = (p_now / p_6m - 1) if (p_6m and p_6m > 0) else None

        # MOMENTUM EWMA (half-life 5 mesi, no skip): rendimenti MENSILI log-additivi pesati
        # esponenzialmente. Mensili = l'ultimo mese entra come 1 punto pesato (no rumore giornaliero,
        # no reversal amplificato). Ricampiono i giornalieri a fine-mese (ultimi 12 mesi).
        # FINESTRA 12 MESI (14/12/2026, era 18): la coda 13-18 mesi teneva in alto i vincenti di un anno e
        # mezzo fa gia' fermi. Simulazione STRONG MOMENTUM 2022-2026: +36.4%/anno e max DD -20.2% contro
        # +33.9% e -25.9% (differenza non significativa, ma meglio su ogni misura); forward 09-12/2026: nessun
        # portafoglio peggiora. Storico del ranking riscritto con la nuova finestra (ranking_corrections.csv).
        m_hist = px.resample("ME").last().dropna().iloc[-13:]   # 12 mesi + base per pct_change
        m_ret = m_hist.pct_change().dropna()
        if len(m_ret) >= 6:
            HL_MOM = 5.0
            lr = np.log1p(m_ret.values[::-1])
            w = 0.5 ** (np.arange(len(lr)) / HL_MOM)
            rec["mom_ewma"] = float(np.sum(w * lr))

        # RISCHIO corrente (allineato all'operativita' mensile):
        #  - vol EWMA (half-life ~4 mesi): giorni recenti pesano piu' dei vecchi, decadimento dolce.
        #  - max drawdown ULTIMO ANNO: peggior discesa recente, non un crollo vecchio appiccicato.
        # Base ~2 anni; serve >=1 anno (~252gg), sotto -> None (penalizzato via copertura).
        base = px.iloc[-505:] if len(px) >= 505 else px            # ~2 anni
        if len(base) >= 252:
            ret = base.pct_change().dropna()
            ew = ret.ewm(halflife=84).std().iloc[-1]               # ~4 mesi
            rec["volatility"] = float(ew * np.sqrt(252))
            dd_win = base.iloc[-252:]; cummax = dd_win.cummax()
            rec["max_drawdown"] = float(((dd_win - cummax) / cummax).min())

    # Prezzo fine-anno ultimi ~6 anni (per la COMPRESSION / P/E storico). Prezzi immutabili.
    if len(px):
        yearly = {}
        for ts, p in px.resample("YE").last().dropna().items():
            yearly[ts.year] = float(p)
        # includi anche l'anno corrente parziale (ultimo prezzo disponibile)
        yearly[px.index[-1].year] = float(px.iloc[-1])
        rec["price_by_year"] = json.dumps(yearly)
    return rec


def fetch_raw(tickers: list[str]) -> pd.DataFrame:
    """Dati di MERCATO da yfinance. I prezzi vengono dal price_cache INCREMENTALE (una
    yf.download batch dell'ultimo giorno, non 4 download di storia per titolo). Da info
    per ticker restano solo i dati NON storici: marketCap, prezzo corrente, target analisti.
    I FONDAMENTALI (value/quality/growth/compression) vengono da EDGAR, fusi in main()."""
    # 1. Aggiorna il price cache in modo incrementale (batch, veloce). Includo i BENCHMARK
    # dei portafogli (SPY, SOXX): non sono nell'S&P ma servono al forward test/export, e il
    # refresh completo e' l'UNICO posto che aggiorna il cache (forward test/export solo leggono).
    # + gli 11 ETF SPDR di settore (12/11): servono a ETF MOMENTUM (sector_etf_portfolio), che li compra
    # + gli ETF multi-asset (13/11): MULTI-ASSET MOMENTUM (multi_asset_portfolio) e ETF REBOUND (esteri, petrolio)
    from src.portfolio.sector_etf_portfolio import ALL_ETFS
    BENCHMARKS = ["SPY", "SOXX"] + ALL_ETFS
    cache = price_cache.update(sorted(set(tickers) | set(BENCHMARKS)))

    # 2. Market data per titolo (marketCap, prezzo, target analisti) da yf .info.
    # .info e' una chiamata di rete pesante (~0.7s x titolo) ma I/O-bound -> la PARALLELIZZO
    # con un thread pool: da ~6 min sequenziali a ~1 min. I fattori sui prezzi vengono dal
    # cache (zero rete), quindi qui resta solo il market data non-storico.
    def _market(tk: str) -> dict:
        rec = {"ticker": tk}
        try:
            info = yf.Ticker(tk).info
            rec["marketCap"] = info.get("marketCap")
            rec["price"]     = info.get("currentPrice") or info.get("regularMarketPrice")
            tgt = info.get("targetMeanPrice")
            rec["target_price"] = tgt
            rec["n_analysts"]   = info.get("numberOfAnalystOpinions")
            rec["upside"] = (tgt / rec["price"] - 1) if (tgt and rec["price"]) else None
        except Exception:
            pass
        rec.update(_price_factors(price_cache.series(cache, tk)))   # dal cache, no rete
        return rec

    t0 = time.time()
    with ThreadPoolExecutor(max_workers=12) as ex:
        rows = list(ex.map(_market, tickers))
    print(f"  market data {len(tickers)} ticker in {time.time()-t0:.0f}s", flush=True)
    return pd.DataFrame(rows)


def compute_fundamental_factors(df: pd.DataFrame, fund: pd.DataFrame) -> pd.DataFrame:
    """Fonde i fondamentali EDGAR e calcola value/quality/growth/compression.
    df ha i dati di mercato (prezzo, marketCap); fund ha i bilanci EDGAR."""
    df = df.merge(fund, on="ticker", how="left", suffixes=("", "_f"))

    mc = pd.to_numeric(df["marketCap"], errors="coerce")
    price = pd.to_numeric(df["price"], errors="coerce")

    # ── VALUE: rapporti prezzo/fondamentale (prezzo yfinance, fondamentale EDGAR) ──
    df["trailingPE"]  = price / df["eps_ttm"]                       # P/E
    df["priceToBook"] = mc / df["equity"]                          # P/B
    df["priceToSalesTrailing12Months"] = mc / df["revenue_ttm"]    # P/S
    # EV/EBITDA: approssimo EV=marketCap+debiti-cash (cash non estratto -> EV~mc+liabilities
    # e' impreciso); uso EBITDA~operating income assente -> lascio enterpriseToEbitda da P/E
    # proxy: qui uso mc/netincome come 4o rapporto value (earnings yield inverso)
    df["enterpriseToEbitda"] = mc / df["netincome_ttm"]
    df["pe_note"] = None
    if PE_FROM_EARNINGS:
        pe, mcni = df["trailingPE"], df["enterpriseToEbitda"]
        ok = pe.notna() & mcni.notna() & (mcni != 0) & np.isfinite(pe) & np.isfinite(mcni)
        r = pe / mcni.where(mcni != 0)
        miss = (pe.isna() | ~np.isfinite(pe)) & mcni.notna() & np.isfinite(mcni)
        off = ok & ~r.between(1 / PE_MAX_RATIO, PE_MAX_RATIO)
        df.loc[miss, "pe_note"] = "eps_missing"
        df.loc[off, "pe_note"] = "eps_off:" + r[off].round(2).astype(str)
        df.loc[miss | off, "trailingPE"] = mcni[miss | off]

    # ── QUALITY: gia' calcolati in EDGAR (ROE/ROA/margin/debt-equity) ──
    df["returnOnEquity"] = df["roe"]
    df["returnOnAssets"] = df["roa"]
    df["profitMargins"]  = df["profit_margin"]
    df["debtToEquity"]   = df["debt_to_equity"]

    # ── GROWTH: crescita RECENTE + consistenza, dalle serie storiche EDGAR ──
    # Finestra ULTIMI 5 anni (max), minimo 2 anni per calcolarla (sotto -> None). Cosi':
    #  - omogeneo tra titoli (tutti sulla stessa finestra, non 18 anni vs 4)
    #  - cattura il RALLENTAMENTO recente: media dei tassi YoY PESATA verso il presente
    #    (pesi lineari 1,2,3,4 -> l'ultimo anno pesa di piu', se rallenta ora il growth scende)
    #  - la CONSISTENZA (-std dei tassi YoY) e' un freno di affidabilita': se la crescita e'
    #    erratica (rendimenti "matti"), la penalizzo -> crescita recente meno affidabile.
    # Combina ricavi + utili (ricavi stabili, utili rilevanti). z-score ASSOLUTO a valle.
    GROWTH_MIN_YEARS, GROWTH_MAX_YEARS = 2, 5

    def _weighted_recent_yoy(vals):
        """Media dei tassi YoY pesata verso il presente (pesi 1,2,...,n). vals: recente ultimo."""
        yoy = [(vals[k+1]/vals[k] - 1) for k in range(len(vals)-1) if vals[k] > 0]
        if not yoy:
            return None, None
        w = list(range(1, len(yoy) + 1))          # pesi crescenti verso il presente
        wmean = sum(y*wi for y, wi in zip(yoy, w)) / sum(w)
        consistency = -float(np.std(yoy)) if len(yoy) >= 2 else None
        return wmean, consistency

    def growth_metrics(row):
        import json as _json
        # SOLO RICAVI (top-line): crescono in modo liscio (sempre positivi). Gli UTILI YoY
        # esplodono quando l'utile oscilla/passa per lo zero (NVDA net income YoY: -55%,+581%)
        # -> instabile. La redditivita' della crescita la cattura gia' quality/margini.
        try:
            h = _json.loads(row.get("rev_hist") or "{}")
        except Exception:
            h = {}
        if not isinstance(h, dict) or len(h) < GROWTH_MIN_YEARS:
            return pd.Series({"growth_raw": None, "growth_wmean": None, "growth_consistency": None})
        yrs = sorted(int(y) for y in h.keys())[-GROWTH_MAX_YEARS:]   # ultimi 5 max
        vals = [h[str(y)] for y in yrs]
        wmean, cons = _weighted_recent_yoy(vals)
        if wmean is None:
            return pd.Series({"growth_raw": None, "growth_wmean": None, "growth_consistency": None})
        # growth grezzo = 0.75*crescita_pesata + 0.25*consistenza. La consistenza (-std dei YoY)
        # e' un FRENO LEGGERO di affidabilita', non un ribaltatore: con peso 25% riduce un
        # growth alto ma instabile senza cambiargli segno. A 50/50 ribaltava i settori ciclici
        # (Energy: cresce +31% ma diventava negativo per i ricavi volatili legati al petrolio).
        growth_raw = (0.75 * wmean + 0.25 * cons) if cons is not None else wmean
        return pd.Series({"growth_raw": growth_raw, "growth_wmean": wmean,
                          "growth_consistency": cons})

    df[["growth_raw", "growth_wmean", "growth_consistency"]] = df.apply(growth_metrics, axis=1)

    # ── COMPRESSION: earnings yield oggi vs mediana storica del TITOLO stesso ──
    # Uso l'EARNINGS YIELD (utili/prezzo) invece del P/E (prezzo/utili): STESSO significato
    # (yield alto = P/E basso = economico sugli utili), ma REGGE gli anni con utili negativi:
    # un anno in perdita da' yield negativo (sensato, ordinabile: -8% e' peggio di +5%),
    # mentre il P/E darebbe un valore rotto (-50 non e' "piu' economico" di -10). Cosi' gli
    # anni di perdita ENTRANO nella mediana e la abbassano correttamente, invece di essere
    # scartati (perdendo informazione).
    # yield_anno = net_income_anno (EDGAR) / capitalizzazione_di_quell'anno.
    # cap_anno ~ prezzo_fine_anno (yfinance, immutabile) * n_azioni; n_azioni ~ mc_oggi/prezzo_oggi.
    # compression > 0 se yield OGGI > mediana storica (titolo piu' economico del solito).
    def compression(row):
        try:
            prices = json.loads(row.get("price_by_year") or "{}")
            ni = json.loads(row.get("ni_hist") or "{}")
        except Exception:
            return pd.Series({"ey_current": np.nan, "ey_hist_median": np.nan, "pe_compression": np.nan})
        mc = row.get("marketCap"); px = row.get("price")
        if not (mc and px and px > 0):
            return pd.Series({"ey_current": np.nan, "ey_hist_median": np.nan, "pe_compression": np.nan})
        shares = mc / px
        ey_hist = []
        for yr, p in prices.items():
            n = ni.get(str(yr))
            if n is not None and p and p > 0 and shares > 0:
                cap_y = p * shares
                ey_hist.append(n / cap_y)     # earnings yield di quell'anno (anche negativo)
        # yield corrente = net income TTM / market cap odierna
        ni_ttm = row.get("netincome_ttm")
        ey_now = (ni_ttm / mc) if (ni_ttm is not None and mc) else None
        # Servono >=4 anni di storia: con meno (spin-off recenti) la mediana e' inaffidabile
        # e gonfia il fattore (SNDK con 2 anni post-spinoff aveva mediana ~0.27% -> compression
        # esagerata). Sotto soglia -> None (coverage penalizza).
        if len(ey_hist) >= 4 and ey_now is not None:
            ey_med = float(np.median(ey_hist))
            # compression = DIFFERENZA assoluta yield oggi - mediana storica (in punti di
            # yield, es. +0.02 = 2 punti percentuali piu' economico del solito). NON divido
            # per la mediana: quando la mediana e' ~0 (azienda storicamente al break-even)
            # la divisione esplode (PCG dava 215.000). La differenza e' stabile; lo z-score
            # per settore in seguito la normalizza sulla scala degli altri fattori.
            comp = ey_now - ey_med
            return pd.Series({"ey_current": ey_now, "ey_hist_median": ey_med, "pe_compression": comp})
        return pd.Series({"ey_current": ey_now, "ey_hist_median": np.nan, "pe_compression": np.nan})

    df[["ey_current", "ey_hist_median", "pe_compression"]] = df.apply(compression, axis=1)

    return df


def zscore_by_sector(df: pd.DataFrame, col: str, direction: str,
                     by_sector: bool = True, winsor=(0.02, 0.98)) -> pd.Series:
    """
    Z-score di `col`. direction 'low' -> invertito.
    by_sector=True: z-score DENTRO ogni settore GICS (per value, quality: un P/E o un margine
       "normale" e' diverso tra software e utility -> confronto coi pari di settore).
    by_sector=False: z-score GLOBALE (per momentum, low-risk, growth, upside, compression:
       una volatilita' del 37% e' rischiosa ovunque, +48% di prezzo e' +48% ovunque -> il
       confronto e' assoluto. Evita il paradosso 'NVDA low-risk alto perche' le altre tech
       sono peggio').
    Winsorizing ai percentili `winsor` PRIMA (default 2-98): un outlier grezzo viene cappato.
    winsor=None: nessun winsorizing (per dati gia' log-compressi, es. momentum: il winsorizing
    2-98 accorperebbe i top-10 mover allo stesso cap, il log basta a domare gli estremi).
    """
    df = df.copy()
    num = pd.to_numeric(df[col], errors="coerce")
    if winsor is not None:
        lo, hi = num.quantile(winsor[0]), num.quantile(winsor[1])
        df["_w"] = num.clip(lower=lo, upper=hi)
    else:
        df["_w"] = num

    def _z(s):
        mu, sd = s.mean(), s.std()
        if sd == 0 or pd.isna(sd):
            return pd.Series(0.0, index=s.index)
        z = (s - mu) / sd
        return -z if direction == "low" else z

    if by_sector:
        return df.groupby("GICS Sector")["_w"].transform(_z)
    return _z(df["_w"])


def load_cache() -> pd.DataFrame:
    if os.path.exists(RAW_CACHE):
        c = pd.read_csv(RAW_CACHE)
        if "fetched_at" not in c.columns:
            c["fetched_at"] = "2000-01-01"   # forza refresh di cache vecchie senza timestamp
        return c
    return pd.DataFrame(columns=["ticker", "fetched_at"])


def _fill_twin_upside(df: pd.DataFrame) -> int:
    """Riempie upside / target_price / n_analysts mancanti dalla classe gemella (stesso CIK). Ritorna i titoli riempiti."""
    if "CIK" not in df.columns or "upside" not in df.columns:
        return 0
    have = df[df["upside"].notna()].drop_duplicates("CIK").set_index("CIK")
    m = df["upside"].isna() & df["CIK"].isin(have.index)
    if not m.any():
        return 0
    df.loc[m, "upside"] = df.loc[m, "CIK"].map(have["upside"])
    if "target_price" in df.columns and "price" in df.columns:
        df.loc[m, "target_price"] = df.loc[m, "price"] * (1 + df.loc[m, "upside"])
    if "n_analysts" in df.columns:
        df.loc[m, "n_analysts"] = df.loc[m, "CIK"].map(have["n_analysts"])
    print(f"  Upside preso dalla classe gemella: {', '.join(df.loc[m, 'ticker'].astype(str))}")
    return int(m.sum())


def rank(const: pd.DataFrame, raw: pd.DataFrame, fund: pd.DataFrame | None = None, asof=None,
         verbose: bool = True):
    """Il RANKING da dati di mercato (raw) e fondamentali. -> (df ordinato per score, colonne da salvare).
    asof=None: adesso. asof=data di una seduta PASSATA (24/11, recupero delle sedute saltate): gli eventi
    smart money (insider, buyback, politici, short) contano solo se depositati entro quel giorno e le finestre
    partono da li'; prezzi e fondamentali di quel giorno li prepara rebuild_missing()."""
    now = pd.Timestamp(asof).normalize() if asof is not None else pd.Timestamp.today()
    df = const[["ticker", "Security", "GICS Sector", "CIK"]].merge(raw, on="ticker", how="left")

    # ── Fondamentali da EDGAR (freschi) -> calcola value/quality/growth/compression ──
    if fund is None and os.path.exists(FUNDAMENTALS_CACHE):
        fund = pd.read_csv(FUNDAMENTALS_CACHE)
    if fund is not None:
        df = compute_fundamental_factors(df, fund)
    else:
        print(f"ATTENZIONE: {os.path.basename(FUNDAMENTALS_CACHE)} mancante -> lancia "
              f"'python refresh_fundamentals.py --force'. Fondamentali assenti.")
        for col in (list(VALUE_METRICS) + list(QUALITY_METRICS) +
                    ["growth_raw", "growth_wmean", "growth_consistency",
                     "ey_current", "ey_hist_median", "pe_compression"]):
            if col not in df:
                df[col] = np.nan

    # ── Smart money: 3 componenti TRACCIABILI (colonne separate), fuse a SEGNO ──
    # Disegno tarato sui dati (un mese di test + evidenza):
    #   - VENDITE insider: ELIMINATE. Sono ormai quasi tutte programmate (10b5-1), non
    #     predicono cali (rendono come il mercato). Non entrano nel segnale.
    #   - ACQUISTI insider grandi: +1. Rari e informativi (es. RSG/Cascade, INTC).
    #     Solo il lato acquisto, sopra soglia $1M.
    #   - ANNUNCIO buyback consistente (8-K, >3% mktcap, ultimo mese): +1. L'annuncio di un
    #     nuovo programma (es. Apple $100B) ha effetto nel MESE SUCCESSIVO (pressione
    #     d'acquisto, effetto EPS). NON l'esecuzione contabile (che non discrimina).
    #   - POLITICI (House PTR): +1 compra / -1 vende, modulano il segno finale.
    # smart_money = segno(base_sign + cong_sign). Niente z-score: gia' in scala -1/0/+1.
    df["insider_net_musd"] = np.nan
    df["buyback_announce_musd"] = np.nan
    df["buyback_pct_mktcap"] = np.nan
    df["congress_net_musd"] = np.nan

    # SEGNALE_WINDOW = finestra mobile per insider/buyback: il segnale e' attivo se l'evento e'
    # avvenuto negli ultimi ~3 mesi (l'event study mostra che l'effetto matura nel trimestre).
    # Calcolato DALLO STORICO (insider_trades / buyback_history), non da un cache riscaricato.
    SIGNAL_WINDOW = 91
    _cut = now - pd.Timedelta(days=SIGNAL_WINDOW)

    # INSIDER: net $ (acquisti - vendite) degli ultimi 91gg per ticker, dallo storico.
    ins_trades = data("insider_trades.csv")
    if os.path.exists(ins_trades):
        t = pd.read_csv(ins_trades)
        t["filed_date"] = pd.to_datetime(t["filed_date"], errors="coerce")
        t["value"] = pd.to_numeric(t["value"], errors="coerce")
        rec = t[(t["filed_date"] >= _cut) & (t["filed_date"] <= now) & t["value"].notna()]
        net = rec.groupby("ticker").apply(
            lambda g: (g.loc[g["code"] == "P", "value"].sum()
                       - g.loc[g["code"] == "S", "value"].sum()) / 1e6,
            include_groups=False)
        df = df.drop(columns=["insider_net_musd"]).merge(
            net.rename("insider_net_musd"), on="ticker", how="left")
    else:
        print(f"ATTENZIONE: {ins_trades} mancante -> insider neutro.")

    # BUYBACK: annuncio piu' grande degli ultimi 91gg per ticker, dallo storico. pct = musd/mktcap.
    bb_hist = data("buyback_history.csv")
    if os.path.exists(bb_hist):
        b = pd.read_csv(bb_hist)
        b["filed_date"] = pd.to_datetime(b["filed_date"], errors="coerce")
        b = b[(b["filed_date"] >= _cut) & (b["filed_date"] <= now)]
        top = b.sort_values("amount_musd", ascending=False).drop_duplicates("ticker", keep="first")
        top = top.set_index("ticker")["amount_musd"]
        df["buyback_announce_musd"] = df["ticker"].map(top)
        df["buyback_pct_mktcap"] = df.apply(
            lambda r: (r["buyback_announce_musd"] * 1e6 / r["marketCap"])
            if pd.notna(r["buyback_announce_musd"]) and r.get("marketCap") else np.nan, axis=1)
    else:
        print(f"NOTA: {bb_hist} mancante -> buyback ignorato.")

    # CONGRESS: segnale QUALIFICATO per politico + DURATA per-politico. Ogni politico ammesso
    # (congress_stats: alpha>0, >=3 trade) pesa 1+alpha/10 (floor 1, cap 2). Il suo acquisto
    # resta segnale ATTIVO finche' e' entro il SUO best_tf (l'orizzonte in cui e' piu' forte):
    # Pelosi best_tf=3m -> il suo acquisto vale 3 mesi; un altro best_tf=1m -> vale 1 mese.
    # Leggo dallo STORICO (congress_trades.csv) e filtro ogni acquisto per il best_tf del suo
    # autore. Per ticker: MAX peso tra i politici ammessi ancora attivi che l'hanno comprato.
    df["cong_weight"] = 0.0
    df["congress_net_musd"] = df.get("congress_net_musd", 0.0)
    CONGRESS_TRADES = data("congress_trades.csv")
    TF_DAYS = {"1m": 30, "2m": 61, "3m": 91, "6m": 182}
    try:
        from src.collect import congress_stats
        # {filer: {weight, best_tf,...}}, solo ammessi; per una seduta passata COME ERANO allora (senza senno di poi)
        weights = congress_stats.filer_weights(asof=asof)
        trades = pd.read_csv(CONGRESS_TRADES)
        trades = trades[trades["type"] == "P"].copy()  # solo acquisti
        trades["filed_date"] = pd.to_datetime(trades["filed_date"], errors="coerce")
        best = {}   # ticker -> max weight tra i politici ammessi ANCORA ATTIVI
        for _, r in trades.iterrows():
            f = r["filer"]
            if f not in weights or pd.isna(r["filed_date"]):
                continue
            horizon = TF_DAYS.get(weights[f]["best_tf"], 30)
            if r["filed_date"] <= now and (now - r["filed_date"]).days <= horizon:   # entro il suo orizzonte
                tk = r["ticker"]
                best[tk] = max(best.get(tk, 0.0), weights[f]["weight"])
        for tk, w in best.items():
            df.loc[df["ticker"] == tk, "cong_weight"] = w
    except Exception as e:
        print(f"NOTA: segnale politici non applicato ({e}).")

    ins_net  = df["insider_net_musd"].fillna(0.0)
    # buyback_pct_mktcap resta calcolato ed esportato (dato utile nel CSV) ma non entra piu'
    # nel segnale: vedi la nota sulla soglia rimossa.

    # smart_money = SOMMA delle 3 componenti a segno (non sign() della somma).
    # Le componenti raramente si sovrappongono sullo stesso titolo, quindi sommarle non
    # le fa esplodere: un titolo con 1 solo segnale prende +1, uno con doppio/triplo
    # segnale prende +2/+3 e pesa quanto un fattore forte (gli altri 7 arrivano a +-3).
    #   insider_sign: +1 se acquisto netto >= $5M (le VENDITE non danno -1: escluse)
    #   buyback_sign: +1 se c'e' un annuncio nella finestra (la DIMENSIONE non conta piu':
    #                 vedi la nota su BUYBACK_MIN_PCT rimossa)
    #   cong_sign:    +1 politico compra / -1 vende
    df["insider_sign"] = np.where(ins_net >= INSIDER_BUY_MIN_MUSD, 1, 0).astype(int)
    df["buyback_sign"] = np.where(df["buyback_announce_musd"].notna(), 1, 0).astype(int)
    # cong_sign ora e' il PESO del politico ammesso (0 se nessuno / non ammesso, 1-2 se ammesso).
    df["cong_sign"]    = df["cong_weight"].fillna(0.0)
    # SHORT WARNING (BEARISH): -1 fisso se lo short e' ESPLOSO in una rilevazione FINRA recente.
    # La SOGLIA e' unica: short_signal.SPIKE_MIN (200%). L'analisi PRE-POST mostra che l'effetto
    # e' robusto solo da 200% (200-300%: -7.9%, 72% neg); sotto e' rumore. current_signal() gia'
    # applica la soglia -> qui NON rifiltro (era un 125 hardcoded ridondante e disallineabile).
    # Payoff sfavorevole -> segnale DIFENSIVO. Entra nel grezzo smart_money (da -1 a +4).
    df["short_sign"] = 0.0
    try:
        from src.collect import short_signal
        warn = short_signal.current_signal(asof=asof)   # gia' filtrato a SPIKE_MIN
        df.loc[df["ticker"].isin(warn["ticker"]), "short_sign"] = -1.0
    except Exception as e:
        print(f"NOTA: short warning non applicato ({e}).")
    # smart_money grezzo (-1 a +4): BULLISH (insider+buyback+politici) + BEARISH (short_sign).
    df["smart_money"]  = df["insider_sign"] + df["buyback_sign"] + df["cong_sign"] + df["short_sign"]

    # ── Z-score per fattore. NORMALIZZAZIONE per fattore (deciso con l'utente):
    #    value, quality -> PER SETTORE (un P/E o un margine "normale" e' diverso tra settori)
    #    momentum, low-risk, growth, upside, compression -> ASSOLUTO (una volatilita' del 37%
    #    e' rischiosa ovunque; +48% di prezzo e' +48% ovunque; evita il paradosso 'NVDA
    #    low-risk alto perche' le altre tech sono peggio').
    # UPSIDE DELLE DOPPIE CLASSI (13/11): gli analisti mettono il prezzo obiettivo su UNA classe (NWSA, FOXA) e Yahoo
    # non lo da' per l'altra (NWS, FOX), che e' proprio quella tenuta dalla deduplica (ordine alfabetico). Stessa
    # azienda (stesso CIK) -> stesso upside percentuale: se una classe non ce l'ha lo prende dall'altra, e l'obiettivo
    # si riscala sul suo prezzo. Titoli senza copertura su nessuna classe (ERIE, L) restano senza upside.
    _fill_twin_upside(df)
    value_z, quality_z = [], []
    for m, d in VALUE_METRICS.items():                          # value -> settore
        z = zscore_by_sector(df, m, d, by_sector=True); df[f"z_{m}"] = z; value_z.append(z)
    for m, d in QUALITY_METRICS.items():                        # quality -> settore
        z = zscore_by_sector(df, m, d, by_sector=True); df[f"z_{m}"] = z; quality_z.append(z)
    # Momentum EWMA (mom_ewma, calcolato in fetch_raw): somma dei rendimenti MENSILI log-additivi
    # pesati esponenzialmente verso il presente (half-life 5 mesi, ultimi 12 mesi, no skip). Sostituisce la vecchia
    # media di due orizzonti secchi 6m/12m: invece di due blocchi a peso 50/50, un decadimento
    # CONTINUO che pesa il recente piu' del vecchio (coerente con l'operativita' mensile e col
    # rischio EWMA). Gia' in scala log (additiva) -> le code lunghe (SNDK, MU) sono compresse come
    # prima. z-score ASSOLUTO con winsor leggero 1-99 (cappa l'estremo per prudenza mean-reversion,
    # tiene la scala ~+-3.7 come gli altri fattori).
    df["mom_z"] = zscore_by_sector(df, "mom_ewma", "high", by_sector=False, winsor=(0.01, 0.99))
    vol_z = zscore_by_sector(df, "volatility", "low", by_sector=False)            # assoluto
    dd_z  = zscore_by_sector(df, "max_drawdown", "high", by_sector=False)         # assoluto
    grw_z = zscore_by_sector(df, "growth_raw", "high", by_sector=False)           # assoluto
    up_z  = zscore_by_sector(df, "upside", "high", by_sector=False)               # assoluto
    comp_z = zscore_by_sector(df, "pe_compression", "high", by_sector=False)      # assoluto

    # ── Fattori compositi. VALUE = fusione 50/50 di multipli (settore) + compression (storia).
    # Due misure scorrelate della stessa "economicita'", unite in un solo fattore. Le viste di
    # dettaglio mostreranno comunque i due separati (value_multiples_z, compression_z).
    df["value_multiples_z"] = pd.concat(value_z, axis=1).mean(axis=1)
    df["compression_z"]     = comp_z
    df["value_score"]       = pd.concat([df["value_multiples_z"], df["compression_z"]],
                                        axis=1).mean(axis=1)
    df["quality_score"]     = pd.concat(quality_z, axis=1).mean(axis=1)
    df["momentum_score"]    = df["mom_z"]
    df["lowrisk_score"]     = pd.concat([vol_z, dd_z], axis=1).mean(axis=1)
    df["growth_score"]      = grw_z          # gia' include crescita pesata + consistenza (grezzo)
    df["upside_score"]      = up_z
    df["smartmoney_score"]  = df["smart_money"].astype(float)

    # 6 fattori (value fuso con compression) + smart money a segno.
    FACTORS = ["value_score", "quality_score", "momentum_score", "lowrisk_score",
               "growth_score", "upside_score", "smartmoney_score"]

    # Copertura = quanti dei 6 fattori INFORMATIVI sono disponibili (0-6). Lo smartmoney NON
    # entra: il suo 0 significa "nessun segnale", non "dato mancante".
    INFO_FACTORS = [f for f in FACTORS if f != "smartmoney_score"]   # i 6 fattori "veri"
    df["coverage"] = df[INFO_FACTORS].notna().sum(axis=1)

    # ── Profili 1-100 (percentile) dei 6 fattori INFORMATIVI ──
    # Ogni fattore -> punteggio 1-100 = posizione percentile del titolo su quel fattore.
    # 90 = "top 10% su quel fattore". Leggibili per l'utente E base dello score.
    for f in INFO_FACTORS:
        p = f.replace("_score", "_p")
        df[p] = (pd.to_numeric(df[f], errors="coerce").rank(pct=True) * 99 + 1).round(0)

    # SMART MONEY: NON percentile (si appiattirebbe a 88-100: 428 titoli a 0 -> qualsiasi segnale
    # e' gia' top-14%). Invece mappo la FORZA del segnale grezzo (smart_money) su una scala
    # espressiva: 0 -> None (nessuna barra), 1 -> 60, fino a 4 (max teorico = buyback 1 + insider 1
    # + politician 2) -> 100. Cosi' la barra distingue un politico bravo (Pelosi ~66) da un
    # buyback debole (60) da un doppio segnale (INTC ~79).
    # ── BONUS smart money = impatto DIRETTO sullo score dal grezzo smart_money (-1 a +4).
    # NIENTE piu' passaggio intermedio 0-100 (era cosmetico e fuorviante: lo smart money ha
    # logica di impatto DIVERSA dagli altri 6 fattori, che sono percentili). Il ranking espone
    # direttamente il bonus (+5..+10, 0, o -5..-1). Tre zone del grezzo:
    #   >=1  -> +5..+10 (bullish pieno; 1->+5, 4->+10)
    #   0..1 -> 0 (bullish troppo debole per contare, ma il grezzo resta tracciato).
    #   <0   -> malus lineare -1..-5 (0->-1, -1->-5): payoff sfavorevole dello short.
    # La partenza e' +5 (era +6) cosi' il bonus copre l'intervallo pieno 5-10 e il segnale
    # singolo pesa un po' meno del doppio: prima 1 e 1.5 di grezzo davano entrambi +6/+7,
    # ora si distinguono meglio. Il MALUS resta invariato (-1..-5).
    # BONUS INTERO, arrotondato per ECCESSO (verso la magnitudine del segnale): i positivi
    # verso l'alto (ceil: 7.3 -> +8), i negativi verso il basso (floor: -2.4 -> -3). Niente
    # decimali: il frontend mostra il numero secco colorato.
    SM_MAX = 4.0
    def _bonus(v):
        if v >= 1:
            return int(np.ceil(5 + (min(v, SM_MAX) - 1) / (SM_MAX - 1) * 5))   # 1->+5, 4->+10
        if v >= 0:
            return 0
        return int(np.floor(-1 + v * 4))                                       # 0->-1, -1->-5
    df["smart_bonus"] = df["smart_money"].apply(_bonus)

    # ── SCORE = MEDIA dei 6 profili 1-100 x COPERTURA + BONUS smart money ──
    # Lo smart money NON entra nella media (il suo neutro penalizzerebbe il 96% dei titoli senza
    # segnale): entra come BONUS diretto (smart_bonus). I 6 fattori "veri" sono percentili 1-100.
    INFO_P = [f.replace("_score", "_p") for f in INFO_FACTORS]      # i 6 profili
    base = df[INFO_P].mean(axis=1)                                  # media dei profili PRESENTI
    bonus = df["smart_bonus"]
    df["confidence"] = df["coverage"] / len(INFO_FACTORS)           # copertura dati (0-1)
    # SCORE = media_presenti x COPERTURA + bonus. La copertura PENALIZZA i buchi: con 5/6
    # fattori lo score e' scalato a 5/6 (-17%). Senza, un fattore mancante GONFIA la media
    # (la media ignora i NaN): SNDK, spin-off senza lowrisk, aveva 5 fattori fortissimi e
    # saliva a rank 1 proprio perche' le MANCAVA il rischio. Ora il buco costa, non premia.
    df["score"] = (base * df["confidence"] + bonus).clip(0, 100)

    # Servono almeno 5 dei 6 fattori informativi per entrare nel ranking (soglia severa,
    # decisa con l'utente: solo titoli con dati quasi completi).
    ranked = df[df["coverage"] >= 5].copy()
    excluded = df[df["coverage"] < 5]
    if len(excluded) and verbose:
        print(f"\n  Esclusi dal ranking (copertura < 5/6 fattori informativi): {len(excluded)} titoli")

    # Deduplica dual-class: GOOG/GOOGL, FOX/FOXA, NWS/NWSA sono la STESSA azienda (stesso CIK).
    # Tengo un solo ticker per azienda, cosi' il ranking non "sdoppia" un'azienda e un
    # portafoglio top-N non raddoppia l'esposizione.
    # SCELTA DETERMINISTICA = il ticker alfabeticamente PRIMO (GOOG<GOOGL, FOX<FOXA, NWS<NWSA):
    # le due classi hanno score quasi identico (differiscono solo per micro-scarti di prezzo),
    # quindi tenere "quello con score piu' alto" faceva BALLARE la scelta tra run (GOOG un
    # giorno, GOOGL il successivo) -> il portafoglio vendeva e ricomprava la stessa azienda a
    # ogni ribilancio = falso trade. L'ordine alfabetico e' stabile e indipendente dai prezzi.
    n_before = len(ranked)
    best_rank = ranked.sort_values("score", ascending=False).drop_duplicates(
        subset="CIK", keep="first").set_index("CIK")["score"]
    ranked = ranked.sort_values("ticker").drop_duplicates(subset="CIK", keep="first")
    # ma lo SCORE/posizione resta quello del migliore della coppia (non cambio il merito
    # dell'azienda solo perche' scelgo una classe diversa per l'identita')
    ranked["score"] = ranked["CIK"].map(best_rank).fillna(ranked["score"])
    ranked = ranked.sort_values("score", ascending=False).reset_index(drop=True)
    if len(ranked) < n_before and verbose:
        print(f"  Deduplicati {n_before - len(ranked)} ticker dual-class (stessa azienda)")
    ranked["rank"] = ranked.index + 1
    ranked["decile"] = pd.qcut(ranked["score"].rank(method="first"), 10, labels=False) + 1
    # score_100 = lo score stesso (gia' 0-100 = media dei 6 profili + bonus). NON un percentile:
    # cosi' il voto e' leggibile e ONESTO (NVDA 81 = fattori mediamente all'81%; EXE 57 =
    # sbilanciato). Il percentile davo 99 anche a titoli mediocri in cima -> risolto.
    ranked["score_100"] = ranked["score"].round(0)
    df = ranked

    # ── Take-profit = target consensus analisti (forward-looking, sempre >= prezzo per
    #    i titoli buoni). Il P/E storico NON entra nel TP: la sopra/sotto-valutazione vs
    #    la propria storia e' gia' catturata dal 7o fattore (compression) nello score.
    #    Mettere il P/E storico nel TP produrrebbe TP sotto il prezzo per i titoli espansi
    #    (es. FIX P/E 56 vs 26 -> TP -54%, assurdo come take-profit ma gia' penalizzato nello score).
    df["tp_price"]  = df["target_price"]
    df["tp_upside"] = (df["tp_price"] / df["price"] - 1).round(4)

    out_cols = ["rank", "ticker", "Security", "GICS Sector", "score", "score_100",
                # 6 fattori (z-score) — value fuso con compression
                "value_score", "quality_score", "momentum_score", "lowrisk_score",
                "growth_score", "upside_score", "smartmoney_score",
                # profili 1-100 (percentile) per i filtri frontend. smart money NON e' un percentile:
                # espone smart_bonus (l'impatto diretto: +6..+10 / 0 / -5..-1) e il grezzo smart_money.
                "value_p", "quality_p", "momentum_p", "lowrisk_p",
                "growth_p", "upside_p", "smart_bonus",
                # dettaglio del value fuso (le 2 componenti separate, per le viste di dettaglio)
                "value_multiples_z", "compression_z",
                # grezzi per il dettaglio
                "momentum_12m", "momentum_6m", "volatility", "max_drawdown", "growth_raw", "growth_wmean",
                "growth_consistency", "upside", "ey_current", "ey_hist_median", "pe_compression",
                "insider_net_musd", "buyback_announce_musd", "buyback_pct_mktcap",
                "congress_net_musd", "insider_sign", "buyback_sign", "cong_sign", "cong_weight", "short_sign", "smart_money",
                "price", "target_price", "tp_price",
                "tp_upside", "n_analysts", "trailingPE", "pe_note", "priceToBook", "priceToSalesTrailing12Months",
                "returnOnEquity", "marketCap",
                "coverage", "confidence", "decile"]
    return df, out_cols



REBUILT = data("ranking_rebuilt.csv")


def _fund_at_head() -> pd.DataFrame | None:
    """Fondamentali come li conosceva l'ULTIMO giro andato in porto (la versione nell'ultimo commit): per una
    seduta saltata nessun bilancio depositato DOPO deve entrare nel suo ranking. I fondamentali cambiano solo
    con un bilancio, quindi questa e' la fotografia giusta (manca al piu' un bilancio uscito proprio nella
    seduta saltata). Senza git (o file non nel commit): i fondamentali correnti."""
    import io
    import subprocess
    from src.paths import ROOT_DIR
    try:
        rel = os.path.relpath(FUNDAMENTALS_CACHE, ROOT_DIR).replace(os.sep, "/")
        out = subprocess.run(["git", "show", f"HEAD:{rel}"], cwd=ROOT_DIR, capture_output=True, timeout=60)
        if out.returncode == 0 and out.stdout:
            return pd.read_csv(io.BytesIO(out.stdout))
    except Exception:
        pass
    return pd.read_csv(FUNDAMENTALS_CACHE) if os.path.exists(FUNDAMENTALS_CACHE) else None


def _raw_asof(raw: pd.DataFrame, prices: pd.DataFrame, day: pd.Timestamp) -> pd.DataFrame:
    """Dati di mercato di una seduta PASSATA: fattori di prezzo dal cache tagliato a quel giorno; prezzo e
    capitalizzazione di quel giorno; upside = prezzo obiettivo degli analisti (Yahoo da' solo quello di
    oggi: in pochi giorni cambia poco) sul prezzo di quel giorno."""
    cut = prices[prices.index <= day]
    rows = []
    for _, r in raw.iterrows():
        rec = r.to_dict()
        tk = rec["ticker"]
        px, full = price_cache.series(cut, tk), price_cache.series(prices, tk)
        rec.update(_price_factors(px))
        if len(px) and len(full):
            p_d, p_last = float(px.iloc[-1]), float(full.iloc[-1])
            if rec.get("marketCap") and p_last:
                rec["marketCap"] = rec["marketCap"] * p_d / p_last
            rec["price"] = p_d
            tgt = rec.get("target_price")
            rec["upside"] = (tgt / p_d - 1) if (tgt and p_d and not pd.isna(tgt)) else None
        rows.append(rec)
    out = pd.DataFrame(rows)
    out["fetched_at"] = day.strftime("%Y-%m-%d")
    return out


def rebuild_missing(const: pd.DataFrame, raw: pd.DataFrame, prices: pd.DataFrame | None = None,
                    fund: pd.DataFrame | None = None, verbose: bool = True) -> list:
    """Rifa' il ranking delle sedute che hanno i PREZZI nel cache ma non il RANKING nello storico (giri non
    andati in porto: 21-24/11/2026), dalla piu' vecchia, prima di quello di oggi. Ognuna si registra in
    data/ranking_rebuilt.csv con cosa e' approssimato. Ritorna le date rifatte."""
    from src.rank import big_movers, ranking_history
    hist = ranking_history.load()
    if not len(hist):
        return []
    prices = price_cache.load() if prices is None else prices
    if not len(prices):
        return []
    last_rank, last_px = hist["date"].max(), prices.index.max()
    days = [d for d in prices.index if last_rank < d < last_px]     # l'ultima seduta e' il ranking di oggi
    if not days:
        return []
    fund = _fund_at_head() if fund is None else fund
    done = []
    for d in days:
        ds = d.strftime("%Y-%m-%d")
        df, cols = rank(const, _raw_asof(raw, prices, d), fund, asof=d, verbose=False)
        ranking_history.append(df[cols], day=ds, verbose=False)
        try:                                  # valori grezzi dei fattori di quella seduta (pagina del titolo)
            from src.rank import factor_raw_history
            factor_raw_history.append(df, ds, verbose=False)
        except Exception as e:
            print(f"  [WARN] valori grezzi del {ds} non salvati: {e}")
        h = ranking_history.load()
        big_movers.append(h[h["date"] <= d], verbose=False)
        done.append(ds)
    old = pd.read_csv(REBUILT) if os.path.exists(REBUILT) else pd.DataFrame(columns=["date", "rebuilt_on", "note"])
    new = pd.DataFrame({"date": done, "rebuilt_on": last_px.strftime("%Y-%m-%d"),
                        "note": "ricostruito dopo: prezzi, smart money e fondamentali di quel giorno; "
                                "prezzo obiettivo analisti di " + last_px.strftime("%Y-%m-%d")})
    out = pd.concat([old[~old["date"].isin(done)], new], ignore_index=True).sort_values("date")
    out.to_csv(REBUILT, index=False)
    if verbose:
        print(f"  [RECUPERO] ranking rifatto per le sedute saltate: {done} (data/ranking_rebuilt.csv)", flush=True)
    return done


def main(no_download: bool = False):
    """
    Due modalita' (binarie, nessun 'max_age'):
      - default: scarica prezzi + fondamentali di TUTTI i titoli da yfinance, poi ranka.
        (I prezzi cambiano ogni giorno; i fondamentali cambiano solo a ogni trimestrale ma
        yfinance li da' insieme, quindi si riscaricano insieme. Il costo e' il download.)
      - no_download=True (test): NON scarica, usa il cache sp500_factor_raw.csv esistente e
        ricalcola solo il ranking. Istantaneo.
    """
    const = pd.read_csv(CONSTITUENTS)
    const["ticker"] = const["Symbol"].str.replace(".", "-", regex=False)  # BRK.B -> BRK-B
    tickers = const["ticker"].tolist()
    print(f"S&P 500 factor ranking -- {len(tickers)} titoli, {const['GICS Sector'].nunique()} settori")

    cache = load_cache()

    if no_download:
        raw = cache
        print(f"--no-download: uso il cache esistente ({len(raw)} ticker), nessun fetch.")
    else:
        today = pd.Timestamp.today().normalize()
        new = fetch_raw(tickers)
        new["fetched_at"] = today.strftime("%Y-%m-%d")
        raw = new
        raw.to_csv(RAW_CACHE, index=False)
        print(f"Scaricati {len(tickers)} ticker -> {os.path.basename(RAW_CACHE)}")

    # SEDUTE SALTATE (24/11/2026): se un giro non e' andato in porto, il price cache ha appena recuperato
    # le sedute mancanti; qui si rifa' il ranking di ognuna PRIMA di quello di oggi, cosi' lo storico (e i
    # portafogli che si ricostruiscono da li') non ha buchi.
    if not no_download:
        try:
            rebuild_missing(const, raw)
        except Exception as e:
            print(f"  [WARN] recupero sedute saltate non riuscito ({e}): restano come buchi in ranking_gaps.csv")

    df, out_cols = rank(const, raw)
    df[out_cols].to_csv(OUTPUT, index=False)
    print(f"Salvato {os.path.basename(OUTPUT)} ({len(df)} titoli rankati)")

    # STORICO: il ranking qui sopra viene SOVRASCRITTO ogni run, quindi senza questo non
    # resterebbe traccia di com'era ieri — e un titolo che sale o scende non e' ricostruibile
    # a posteriori. Append idempotente (rilanciare lo stesso giorno sostituisce, non duplica).
    try:
        from src.rank import ranking_history
        ranking_history.append(df[out_cols])
        # VALORI GREZZI dei fattori della seduta (18/12): la pagina del titolo li mostra nei tooltip anche per i giorni
        # passati. Stessa data dello storico del ranking (ultima seduta del cache prezzi). Non bloccante.
        try:
            from src.rank import factor_raw_history
            factor_raw_history.append(df, price_cache.load().index.max().strftime("%Y-%m-%d"))
        except Exception as e:
            print(f"NOTA: valori grezzi dei fattori non salvati ({e}).")
        # BIG MOVERS: dipende dallo storico appena aggiornato, quindi va dopo. E' un evento
        # datato come insider/buyback: storicizzarlo permette di misurarne l'effetto dopo.
        from src.rank import big_movers
        big_movers.append()
    except Exception as e:
        print(f"NOTA: storico ranking non aggiornato ({e}).")

    # STORICO DEGLI INGRESSI (04/12): composizione, dati di mercato (upside, prezzo obiettivo...), fondamentali
    # cambiati e pesi dei politici di QUESTA seduta in data/history/, cosi' un test o una modifica sul passato
    # riparte dagli stessi dati (input_history.inputs_on). Stessa data dello storico del ranking.
    try:
        from src.collect import input_history
        input_history.record_day(raw=raw)
    except Exception as e:
        print(f"[WARN] storico degli ingressi non aggiornato ({e}).")

    # ── Top e bottom ── (val = economicita' fusa multipli+compression)
    print("\n  TOP 20 (score = qualita' 6 fattori; TP = target consensus):")
    print(f"  {'#':<4}{'ticker':<7}{'settore':<15}{'score':>6}{'val':>5}{'qual':>5}{'mom':>5}{'risk':>5}{'grw':>5}{'ups':>5}{'sm':>4} | {'TP%':>6}")
    for _, r in df.head(20).iterrows():
        g  = r['growth_score'] if pd.notna(r['growth_score']) else 0
        u  = r['upside_score'] if pd.notna(r['upside_score']) else 0
        sm = int(r['smartmoney_score']) if pd.notna(r['smartmoney_score']) else 0
        tpu= r['tp_upside']*100 if pd.notna(r['tp_upside']) else 0
        print(f"  {r['rank']:<4}{r['ticker']:<7}{str(r['GICS Sector'])[:13]:<15}"
              f"{r['score']:>6.2f}{r['value_score']:>5.1f}{r['quality_score']:>5.1f}"
              f"{r['momentum_score']:>5.1f}{r['lowrisk_score']:>5.1f}{g:>5.1f}{u:>5.1f}{sm:>4d} | "
              f"{tpu:>5.0f}%")

    print("\n  BOTTOM 10 (da evitare/short):")
    for _, r in df.tail(10).iterrows():
        print(f"  {r['rank']:<4}{r['ticker']:<7}{str(r['GICS Sector'])[:22]:<24}{r['score']:>7.2f}")


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="S&P500 factor ranking")
    ap.add_argument("--no-download", action="store_true",
                    help="Non scarica da yfinance: usa il cache esistente e ricalcola il ranking (test)")
    args = ap.parse_args()
    main(no_download=args.no_download)
