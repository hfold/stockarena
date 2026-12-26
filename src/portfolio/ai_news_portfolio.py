"""
ai_news_portfolio.py — Portafogli EVENT-DRIVEN sul NEWS SCORE dell'LLM (forward test dal vivo).

Due portafogli, stesso motore e stesso segnale (+2), regole d'ingresso e holding diversi (CONFIGS):
  ainews      AI NEWS: +2 su un titolo detenuto da un portafoglio in utile, hold 10 sedute
  aievents    AI SHAREHOLDER (era AI EVENTS, rinominato l'08/11): +2 su una societa' S&P che ha depositato un 8-K RILEVANTE NON di risultati
              (accordi, acquisizioni, ristrutturazioni, cambi al vertice, comunicazioni agli investitori),
              qualsiasi titolo, hold 10 sedute. Gli eventi fuori dalle trimestrali che il sistema non ha
              gia' scelto per altre ragioni (deciso dall'utente: stessa logica degli altri, live subito).
  aimovers    AI MOVERS: +2 su un BIG MOVER dell'ultima seduta, qualsiasi driver, detenuto o no, hold 10
              sedute. Il balzo dei fattori (anche growth, smart money...) confermato dalle notizie.
  aireported  AI POST EARNING: +2 il giorno DOPO la trimestrale (ruolo "reported" della pagina NEWS:
              report dell'ultima giornata di borsa), su QUALSIASI titolo seguito, hold 20 sedute. Dopo
              una sorpresa sugli utili il titolo tende a continuare per settimane (post-earnings drift):
              per questo un holding piu' lungo di AI NEWS.

Il segnale e' lo score delle notizie di src.brief.news_score (gpt-oss-120b legge SOLO le notizie del
giorno su ogni titolo seguito e da' -2..+2). Nessun backtest possibile: lo score esiste solo da quando
lo calcoliamo, quindi il portafoglio parte LIVE il giorno del primo score.

AI NEWS in dettaglio:
  INGRESSO: il titolo ha news score +2 (fatto rilevante chiaramente positivo) E, quel giorno, e'
            detenuto da almeno un portafoglio con rendimento REAL POSITIVO (dalla pagina NEWS di quel
            giorno: cosa si sapeva allora, niente look-ahead). Il filtro riduce l'operativita' e tiene
            i titoli che il sistema ha gia' scelto per altre ragioni in strategie che stanno funzionando.
  PREZZO:   apertura della prima seduta DOPO la raccolta delle notizie. Il cron gira all'01:15 UTC,
            prima dell'apertura americana (13:30 UTC): si compra all'open di quel giorno. Se lo score e'
            stato calcolato a mercato gia' aperto (un run a mano), si compra la seduta dopo.
  USCITA:   dopo HOLD sedute. Un nuovo +2 mentre il titolo e' dentro RINNOVA il timer (il segnale si
            e' ripetuto: niente vendita e riacquisto). Dopo l'uscita puo' rientrare su un nuovo +2.
  PESO:     equal-weight fisso POSITION_EUR, posizioni illimitate, cuscinetto di cash come gli altri
            event-driven (le vendite finanziano i prossimi ingressi).

HOLD = 10 sedute (2 settimane): la letteratura sul sentiment delle notizie trova un effetto breve
(giorni), ma un holding di pochi giorni moltiplicherebbe le operazioni. Da rivedere con l'event study.

DAL 30/10/2026 il segnale sono gli ASPETTI letti dai COMUNICATI UFFICIALI (8-K su EDGAR,
src.brief.release_score), non piu' dalle notizie (troppo rumore, deciso con l'utente). Entra chi ha
'passes' = nessun aspetto negativo e almeno un +1. Lo storico dal 26/10 e' stato rivalutato tutto cosi'.
Rigenerato da zero a ogni run da data/release_scores.csv + web/daily/ (idempotente).

Uso:  python -m src.portfolio.ai_news_portfolio
"""
import json
import os

import pandas as pd

from src.paths import data, ROOT_DIR
from src.rank import price_cache

BENCHMARK = "SPY"
START = "2026-10-26"          # primo giorno con il news score
POSITION_EUR = 2000.0
CAPITAL0 = 10000.0
SCORE_MIN = 2
US_OPEN_UTC = "13:30"         # apertura NYSE in UTC (ora legale USA; d'inverno 14:30: margine prudente)
SCORES = data("release_scores.csv")     # aspetti dai COMUNICATI 8-K (src.brief.release_score, dal 30/10)
DAILY_DIR = os.path.join(ROOT_DIR, "web", "daily")


# portafogli che NON contano come "detenuto" (08/11: BIG MOVERS non pubblicato; 6 ingressi su 35 venivano solo da li').
# Vale anche sulle giornate passate, i cui file della pagina NEWS lo elencano ancora tra i detentori.
# + i portafogli AI (08/11): KLAC entrava il 29/10 perche' "detenuto da AI NEWS" (la pagina NEWS di quel giorno era
# stata rigenerata dopo l'ingresso): un portafoglio AI non deve qualificare se stesso ne' gli altri AI
IGNORE_HELD = {"bigmovers", "ainews", "aireported", "aievents", "aimovers"}


def _held_positive(tk, roles, real):
    held = [p for p in ((roles.get(tk) or {}).get("held") or []) if p not in IGNORE_HELD]
    return any((real.get(pid) or 0) > 0 for pid in held)


def _reported(tk, roles, real):
    return bool((roles.get(tk) or {}).get("reported"))


def _event_8k(tk, roles, real):
    """8-K rilevante NON di risultati (accordi, acquisizioni, cambi al vertice, comunicazioni agli
    investitori...): chi ha depositato anche i risultati (2.02) e' in AI POST EARNING."""
    r = roles.get(tk) or {}
    return bool(r.get("filing")) and not r.get("reported")


def _mover(tk, roles, real):
    """Big mover dell'ultima seduta (1d o 5d, QUALSIASI driver), detenuto o no: il balzo dei fattori
    confermato da una notizia forte."""
    return bool((roles.get(tk) or {}).get("mover"))


def _guidance_or_capital(aspects: dict) -> bool:
    """AI POST EARNING (dal 30/10, deciso con l'utente): oltre a nessun aspetto negativo, il comunicato deve
    avere una GUIDANCE (alzata o confermata: +1 o 0) E un CAPITAL RETURN +1 (buyback nuovo, dividendo
    aumentato). Battere le stime da solo dice poco: sui comunicati del 26-30/10 i promossi con solo gli utili
    (o utili + un accordo) hanno reso come lo SPY (35 titoli, -0.3%); con guidance OPPURE capitale +3.0% su 93
    titoli, con guidance E capitale +2.7% su 16 (88% positivi): stesso rendimento con un sesto delle posizioni
    (l'utente: troppe posizioni). Storico Yahoo 2022-26: la sola sorpresa sugli utili, comprata all'apertura
    dopo il report, rende come lo SPY a 20 sedute. Una settimana sola: da rivedere con l'event study."""
    return aspects.get("guidance") in (1, 0) and aspects.get("capital_return") == 1


def _two_of_three(aspects: dict) -> bool:
    """AI CONVICTION, id ainews (era AI NEWS, rinominato l'08/11) (dal 08/11, deciso con l'utente: "troppe posizioni"): almeno 2 su 3 tra UTILI, GUIDANCE e CAPITAL
    RETURN a +1 (oltre a nessun aspetto negativo). Toglie i promossi per i soli utili sopra le stime (MSFT, AAPL, MA,
    ACGL tre volte...). Dal 26/10 al 06/11: 28 ingressi -> 11, 22 posizioni aperte -> 9, REAL +1.7% -> +2.4%
    (due settimane: conta la riduzione delle posizioni, non il rendimento). 3 su 3: solo 3 ingressi, scartato."""
    return sum(1 for k in ("earnings", "guidance", "capital_return") if aspects.get(k) == 1) >= 2


def _core_positive(aspects: dict) -> bool:
    """AI SHAREHOLDER, id aievents (dal 08/11, deciso con l'utente): entra solo un 8-K con un +1 su CAPITAL RETURN, GUIDANCE o UTILI.
    Accordi, passaggi regolatori e management non sono un motivo per comprare: per chi compra un'acquisizione l'effetto
    e' incerto, chi viene comprato e' agganciato al prezzo dell'offerta. Dal 27/10: AMAT (quota in Besi, -10.8% su SPY)
    e VLO (acquisizione, -8.6%) erano i due casi peggiori; REAL -5.3% -> +0.5%. Di fatto restano gli annunci di
    buyback e aumenti di dividendo fuori dalla trimestrale (LRCX, ACGL, FIX il 6/11)."""
    return any(aspects.get(k) == 1 for k in ("capital_return", "guidance", "earnings"))


_BM = None


def _jump_5d(snap: dict, tk: str) -> bool:
    """AI MOVERS (dal 08/11, deciso con l'utente): vale solo il balzo di score visibile sulle 5 SEDUTE (da solo o insieme
    a quello di 1 seduta). Il balzo di una sola seduta, che sulla settimana sparisce, e' spesso un salto del prezzo:
    dal 28/10 i 9 titoli "solo 1 seduta" hanno fatto -2.4% su SPY, quelli in entrambe le finestre +3.9% (11 titoli,
    regola 2 su 3). Seduta = market_asof della pagina NEWS del segnale (archivio data/big_movers.csv)."""
    global _BM
    if _BM is None:
        try:
            _BM = pd.read_csv(data("big_movers.csv"))
        except Exception:
            _BM = pd.DataFrame(columns=["date", "ticker", "window"])
    asof = snap.get("market_asof")
    return bool(((_BM["ticker"] == tk) & (_BM["date"] == asof) & (_BM["window"] == "5d")).any())


CONFIGS = {
    "ainews": {"hold": 10, "qualifies": _held_positive, "aspects_ok": _two_of_three},   # sedute di borsa
    "aireported": {"hold": 20, "qualifies": _reported, "aspects_ok": _guidance_or_capital},
    "aievents": {"hold": 10, "qualifies": _event_8k, "aspects_ok": _core_positive},
    "aimovers": {"hold": 10, "qualifies": _mover, "aspects_ok": _two_of_three, "signal_ok": _jump_5d},   # 2 su 3 dal 08/11 (33 -> 20 posizioni)
}


def signals(pid: str = "ainews") -> pd.DataFrame:
    """Segnali qualificati: (day, ticker, generated) con score +2 che passano la regola del portafoglio."""
    qualifies = CONFIGS[pid]["qualifies"]
    aspects_ok = CONFIGS[pid].get("aspects_ok")              # condizione in piu' sugli aspetti (AI POST EARNING)
    if not os.path.exists(SCORES):
        return pd.DataFrame(columns=["day", "ticker", "generated"])
    s = pd.read_csv(SCORES)
    # SEGNALE: col metodo a aspetti (news_score, dal 29/10) entra chi ha 'passes' = nessun aspetto negativo
    # e almeno un +1; i giorni valutati col metodo vecchio (method vuoto) restano sul voto +2
    new = s["method"].isin(["aspects-v1", "release-v1"]) if "method" in s.columns else pd.Series(False, index=s.index)
    passes = s["passes"].astype(str).str.lower().eq("true") if "passes" in s.columns else pd.Series(False, index=s.index)
    s = s[((new & passes) | (~new & (s["score"] >= SCORE_MIN))) & (s["day"] >= START)]
    out = []
    for day, g in s.groupby("day"):
        p = os.path.join(DAILY_DIR, f"{day}.json")
        if not os.path.exists(p):
            continue
        snap = json.load(open(p, encoding="utf-8"))
        real = {x["id"]: x.get("real") for x in snap.get("portfolios", [])}
        roles = snap.get("roles") or {}
        gen = snap.get("generated") or f"{day}T00:00:00Z"
        for r in g.itertuples():
            if aspects_ok is not None:
                asp = json.loads(r.aspects) if isinstance(getattr(r, "aspects", None), str) else {}
                if not aspects_ok(asp):
                    continue
            sig_ok = CONFIGS[pid].get("signal_ok")              # condizione sulla giornata (es. finestra del balzo)
            if qualifies(r.ticker, roles, real) and (sig_ok is None or sig_ok(snap, r.ticker)):
                # momento in cui lo score e' NOTO = quando e' stato CALCOLATO (scored_at). Non l'orario della
                # pagina NEWS: si riscrive a ogni nuovo export (il 28/10 rigenerata alle 22:30 aveva spostato
                # al 29 tutti gli ingressi del 28, con lo score fatto alle 07:04). Riserva: l'orario della pagina.
                sa = getattr(r, "scored_at", None)
                known = str(sa) if pd.notna(sa) and str(sa) else gen
                out.append({"day": day, "ticker": r.ticker, "generated": known})
    return pd.DataFrame(out, columns=["day", "ticker", "generated"])


def _entry_index(sedute: list, generated: str) -> int | None:
    """Prima seduta il cui OPEN e' dopo il momento in cui lo score era noto."""
    g = pd.Timestamp(generated).tz_localize(None) if pd.Timestamp(generated).tzinfo is None \
        else pd.Timestamp(generated).tz_convert("UTC").tz_localize(None)
    for i, d in enumerate(sedute):
        open_ts = pd.Timestamp(f"{d.strftime('%Y-%m-%d')} {US_OPEN_UTC}")
        if open_ts > g:
            return i
    return None


def build_state(pid: str = "ainews", allow=None, start: str = START) -> dict:
    """allow(signal_date, ticker) -> bool (25/12, AI SHAREHOLDER CLAUDE): i segnali restano quelli del motore; un titolo non
    tenuto che non passa non entra. signal_date = la seduta prima dell'ingresso (il comunicato e' letto la notte, si compra
    all'apertura dopo): la valutazione deve essere scritta prima di quell'apertura. Il rinnovo di chi e' gia' dentro non si
    rivaluta. start: prima seduta simulata. Lo stato registra i giri in `rounds` (segnale, ingresso, candidati, comprati)."""
    HOLD = CONFIGS[pid]["hold"]
    cache = price_cache.load()
    if not len(cache):
        raise RuntimeError("price cache vuoto: rigenera il cache prima di costruire il portfolio")
    sedute = list(cache.index)

    def px_on(tk, i):
        if tk not in cache.columns or i < 0 or i >= len(sedute):
            return None
        v = cache.iat[i, cache.columns.get_loc(tk)]
        return float(v) if pd.notna(v) else None

    sig = signals(pid)
    # segnale -> seduta d'ingresso; i segnali la cui seduta non e' ancora nel cache aspettano
    sig["i"] = [_entry_index(sedute, g) for g in sig["generated"]]
    sig = sig.dropna(subset=["i"]).astype({"i": int}).sort_values(["i", "ticker"])
    sig = sig[[sedute[i].strftime("%Y-%m-%d") >= start for i in sig["i"]]] if len(sig) else sig
    need = [(r.ticker, sedute[r.i].strftime("%Y-%m-%d")) for r in sig.itertuples()]
    opens = price_cache.ensure_opens(need) if need else price_cache.load_opens()

    def open_on(tk, i):
        if i < 0 or i >= len(sedute):
            return None
        o = price_cache.open_price(opens, tk, sedute[i].strftime("%Y-%m-%d"))
        return o if o is not None else px_on(tk, i)

    # posizioni: lista di "giri" per titolo (puo' rientrare dopo l'uscita); un +2 mentre e' dentro
    # sposta l'uscita a HOLD sedute dalla seduta di quel segnale
    trades = []                       # {ticker, entry_idx, exit_idx, shares, buy_price, buy_date}
    open_by_tk = {}
    rounds = {}                       # seduta d'ingresso -> giro
    for r in sig.itertuples():
        cur = open_by_tk.get(r.ticker)
        if cur is not None and r.i < cur["exit_idx"]:
            cur["exit_idx"] = max(cur["exit_idx"], r.i + HOLD)       # rinnovo
            continue
        if r.i < 1:
            continue
        sd = sedute[r.i - 1].strftime("%Y-%m-%d")
        rd = rounds.setdefault(r.i, {"signal": sd, "entry": sedute[r.i].strftime("%Y-%m-%d"), "candidates": [], "bought": []})
        if r.ticker in rd["candidates"]:
            continue
        rd["candidates"].append(r.ticker)
        if allow is not None and not allow(sd, r.ticker):
            continue
        rd["bought"].append(r.ticker)
        p = open_on(r.ticker, r.i)
        if not p:
            continue
        t = {"ticker": r.ticker, "entry_idx": r.i, "exit_idx": r.i + HOLD, "shares": POSITION_EUR / p,
             "buy_price": p, "buy_date": sedute[r.i].strftime("%Y-%m-%d")}
        trades.append(t)
        open_by_tk[r.ticker] = t
    exit_need = [(t["ticker"], sedute[t["exit_idx"]].strftime("%Y-%m-%d")) for t in trades
                 if t["exit_idx"] < len(sedute)]
    if exit_need:
        opens = price_cache.ensure_opens(exit_need)

    bser = price_cache.series(cache, BENCHMARK)
    start_i = next((i for i, d in enumerate(sedute) if d >= pd.Timestamp(start)), len(sedute))
    history = []
    realized_cum = cash = 0.0
    for i in range(start_i, len(sedute)):
        d = sedute[i].strftime("%Y-%m-%d")
        for t in trades:                                  # uscite all'open: il ricavato va nel cash
            if t["exit_idx"] == i:
                p = open_on(t["ticker"], i) or px_on(t["ticker"], i - 1) or t["buy_price"]
                cash += t["shares"] * p
                realized_cum += t["shares"] * p - POSITION_EUR
        flow = 0.0
        for t in trades:                                  # ingressi: prima dal cash, poi capitale fresco
            if t["entry_idx"] == i:
                coperto = min(cash, POSITION_EUR)
                cash -= coperto
                flow += POSITION_EUR - coperto
        aperte = [t for t in trades if t["entry_idx"] <= i < t["exit_idx"]]
        holds, val = [], cash
        for t in aperte:
            p = px_on(t["ticker"], i) or t["buy_price"]
            val += t["shares"] * p
            holds.append({"ticker": t["ticker"], "shares": round(t["shares"], 6), "price": round(p, 4),
                          "buy_price": round(t["buy_price"], 4)})
        bp = bser[bser.index <= sedute[i]]
        bp = float(bp.iloc[-1]) if len(bp) else None
        point = {"date": d, "value": round(val, 2), "invested": round(POSITION_EUR * len(aperte), 2), "realized": round(realized_cum, 2),
                 "cash": round(cash, 2), "holdings": sorted(holds, key=lambda x: -x["shares"] * x["price"]),
                 "bench": round(bp, 4) if bp else None, "bench_ticker": BENCHMARK}
        if flow:
            point["flow"] = round(flow, 2)
        history.append(point)

    last_i = len(sedute) - 1
    pos_out = {t["ticker"]: {"shares": t["shares"], "buy_price": t["buy_price"], "buy_date": t["buy_date"],
                             "last_price": px_on(t["ticker"], last_i) or t["buy_price"]}
               for t in trades if t["entry_idx"] <= last_i < t["exit_idx"]}
    return {"capital0": CAPITAL0, "cash": round(cash, 2), "positions": pos_out, "history": history,
            "rounds": [rounds[k] for k in sorted(rounds)],
            "_last_val": history[-1]["value"] if history else 0.0, "last_rebalance": None}


def main():
    for pid in CONFIGS:
        st = build_state(pid)
        with open(data(f"portfolio_state_{pid}.json"), "w") as f:
            json.dump(st, f, indent=2)
        print(f"[{pid}] stato ricostruito: {len(st['history'])} sedute, {len(st['positions'])} posizioni aperte")


if __name__ == "__main__":
    main()
