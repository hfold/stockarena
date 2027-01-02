"""
price_cache.py — Cache incrementale dei prezzi giornalieri.

PROBLEMA che risolve: fetch_raw scaricava per ogni titolo 4 finestre di storia
(13mo/1d, 18mo/1mo, 2y/1d, 6y/1mo) ogni volta, anche per aggiungere UN solo giorno
-> ~10 min a run, indipendente da quanti giorni mancano.

SOLUZIONE: teniamo UNA matrice di prezzi giornalieri (~6 anni) in data/prices_daily.csv
(righe=date, colonne=ticker). Ogni giorno scarichiamo SOLO le chiusure nuove (da ultima
data in cache a oggi) e le appendiamo. I prezzi passati sono IMMUTABILI, quindi non vanno
mai riscaricati. Tutti i fattori (momentum, EWMA, rischio, price_by_year) si calcolano
poi da questa matrice IN MEMORIA -> zero download per il calcolo.

Le finestre mensili (18mo, 6y) si ricampionano dai giornalieri (resample month-end),
quindi un'unica serie giornaliera basta a tutto.

Refresh quotidiano: da ~10 min a ~pochi secondi (solo l'ultimo giorno x 503 titoli in
un'unica yf.download batch).
"""
import os
import time

import pandas as pd
import yfinance as yf

from src.paths import data

CACHE = data("prices_daily.csv")
OPEN_CACHE = data("prices_open_daily.csv")   # prezzi di APERTURA, popolati on-demand (vedi sotto)
HLO_CACHE = data("prices_hlo.csv")            # apertura/massimo/minimo come rapporti sulla chiusura (candele, vedi sotto)
HLO_SESSIONS = 530                            # ~2 anni + margine: quanto mostra il grafico della pagina titolo
FULL_YEARS = 6            # storia completa al primo popolamento (per la compression 6y)


def _download(tickers, start=None, period=None) -> pd.DataFrame:
    """Scarica Close giornalieri per una lista di ticker come DataFrame (colonne=ticker)."""
    kw = dict(interval="1d", auto_adjust=True, progress=False, threads=True)
    if start is not None:
        kw["start"] = start
    else:
        kw["period"] = period
    px = yf.download(list(tickers), **kw)
    if px is None or not len(px):
        return pd.DataFrame()
    # con piu' ticker yf ritorna colonne multi-index (campo, ticker); prendo Close
    if isinstance(px.columns, pd.MultiIndex):
        px = px["Close"]
    else:
        # un solo ticker: px["Close"] e' una Series -> la nomino col ticker
        px = px[["Close"]].rename(columns={"Close": list(tickers)[0]})
    px.index = pd.to_datetime(px.index).tz_localize(None)
    return px.dropna(how="all")


def _intraday_close(tickers, day: str) -> dict:
    """Ricostruisce il CLOSE di `day` dall'intraday, per tappare un buco del daily di Yahoo.

    Yahoo ogni tanto NON consolida la barra daily di una seduta (tutti i ticker a None per
    quel giorno) anche se il mercato ha scambiato — un glitch del loro feed storico che si
    risolve in qualche giorno. L'intraday di quel giorno pero' c'e': l'ULTIMA barra (15:30-16:00
    ET) chiude alle 16:00 = chiusura ufficiale (verificato: coincide col daily sui giorni sani).

    E' un FALLBACK, non la fonte: il daily consolidato resta primario (ha gli aggiustamenti
    retroattivi per dividendi/split che l'intraday non ha). Quando Yahoo consolida il daily di
    `day`, in un run successivo quel valore SOVRASCRIVE questo (l'incrementale riscarica da
    quella data, drop_duplicates keep=last). Il disallineamento intanto e' minimo (frazioni di
    %, solo per chi stacca dividendo tra `day` e oggi) e transitorio.

    Ritorna {ticker: close}. Yahoo tiene l'intraday ~730 giorni: oltre non c'e' e ritorna {}.
    """
    px = yf.download(list(tickers), start=day,
                     end=(pd.Timestamp(day) + pd.Timedelta(days=1)).strftime("%Y-%m-%d"),
                     interval="1h", auto_adjust=True, progress=False, threads=True, prepost=False)
    if px is None or not len(px):
        return {}
    close = px["Close"] if isinstance(px.columns, pd.MultiIndex) else \
        px[["Close"]].rename(columns={"Close": list(tickers)[0]})
    out = {}
    for tk in close.columns:
        s = close[tk].dropna()
        if len(s):
            out[tk] = float(s.iloc[-1])      # ultima barra = chiusura 16:00
    return out


def _single_holes(cache: pd.DataFrame, tickers: list, sedute: int = 3) -> dict:
    """{ticker: [date]} dei titoli SENZA prezzo in una delle ultime `sedute` righe mentre il resto del mercato
    ce l'ha (riga coperta >= 50%) e il titolo ha prezzi prima (non e' una colonna morta o un'IPO)."""
    if len(cache) <= sedute:
        return {}
    tail = cache.iloc[-sedute:]
    cov = tail[[t for t in tickers if t in cache.columns]].notna().mean(axis=1)
    out = {}
    for t in tickers:
        if t not in cache.columns or cache[t].iloc[:-sedute].dropna().empty:
            continue
        days = [d.strftime("%Y-%m-%d") for d in tail.index if pd.isna(tail.at[d, t]) and cov[d] >= 0.5]
        if days:
            out[t] = days
    return out


def _fill_single_holes(cache: pd.DataFrame, tickers: list, verbose: bool = True) -> pd.DataFrame:
    """BUCHI DI UN SINGOLO TITOLO nelle ultime sedute (17/11/2026: si opera davvero, un ordine all'apertura
    deciso su un prezzo vecchio e' un errore). L'incrementale riparte dall'ultima data, quindi un titolo saltato
    ieri non verrebbe piu' riscaricato: lo riprovo da solo (daily), poi con l'intraday. Chi manca ancora resta
    un buco ONESTO, segnalato da data_status (sul sito, se il titolo e' detenuto o in un ordine)."""
    holes = _single_holes(cache, tickers)
    if not holes:
        return cache
    first = min(d for v in holes.values() for d in v)
    filled = []
    for t, days in holes.items():
        vals = {}
        try:
            s = _download([t], start=first)
            vals = {d: float(s.at[pd.Timestamp(d), t]) for d in days
                    if pd.Timestamp(d) in s.index and pd.notna(s.at[pd.Timestamp(d), t])}
        except Exception:
            pass
        for d in [d for d in days if d not in vals]:
            try:
                v = _intraday_close([t], d).get(t)
                if v is not None:
                    vals[d] = v
            except Exception:
                pass
        for d, v in vals.items():
            cache.at[pd.Timestamp(d), t] = v
        if vals:
            filled.append(f"{t} {','.join(sorted(vals))}")
    if verbose:
        rest = {t: [d for d in v if pd.isna(cache.at[pd.Timestamp(d), t])] for t, v in holes.items()}
        rest = {t: v for t, v in rest.items() if v}
        print(f"  price_cache: buchi di singoli titoli {len(holes)} -> recuperati {filled or 'nessuno'}"
              f"{f', ancora senza prezzo {rest}' if rest else ''}", flush=True)
    return cache


def _sedute_mancanti(cache: pd.DataFrame, tickers: list, giorni: int = 5) -> list:
    """Giorni feriali RECENTI (ultimi `giorni` di borsa attesi, fino a _last_close) che nel
    cache mancano o sono quasi vuoti (< 50% dei ticker): candidati al fallback intraday.

    Finestra corta di proposito: il buco daily di Yahoo si consolida in pochi giorni, e
    l'intraday scade a ~730 giorni. Non ha senso ricostruire buchi vecchi (li' un buco onesto
    va bene) ne' interrogare l'intraday per sedute lontane che non ci sono piu'."""
    if not len(cache):
        return []
    last = _last_close()
    # giorni feriali attesi nella finestra [last - `giorni` borsa, last]
    attesi = pd.bdate_range(end=last, periods=giorni)
    out = []
    for d in attesi:
        if d in cache.index:
            cov = cache.loc[d, tickers].notna().sum() / max(len(tickers), 1)
            if cov >= 0.5:
                continue                      # seduta gia' piena: ok
        out.append(d.strftime("%Y-%m-%d"))
    return out


def load() -> pd.DataFrame:
    """Carica la matrice prezzi dal cache (vuota se non esiste)."""
    if os.path.exists(CACHE):
        df = pd.read_csv(CACHE, index_col=0, parse_dates=True)
        df.index = pd.to_datetime(df.index).tz_localize(None)
        return df
    return pd.DataFrame()


# ── PREZZI DI APERTURA (on-demand) ──────────────────────────────────────────────────────
# I portafogli EVENT-DRIVEN entrano/escono all'APERTURA della seduta DOPO il segnale (come
# si opera davvero: visto il segnale a mercato chiuso, si compra con un ordine all'apertura
# successiva). Serve quindi l'Open, che il cache principale (solo Close) non ha. Invece di
# duplicare tutta la logica incrementale/intraday del Close per un secondo campo, teniamo un
# cache Open PICCOLO e MIRATO: scarichiamo l'Open solo per le (ticker, data) che gli
# event-driven richiedono (poche decine di segnali), non per tutti i 500 titoli x 1500 giorni.

def load_opens() -> pd.DataFrame:
    if os.path.exists(OPEN_CACHE):
        df = pd.read_csv(OPEN_CACHE, index_col=0, parse_dates=True)
        df.index = pd.to_datetime(df.index).tz_localize(None)
        return df
    return pd.DataFrame()


def _download_open(tickers, start, end) -> pd.DataFrame:
    """Scarica gli OPEN giornalieri [start, end) per i ticker dati. Stessa forma del Close."""
    px = yf.download(list(tickers), start=start, end=end, interval="1d",
                     auto_adjust=True, progress=False, threads=True)
    if px is None or not len(px):
        return pd.DataFrame()
    if isinstance(px.columns, pd.MultiIndex):
        px = px["Open"]
    else:
        px = px[["Open"]].rename(columns={"Open": list(tickers)[0]})
    px.index = pd.to_datetime(px.index).tz_localize(None)
    return px.dropna(how="all")


def ensure_opens(pairs: list[tuple], verbose: bool = False) -> pd.DataFrame:
    """Garantisce che il cache Open contenga le (ticker, data) richieste; scarica i mancanti.
    `pairs`: lista di (ticker, 'YYYY-MM-DD'). Ritorna il cache Open aggiornato."""
    opens = load_opens()
    have = set()
    if len(opens):
        for d in opens.index:
            ds = d.strftime("%Y-%m-%d")
            for tk in opens.columns:
                if pd.notna(opens.at[d, tk]):
                    have.add((tk, ds))
    missing = [(tk, d) for tk, d in pairs if (tk, d) not in have]
    if not missing:
        return opens
    # raggruppo per ticker e scarico un range unico per ticker (meno chiamate)
    by_tk = {}
    for tk, d in missing:
        by_tk.setdefault(tk, []).append(d)
    for tk, ds in by_tk.items():
        lo, hi = min(ds), max(ds)
        end = (pd.Timestamp(hi) + pd.Timedelta(days=1)).strftime("%Y-%m-%d")
        dl = _download_open([tk], lo, end)
        if not len(dl):
            continue
        if not len(opens):
            opens = dl
        else:
            opens = opens.join(dl, how="outer", rsuffix="_new")
            if f"{tk}_new" in opens.columns:    # merge della colonna se gia' esisteva
                opens[tk] = opens[tk].fillna(opens.pop(f"{tk}_new"))
        if verbose:
            print(f"  open_cache: scaricati {len(dl)} open per {tk} ({lo}..{hi})", flush=True)
    opens = opens.sort_index()
    opens.to_csv(OPEN_CACHE)
    return opens


def ensure_opens_batch(pairs: list[tuple], verbose: bool = False) -> pd.DataFrame:
    """Come ensure_opens, ma i ticker mancanti si scaricano TUTTI INSIEME (una chiamata ogni 100 ticker, sul periodo
    che li copre tutti): l'export del conto (21/12) chiede le aperture di centinaia di titoli nei giorni di ribilancio
    e una chiamata per ticker costava minuti. Riempie solo le celle vuote del cache."""
    opens = load_opens()
    missing = [(tk, d) for tk, d in set(pairs) if _open_lookup(opens, tk, d) is None]
    if not missing:
        return opens
    tks = sorted({tk for tk, _ in missing})
    lo = min(d for _, d in missing)
    end = (pd.Timestamp(max(d for _, d in missing)) + pd.Timedelta(days=1)).strftime("%Y-%m-%d")
    got = []
    for i in range(0, len(tks), 100):
        try:
            dl = _download_open(tks[i:i + 100], lo, end)
        except Exception as e:
            print(f"  open_cache: download non riuscito ({e})")
            continue
        if len(dl):
            got.append(dl)
    if not got:
        return opens
    dl = pd.concat(got, axis=1)
    dl = dl.loc[:, ~dl.columns.duplicated()]
    opens = dl.combine_first(opens) if not len(opens) else opens.combine_first(dl)
    opens = opens.sort_index()
    opens.to_csv(OPEN_CACHE)
    if verbose:
        print(f"  open_cache: {len(missing)} aperture mancanti, scaricati {len(tks)} ticker ({lo}..{end})", flush=True)
    return opens


def _open_lookup(opens: pd.DataFrame, tk: str, date: str):
    if not len(opens) or tk not in opens.columns:
        return None
    ts = pd.Timestamp(date)
    if ts not in opens.index:
        return None
    v = opens.at[ts, tk]
    return float(v) if pd.notna(v) else None


_OPEN_TRIED = set()     # (ticker, data) gia' cercati e scaricati in questo processo: niente download ripetuti


def open_price(opens: pd.DataFrame, tk: str, date: str):
    """Open di tk alla data (string YYYY-MM-DD). Se manca nel cache lo SCARICA (una volta per processo);
    None se non esiste (seduta futura, dato assente). Prima mancava e basta: i motori scaricavano solo gli
    open degli INGRESSI, quindi chi usciva veniva venduto alla CHIUSURA del giorno d'uscita, finche' l'export
    non scaricava quell'open e il giro del giorno dopo correggeva (QUALITY: VRSK il 2/11 a 201.50 invece di
    194.74; MINVAR ed SMART LIVE idem). ensure_opens e' cercato nel modulo: next_open lo sostituisce
    per le sedute finte, e li' non si scarica nulla."""
    v = _open_lookup(opens, tk, date)
    if v is None and (tk, date) not in _OPEN_TRIED:
        _OPEN_TRIED.add((tk, date))
        try:
            v = _open_lookup(ensure_opens([(tk, date)]), tk, date)
        except Exception:
            v = None
    return v


def update(tickers: list[str], verbose: bool = True) -> pd.DataFrame:
    """Aggiorna il cache in modo INCREMENTALE e lo ritorna.

    - cache vuoto -> scarica FULL_YEARS anni per tutti (lento, 1 volta).
    - cache popolato -> scarica solo da (ultima_data + 1) a oggi (veloce) e appende.
    - ticker nuovi (non nel cache) -> scaricati con storia completa.
    """
    cache = load()
    before = cache.copy()          # per registrare i prezzi PASSATI riscritti (input_history.log_revisions)
    t0 = time.time()

    have = set(cache.columns) if len(cache) else set()
    new_tickers = [t for t in tickers if t not in have]

    # 1. Ticker nuovi (o primo popolamento): storia completa
    if new_tickers:
        if verbose:
            print(f"  price_cache: {len(new_tickers)} ticker full ({FULL_YEARS}y)...", flush=True)
        full = _download(new_tickers, period=f"{FULL_YEARS}y")
        if len(full):
            cache = full if not len(cache) else cache.join(full, how="outer")

    # 2. Aggiornamento incrementale per i ticker gia' presenti.
    # Riparto dall'ULTIMO giorno gia' in cache (non dal successivo): quel giorno potrebbe
    # essere stato salvato INTRADAY (run a mercato aperto) e va RISCARICATO per prendere la
    # chiusura ufficiale. Il drop_duplicates(keep="last") sotto lo SOVRASCRIVE col valore
    # nuovo. Cosi' un run serale corregge un eventuale prezzo intraday del mattino, e se il
    # cron salta giorni recupera tutti i mancanti (yf start e' inclusivo -> scarica fino a oggi).
    if len(cache) and have:
        last = cache.index.max()
        start = last.strftime("%Y-%m-%d")   # RISCARICA l'ultimo giorno (poteva essere intraday)
        existing = [t for t in tickers if t in have]
        if verbose:
            print(f"  price_cache: incrementale da {start} (riscarica ultimo) per {len(existing)} ticker...", flush=True)
        inc = _download(existing, start=start)
        if len(inc):
            inc = inc.reindex(columns=cache.columns)
            # SCARTA le righe VUOTE (nessun prezzo per nessun ticker). yfinance puo'
            # rispondere con l'indice delle date ma senza valori (rate limit, risposta
            # parziale, giorno non ancora consolidato): quella riga entrerebbe nel cache
            # come giorno "esistente ma vuoto" e resterebbe li'.
            # Successo su GitHub Actions il 2026-09-05: riga 2026-09-04 con copertura 0%,
            # sanity check [FAIL] "cache ultima data copertura 0% (>=90%)" -> deploy bloccato.
            vuote = inc.index[inc.notna().sum(axis=1) == 0]
            if len(vuote):
                if verbose:
                    print(f"  price_cache: scarto {len(vuote)} righe SENZA prezzi "
                          f"({', '.join(str(d.date()) for d in vuote[:3])}"
                          f"{'...' if len(vuote) > 3 else ''})", flush=True)
                inc = inc.drop(index=vuote)
        if len(inc):
            cache = pd.concat([cache, inc])
            cache = cache[~cache.index.duplicated(keep="last")].sort_index()

        # FALLBACK INTRADAY per un BUCO del daily di Yahoo. Se una seduta di borsa attesa
        # (giorno feriale <= _last_close) manca dal cache o e' quasi vuota (Yahoo non ha
        # consolidato la barra daily), la ricostruisco dall'intraday. Vedi _intraday_close.
        # Non conosco i festivi: un giorno feriale davvero chiuso semplicemente non ha intraday
        # -> _intraday_close ritorna {} e resta un buco onesto, nessun danno.
        buchi = _sedute_mancanti(cache, existing)
        for gd in buchi:
            rec = _intraday_close(existing, gd)
            # recupero solo se copre la gran parte del mercato: pochi ticker = non e' il buco
            # sistemico di Yahoo (sara' un titolo sospeso/festivo), meglio non inventare una riga
            if len(rec) >= 0.9 * len(existing):
                riga = pd.DataFrame([rec], index=[pd.Timestamp(gd)]).reindex(columns=cache.columns)
                cache = pd.concat([cache, riga])
                cache = cache[~cache.index.duplicated(keep="last")].sort_index()
                if verbose:
                    print(f"  price_cache: seduta {gd} ricostruita da intraday "
                          f"({len(rec)}/{len(existing)} ticker, daily di Yahoo bucato)", flush=True)

        cache = _fill_single_holes(cache, existing, verbose=verbose)

    # SCARTA i giorni NON ANCORA CHIUSI: un giorno di borsa e' "valido" solo se la sua chiusura
    # (16:00 ET ~ 22:00 IT) e' gia' passata. Se lo script gira a mercato aperto o troppo presto,
    # yfinance da' prezzi intraday provvisori: li scartiamo, cosi' il cache tiene solo chiusure
    # ufficiali (checkpoint SOLIDO, mai dati provvisori congelati).
    if len(cache):
        # SPLIT e glitch: yfinance li restituisce sporadicamente non aggiustati, e il
        # momentum li legge come crolli veri (APH: momentum 93 -> 2 in un giorno). Correggo
        # qui, PRIMA di salvare, cosi' tutto il resto del sistema lavora su prezzi sani.
        cache = fix_splits(cache, verbose=verbose)
        cache = cache[cache.index <= _last_close()]
        cutoff = pd.Timestamp.today().normalize() - pd.DateOffset(years=FULL_YEARS)
        cache = cache[cache.index >= cutoff]
        # STORICO (04/12): split corretti, buchi riempiti, chiusure riscritte -> data/history/price_revisions.csv
        if CACHE == data("prices_daily.csv"):          # i test con un cache finto non toccano il registro
            try:                                       # il registro non deve mai fermare il salvataggio dei prezzi
                from src.collect import input_history
                input_history.log_revisions("prices_daily", before, cache, verbose=verbose)
            except Exception as e:
                print(f"  [WARN] registro prezzi riscritti non aggiornato ({e})", flush=True)
        cache.to_csv(CACHE)
        if verbose:
            print(f"  price_cache: {cache.shape[1]} ticker x {cache.shape[0]} giorni "
                  f"(ultimo {cache.index.max().date()}) in {time.time()-t0:.0f}s", flush=True)
        if CACHE == data("prices_daily.csv"):          # candele del grafico: mai un motivo per fermare il giro
            try:
                update_hlo(list(cache.columns), verbose=verbose)
            except Exception as e:
                print(f"  [WARN] candele (apertura/massimo/minimo) non aggiornate ({e})", flush=True)
    return cache


def fix_splits(cache: pd.DataFrame, verbose: bool = True) -> pd.DataFrame:
    """Corregge i prezzi NON AGGIUSTATI per split, che yfinance restituisce sporadicamente.

    Un titolo che fa 2:1 dimezza il prezzo senza che nessuno abbia perso nulla: se la serie
    non e' aggiustata, il momentum legge -50% e il ranking impazzisce. Successo davvero:
    APH e' passata da momentum 93 a 2 il 2026-08-31, e MNST alternava 98 e 48 avanti e
    indietro (li' non uno split ma prezzi sporchi, stesso effetto).

    Riconosco lo split dal RAPPORTO: 2:1 -> ~0.50, 3:1 -> ~0.33, reverse 1:2 -> ~2.0. Un
    salto da earnings sta su 1.3-1.4 e NON viene toccato: la tolleranza stretta (+-4%) serve
    proprio a non "correggere" movimenti di prezzo veri.
    Correzione: tutta la storia PRIMA del salto viene riscalata, cosi' la serie diventa
    continua e i rendimenti passati restano quelli giusti.
    """
    RATIOS = [(0.5, "2:1"), (1 / 3, "3:1"), (0.25, "4:1"), (2.0, "1:2"), (3.0, "1:3")]
    TOL = 0.04
    fixed = []

    # PRIMA i GLITCH: giorni isolati in cui il prezzo salta e TORNA INDIETRO subito (MNST
    # alternava 98 e 48 piu' volte in un mese). Non sono split — riscalarli peggiorerebbe —
    # sono letture sbagliate: si eliminano, e il valore viene interpolato dai giorni vicini.
    for tk in cache.columns:
        s = cache[tk]
        r = (s.pct_change() + 1)
        for i in range(1, len(s) - 1):
            v, nxt = r.iloc[i], r.iloc[i + 1]
            if pd.isna(v) or pd.isna(nxt):
                continue
            # sceso della meta' e risalito al doppio (o viceversa) = punto isolato sbagliato
            if (v < 0.7 or v > 1.4) and abs(v * nxt - 1) < 0.06:
                cache.iloc[i, cache.columns.get_loc(tk)] = None
                fixed.append((tk, s.index[i].date(), "glitch"))
        cache[tk] = cache[tk].interpolate(limit_area="inside")

    # SPIN-OFF / SPLIT di rapporto ARBITRARIO: per i salti ENORMI (>50%) il rapporto non e' uno
    # standard (es. Corteva 2026-10-01: spin-off di Vylor, prezzo /6.665 -> -84%). La lista RATIOS
    # sotto non li coglie. Qui interrogo yfinance t.splits per il RAPPORTO ESATTO (dato ufficiale,
    # non indovinato) e riscalo la storia PRIMA della data dello split. Solo per i titoli con un
    # salto sospetto (evita chiamate di rete inutili su tutti i 500).
    sospetti_tk = []
    for tk in cache.columns:
        r = cache[tk].pct_change() + 1
        if ((r < 0.5) | (r > 2.0)).any():          # salto >50% in un giorno
            sospetti_tk.append(tk)
    for tk in sospetti_tk:
        try:
            splits = yf.Ticker(tk).splits
        except Exception:
            continue
        if splits is None or not len(splits):
            continue
        for sd, ratio in splits.items():
            sday = pd.Timestamp(sd).tz_localize(None).normalize()
            # il salto NEL CACHE puo' cadere PRIMA della data dello split (24/11, SNDK 8:1 con data Yahoo
            # 20/11: Yahoo aveva gia' rettificato 18 e 19, il cache incrementale aveva il 17 ancora a 797$
            # e dal 18 97$) o subito dopo: lo cerco nelle sedute del cache entro 10 giorni dalla data
            if ratio <= 0 or sday <= cache.index.min() or sday > cache.index.max() + pd.Timedelta(days=10):
                continue
            s = cache[tk].dropna()
            cand = [d for d in s.index[1:] if abs((d - sday).days) <= 10]
            # verifico che il cache abbia DAVVERO il salto (non gia' rettificato): prezzo appena prima vs
            # appena dopo ~ ratio. Se gia' continuo, non tocco.
            best = None
            for d in cand:
                jump = s[s.index < d].iloc[-1] / s[d]
                err = abs(jump - ratio) / ratio
                if err <= 0.1 and (best is None or err < best[1]):
                    best = (d, err)
            if best is None:                       # il cache non ha QUESTO salto -> gia' ok
                continue
            day = best[0]
            cache.loc[cache.index < day, tk] = cache.loc[cache.index < day, tk] / ratio
            fixed.append((tk, day.date(), f"split {ratio:.3g} (yf)"))

    for tk in cache.columns:
        # un ticker puo' avere PIU' salti (MNST ne aveva 6, alternati): li correggo uno alla
        # volta ricalcolando ogni volta, perche' aggiustare il primo cambia i rapporti dopo.
        # Il cap evita cicli infiniti se una correzione non risolve.
        for _ in range(12):
            r = (cache[tk].pct_change() + 1).dropna()
            sospetti = r[(r <= 0.7) | (r >= 1.4)]
            if not len(sospetti):
                break
            corretto = False
            for day, ratio in sospetti.items():
                for target, nome in RATIOS:
                    if abs(ratio - target) / target > TOL:
                        continue
                    # riscalo TUTTO cio' che sta prima del salto: la serie diventa continua
                    # e i rendimenti passati restano quelli veri
                    cache.loc[cache.index < day, tk] = cache.loc[cache.index < day, tk] * target
                    fixed.append((tk, day.date(), nome))
                    corretto = True
                    break
                if corretto:
                    break
            if not corretto:
                break                                  # salti veri (earnings): non si toccano
    if fixed:
        _log_fixes(fixed)
    if verbose and fixed:
        print(f"  price_cache: corretti {len(fixed)} split non aggiustati: " +
              ", ".join(f"{tk} {d} ({n})" for tk, d, n in fixed[:6]) +
              ("..." if len(fixed) > 6 else ""))
    return cache


FIXES = data("price_fixes.csv")


def _log_fixes(fixed: list) -> None:
    """Registro delle correzioni (24/11): il ranking della seduta che ha letto il prezzo sbagliato e' gia'
    nello storico e non si rifa'; il test dei glitch sui percentili salta i titoli corretti qui intorno a
    quella data invece di bloccare per sempre tutti i giri (successo con SNDK il 19/11)."""
    old = pd.read_csv(FIXES) if os.path.exists(FIXES) else pd.DataFrame(columns=["ticker", "date", "kind", "found_on"])
    new = pd.DataFrame([{"ticker": t, "date": str(d), "kind": k,
                         "found_on": pd.Timestamp.now(tz="UTC").strftime("%Y-%m-%d")} for t, d, k in fixed])
    out = pd.concat([old, new], ignore_index=True).drop_duplicates(["ticker", "date", "kind"], keep="first")
    out.sort_values(["date", "ticker"]).to_csv(FIXES, index=False)


def load_fixes() -> pd.DataFrame:
    if not os.path.exists(FIXES):
        return pd.DataFrame(columns=["ticker", "date", "kind", "found_on"])
    return pd.read_csv(FIXES)


# ── CANDELE: APERTURA / MASSIMO / MINIMO (01/01/2027, chiesto dall'utente) ──────────────────────────────────────
# Il grafico della pagina titolo disegna candele (giorno / settimana / mese): servono apertura, massimo e minimo di
# ogni seduta, che il cache principale (solo Close) non ha. Si salvano come RAPPORTI SULLA CHIUSURA dello stesso
# giorno (o/c, h/c, l/c): un rapporto non cambia con gli aggiustamenti per split e dividendi, quindi resta giusto anche
# quando fix_splits riscala le chiusure passate o Yahoo rettifica la storia; il prezzo si ricostruisce moltiplicando
# per la chiusura del cache principale. Colonne "<TK>.o", "<TK>.h", "<TK>.l"; ~2 anni; incrementale come update()
# (riscarica l'ultimo giorno). Solo per il grafico: nessun calcolo dei portafogli lo usa.
# Dal 01/01/2027 anche "<TK>.v", il VOLUME (azioni scambiate, come lo da' Yahoo): barre sotto le candele.

def _hlo_frame(px: pd.DataFrame, tickers: list) -> pd.DataFrame:
    """Da un yf.download (tutti i campi) ai rapporti o/c, h/c, l/c per ticker, puliti: il massimo comprende
    apertura e chiusura, il minimo idem (Yahoo a volte li da' appena fuori per gli aggiustamenti); rapporti
    assurdi (fuori 0.5-2) diventano vuoti. Piu' il volume (.v), se Yahoo lo da'."""
    if px is None or not len(px):
        return pd.DataFrame()
    if not isinstance(px.columns, pd.MultiIndex):           # un solo ticker: colonne semplici
        px = pd.concat({f: px[[f]].rename(columns={f: tickers[0]}) for f in ("Open", "High", "Low", "Close", "Volume")
                        if f in px.columns}, axis=1)
    px.index = pd.to_datetime(px.index).tz_localize(None)
    out = {}
    c = px["Close"]
    for tk in c.columns:
        cl = c[tk]
        o, h, l = px["Open"][tk] / cl, px["High"][tk] / cl, px["Low"][tk] / cl
        h = pd.concat([h, o, pd.Series(1.0, index=cl.index)], axis=1).max(axis=1, skipna=False)
        l = pd.concat([l, o, pd.Series(1.0, index=cl.index)], axis=1).min(axis=1, skipna=False)
        bad = ~((o > 0.5) & (o < 2) & (h < 2) & (l > 0.5))
        for k, s in (("o", o), ("h", h), ("l", l)):
            out[f"{tk}.{k}"] = s.mask(bad).round(5)
        if "Volume" in px.columns.get_level_values(0):
            v = px["Volume"][tk]
            out[f"{tk}.v"] = v.where(v > 0).mask(cl.isna())
    return pd.DataFrame(out).dropna(how="all")


def load_hlo() -> pd.DataFrame:
    if os.path.exists(HLO_CACHE):
        df = pd.read_csv(HLO_CACHE, index_col=0, parse_dates=True)
        df.index = pd.to_datetime(df.index).tz_localize(None)
        return df
    return pd.DataFrame()


def _download_hlo(tickers: list, **kw) -> pd.DataFrame:
    got = []
    for i in range(0, len(tickers), 200):
        chunk = list(tickers[i:i + 200])
        px = yf.download(chunk, interval="1d", auto_adjust=True, progress=False, threads=True, **kw)
        got.append(_hlo_frame(px, chunk))
    got = [g for g in got if len(g)]
    return pd.concat(got, axis=1) if got else pd.DataFrame()


def update_hlo(tickers: list, verbose: bool = True) -> pd.DataFrame:
    """Aggiorna il cache delle candele: ticker nuovi con 2 anni, gli altri dall'ultimo giorno salvato."""
    t0 = time.time()
    hlo = load_hlo()
    # "nuovo" anche chi ha la colonna vuota (download fallito la prima volta, es. LEN il 01/01/2027): riprova i 2 anni
    # chi non ha ancora la colonna del volume (cache creato prima del 01/01/2027 sera) riscarica i 2 anni una volta
    have = {c[:-2] for c in hlo.columns if c.endswith(".o") and hlo[c].notna().any() and f"{c[:-2]}.v" in hlo.columns} \
        if len(hlo) else set()
    new = [t for t in tickers if t not in have]
    parts = []
    if new:
        parts.append(_download_hlo(new, period="2y"))
    old = [t for t in tickers if t in have]
    if old:
        parts.append(_download_hlo(old, start=hlo.index.max().strftime("%Y-%m-%d")))
    for p in parts:
        if len(p):
            hlo = p if not len(hlo) else p.combine_first(hlo)      # i valori appena scaricati hanno la precedenza
    if not len(hlo):
        return hlo
    hlo = hlo[hlo.index <= _last_close()].sort_index().tail(HLO_SESSIONS)
    hlo.to_csv(HLO_CACHE)
    if verbose:
        print(f"  price_cache: candele {sum(1 for c in hlo.columns if c.endswith('.o'))} ticker x {len(hlo)} giorni "
              f"({len(new)} nuovi) in {time.time() - t0:.0f}s", flush=True)
    return hlo


def _last_close() -> pd.Timestamp:
    """Ultima chiusura di borsa USA gia' avvenuta. Weekend: l'ultimo giorno feriale.

    Ragiona sull'ora di NEW YORK, non su quella locale: prima usava l'ora di sistema con
    l'assunzione "script schedulato in fuso IT", che vale sul PC ma NON su GitHub Actions
    (runner in UTC, 2h indietro rispetto all'Italia d'estate). Li' la chiusura di oggi
    sembrava gia' consolidata quando non lo era, e yfinance restituiva una riga vuota che
    finiva nel cache (fallimento del 2026-09-05).
    La borsa chiude alle 16:00 ET; aspetto le 16:30 ET di margine per il consolidamento
    dei dati su yfinance.

    NB non conosce i festivi, e va bene: se indica un giorno di borsa chiusa, semplicemente
    non c'e' nulla da tagliare (quel giorno non esiste nel cache). Serve solo a NON far
    entrare prezzi intraday provvisori."""
    now = pd.Timestamp.now(tz="America/New_York")
    last = now.normalize().tz_localize(None)
    if now.hour < 16 or (now.hour == 16 and now.minute < 30):
        last = last - pd.Timedelta(days=1)      # chiusura di oggi non ancora consolidata
    while last.weekday() >= 5:                    # sab/dom -> venerdi
        last = last - pd.Timedelta(days=1)
    return last


def series(cache: pd.DataFrame, ticker: str) -> pd.Series:
    """Serie di prezzi giornalieri di un ticker (droppa i NaN), vuota se assente."""
    if ticker not in cache.columns:
        return pd.Series(dtype=float)
    return cache[ticker].dropna()
