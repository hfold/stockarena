"""
next_open.py — Cosa faranno i portafogli all'APERTURA della prossima seduta (ingressi e uscite).

Metodo UNICO per tutti, senza ricopiare le regole di ogni strategia: aggiungo al cache prezzi una
seduta FINTA (il prossimo giorno lavorativo, prezzi = ultima chiusura), ricostruisco ogni portafoglio
in memoria con il suo motore vero e confronto le posizioni con quelle di oggi:
  - nuovi titoli  -> COMPRA all'open (ingressi event-driven, o ribilancio se la seduta e' la prima
                     del mese: il segnale e' il ranking dell'ultima seduta, gia' noto)
  - titoli spariti -> VENDE all'open (timer scaduto, segnale spento, fuori dal ranking)
I prezzi finti servono solo a far girare i motori: nessun prezzo della seduta finta viene salvato.
Le seduta finta ignora i festivi di borsa: in quel caso l'operazione slitta alla seduta vera dopo.

Se il run e' a mercato gia' aperto (o chiuso ma prima del cron), le sedute finte sono piu' d'una: fino
alla prossima apertura vera (_pending_sessions); ogni operazione porta la data della sua seduta.

Scrive data/next_open.json {pid: {"date", "asof", "buy": [{ticker, date, why, noprice?}], "sell": [{ticker, date, noprice?}]}}
(asof = seduta del cache su cui sono calcolati; noprice = il titolo non ha il prezzo di quella seduta); export_portfolio lo mostra
nel riquadro NEXT OPEN di ogni portafoglio. Per i portafogli AI aggiunge il fatto che ha
generato il +2 (data/news_scores.csv).

Uso:  python -m src.portfolio.next_open
"""
import importlib
import json
import os

import pandas as pd

from src.paths import data, WEB_DIR
from src.rank import price_cache

OUT = data("next_open.json")

# pid -> come ricostruirlo (modulo, funzione, argomenti). Gli stessi motori dei run giornalieri.
BUILDERS = {
    "core": ("src.portfolio.rebuild_rebal", "rebuild", {"pid": "core"}),
    "aggressive": ("src.portfolio.rebuild_rebal", "rebuild", {"pid": "aggressive"}),
    "smartmoney": ("src.portfolio.rebuild_rebal", "rebuild", {"pid": "smartmoney"}),
    "smartdef": ("src.portfolio.rebuild_rebal", "rebuild", {"pid": "smartdef"}),
    "smartdip": ("src.portfolio.smart_dip_portfolio", None, None),
    "balanced_dip": ("src.portfolio.balanced_dip_portfolio", None, None),
    "bigmovers": ("src.portfolio.big_movers_portfolio", "build_state", {}),
    "smartevent": ("src.portfolio.smart_event_portfolio", "build_state", {}),
    "postearning": ("src.portfolio.post_earning_portfolio", "build_state", {}),
    "contrarian": ("src.portfolio.contrarian_portfolio", "build_state", {}),
    "contrarian_aggr": ("src.portfolio.contrarian_aggressive_portfolio", "build_state", {}),
    "momdrop": ("src.portfolio.momentum_drop_portfolio", "build_state", {}),
    "minvar": ("src.portfolio.minvar_portfolio", "build_state", {}),
    "regime": ("src.portfolio.regime_portfolio", "build_state", {}),
    "regime_dip": ("src.portfolio.regime_dip_portfolio", "build_state", {}),
    "quality": ("src.portfolio.quality_portfolio", "build_state", {}),
    "longterm": ("src.portfolio.longterm_portfolio", "build_state", {}),
    "longterm_all": ("src.portfolio.longterm_portfolio", "build_state", {"pid": "longterm_all"}),
    "sectoretf": ("src.portfolio.sector_etf_portfolio", "build_state", {}),
    "etfrebound": ("src.portfolio.etf_rebound_portfolio", "build_state", {}),
    "sectorrebound": ("src.portfolio.sector_rebound_portfolio", "build_state", {}),
    "sectorreboundlr": ("src.portfolio.sector_rebound_defensive_portfolio", "build_state", {}),
    "cyberrebound": ("src.portfolio.cyber_rebound_portfolio", "build_state", {}),
    "sectorreboundclaude": ("src.portfolio.sector_rebound_claude_portfolio", "build_state", {}),
    "momentumpullbackclaude": ("src.portfolio.momentum_pullback_claude_portfolio", "build_state", {}),
    "qualityclaude": ("src.portfolio.quality_claude_portfolio", "build_state", {}),
    "postearningclaude": ("src.portfolio.post_earning_claude_portfolio", "build_state", {}),
    "regimeclaude": ("src.portfolio.sector_momentum_value_claude_portfolio", "build_state", {}),
    "aggressiveclaude": ("src.portfolio.strong_momentum_claude_portfolio", "build_state", {}),
    "contrarianclaude": ("src.portfolio.contrarian_claude_portfolio", "build_state", {}),
    "regimedipclaude": ("src.portfolio.sector_momentum_dip_claude_portfolio", "build_state", {}),
    "aieventsclaude": ("src.portfolio.ai_shareholder_claude_portfolio", "build_state", {}),
    "claudeblend": ("src.portfolio.claude_blend_portfolio", "build_state", {}),
    "etoroplan": ("src.portfolio.etoro_plan_portfolio", "build_state", {}),
    "best4": ("src.portfolio.claude_blend_portfolio", "build_state", {"pid": "best4"}),
    "multimom": ("src.portfolio.multi_asset_portfolio", "build_state", {}),
    "trendfollow": ("src.portfolio.trend_following_portfolio", "build_state", {}),
    "ainews": ("src.portfolio.ai_news_portfolio", "build_state", {"pid": "ainews"}),
    "aireported": ("src.portfolio.ai_news_portfolio", "build_state", {"pid": "aireported"}),
    "aievents": ("src.portfolio.ai_news_portfolio", "build_state", {"pid": "aievents"}),
    "aimovers": ("src.portfolio.ai_news_portfolio", "build_state", {"pid": "aimovers"}),
}


def _build(pid: str) -> dict:
    mod_name, fn, kw = BUILDERS[pid]
    mod = importlib.import_module(mod_name)
    if fn is None:                       # varianti di rebuild_rebal con spec/dip propri (smartdip, balanced_dip)
        from src.portfolio.rebuild_rebal import rebuild
        return rebuild(mod.PID, spec=mod.SPEC, dip_days=mod.DIP_DAYS, order=getattr(mod, "ORDER", "score"))
    return getattr(mod, fn)(**kw)


def _pending_sessions(cache_last: pd.Timestamp, now: pd.Timestamp = None) -> list:
    """Sedute non ancora nel cache fino alla PROSSIMA APERTURA vera: il cache arriva all'ultima chiusura
    salvata, ma a mercato aperto (o dopo la chiusura, prima del run) la seduta di oggi e' gia' iniziata e
    un segnale noto ora entra alla seduta dopo (score del 27 alle 16:12 UTC -> ingresso il 28)."""
    from src.portfolio.ai_news_portfolio import US_OPEN_UTC
    now = now if now is not None else pd.Timestamp.now(tz="UTC").tz_localize(None)
    out, d = [], cache_last
    while True:
        d = d + pd.offsets.BDay(1)
        out.append(d)
        if pd.Timestamp(f"{d:%Y-%m-%d} {US_OPEN_UTC}") > now:
            return out


def _with_fake_sessions(n: int, dates: list):
    """Contesto: il cache prezzi ha `n` sedute in piu' (prezzi = ultima chiusura) e gli open non si
    scaricano (le sedute non esistono ancora). Ripristina tutto all'uscita."""
    real_load, real_ensure = price_cache.load, price_cache.ensure_opens
    cache = real_load()
    fake = pd.concat([cache] + [cache.iloc[[-1]].set_axis([d]) for d in dates[:n]])

    class Ctx:
        def __enter__(self):
            price_cache.load = lambda *a, **k: fake.copy()
            price_cache.ensure_opens = lambda *a, **k: price_cache.load_opens()
            return self

        def __exit__(self, *exc):
            price_cache.load, price_cache.ensure_opens = real_load, real_ensure
    return Ctx()


def _events() -> dict:
    """{ticker: fatto principale} dell'ultimo news score, per spiegare gli ingressi AI."""
    p = data("release_scores.csv")              # aspetti dai comunicati 8-K (src.brief.release_score)
    if not os.path.exists(p):
        return {}
    s = pd.read_csv(p).sort_values("day")
    out = {}
    for r in s.itertuples():
        if getattr(r, "method", None) in ("release-v1", "aspects-v1"):
            # aspetti (8-K o notizie): SOLO aspetto e voto, prima i positivi (perche' e' entrato) e poi i neutri
            # (cosa non ha pesato). I dettagli del comunicato (citazioni, numeri) restano nella pagina NEWS
            # SCORE: in NEXT OPEN erano troppo lunghi (chiesto dall'utente il 30/10)
            if str(getattr(r, "passes", "")).lower() == "true" and isinstance(getattr(r, "aspects", None), str):
                asp = sorted(json.loads(r.aspects).items(), key=lambda kv: -kv[1])
                out[r.ticker] = ", ".join(f"{k.replace('_', ' ')} {v:+d}" for k, v in asp)
        elif pd.notna(r.key_event) and r.score == 2:
            out[r.ticker] = r.key_event
    return out


# MOTIVO D'INGRESSO dei portafogli non AI: i valori del ranking dell'ultima chiusura su cui la strategia
# decide (gli ingressi alla prossima apertura vengono da quel ranking). Fattori 1-100, smart money come bonus.
FACT = {"value": "val", "quality": "qual", "momentum": "mom", "lowrisk": "risk", "growth": "grw", "upside": "ups"}
WHY_KEYS = {
    "core": ["value", "quality", "momentum", "lowrisk", "growth", "upside"],
    "balanced_dip": ["value", "quality", "momentum", "lowrisk", "growth", "upside"],
    "aggressive": ["quality", "momentum", "growth", "upside"], "aggressiveclaude": ["quality", "momentum", "growth", "upside"],
    "smartmoney": ["value", "upside"],
    "smartdip": [], "smartdef": ["lowrisk"], "smartevent": ["value", "upside"], "sectorrebound": ["upside"], "sectorreboundlr": ["lowrisk"], "cyberrebound": ["upside"], "sectorreboundclaude": ["upside"], "postearning": [], "postearningclaude": [], "claudeblend": [], "best4": [], "etoroplan": [],
    "contrarian": ["value", "quality"], "contrarianclaude": ["value", "quality"], "contrarian_aggr": ["value", "quality", "momentum"], "momentumpullbackclaude": ["value", "quality", "momentum"],
    "minvar": ["lowrisk"], "quality": ["quality"], "qualityclaude": ["quality"], "longterm": ["quality", "value"], "longterm_all": ["quality", "value"], "regime": ["value", "quality"], "regime_dip": ["quality", "value"], "regimeclaude": ["value", "quality"], "regimedipclaude": ["quality", "value"], "aieventsclaude": [],
    "bigmovers": [], "momdrop": ["momentum"],
}
SMART = ("smartmoney", "smartdip", "smartdef", "smartevent", "postearning", "postearningclaude")


def _ranking() -> dict:
    try:
        return {x["ticker"]: x for x in json.load(open(os.path.join(os.path.dirname(OUT), "..", "web", "ranking.json"),
                                                         encoding="utf-8"))["stocks"]}
    except Exception:
        return {}


def _returns() -> dict:
    """{ticker: (rend. 1 mese, rend. 3 mesi)} all'ultima chiusura, come li calcolano le strategie: 1 mese =
    21 sedute (DIP), 3 mesi = il prezzo di 91 giorni prima (CONTRARIAN, MOMENTUM PULLBACK)."""
    cache = price_cache.load()
    if not len(cache):
        return {}
    last = cache.index[-1]
    old3 = cache[cache.index <= last - pd.Timedelta(days=91)]
    out = {}
    for tk in cache.columns:
        s_ = cache[tk].dropna()
        if len(s_) < 22 or s_.index[-1] != last:
            continue
        r1 = (float(s_.iloc[-1]) / float(s_.iloc[-22]) - 1) * 100
        p3 = old3[tk].dropna() if len(old3) else None
        r3 = (float(s_.iloc[-1]) / float(p3.iloc[-1]) - 1) * 100 if p3 is not None and len(p3) else None
        out[tk] = (r1, r3)
    return out


def _qualifying_jump(tk: str) -> str | None:
    """Il balzo che fa entrare il titolo in BIG MOVERS: l'ultimo del titolo con un driver ammesso (value al
    rialzo, momentum). Il ranking tiene UN solo balzo per titolo, a volte uno non ammesso: HSY il 29/10 aveva
    value +5 in 1 seduta (entra) e upside +7 in 5 sedute, e NEXT OPEN mostrava "driven by upside"."""
    from src.portfolio import big_movers_portfolio as bmp
    from src.rank import big_movers
    bm = big_movers.load()
    if not len(bm):
        return None
    q = bm[(bm["ticker"] == tk)].sort_values("date")
    q = q[q.apply(lambda r: bmp._qualifica(r["driver"], r["delta"]), axis=1)]
    if not len(q):
        return None
    r = q.iloc[-1]
    return (f"score {int(r['delta']):+d} in {'1 session' if r['window'] == '1d' else '5 sessions'}, "
            f"driven by {r['driver']}")


def _mover(d: dict) -> str | None:
    """Salto di score dell'ultima seduta (big movers), se il titolo e' tra i mover."""
    if not d or d.get("mv_delta") is None:
        return None
    return (f"score {d['mv_delta']:+d} in {'1 session' if d.get('mv_window') == '1d' else '5 sessions'}"
            + (f", driven by {d['mv_driver']}" if d.get("mv_driver") else ""))


def _last_jump(tk: str) -> str | None:
    """L'ultimo salto di score del titolo dall'archivio dei big movers (08/11: per AI MOVERS il ranking non sempre
    riporta il salto, ED e KMB comparivano in NEXT OPEN senza driver)."""
    from src.rank import big_movers
    bm = big_movers.load()
    q = bm[bm["ticker"] == tk].sort_values("date") if len(bm) else bm
    if not len(q):
        return None
    q = q[q["date"] == q["date"].max()]
    r = q[q["window"] == "5d"].iloc[-1] if (q["window"] == "5d").any() else q.iloc[-1]   # AI MOVERS: vale il 5 sedute
    return (f"score {int(r['delta']):+d} in {'1 session' if r['window'] == '1d' else '5 sessions'}, "
            f"driven by {r['driver']}")


_MD = None


def _momdrop_events() -> dict:
    """MOMENTUM DROP: {ticker: {"event": data dell'ultimo calo del momentum (BIG MOVERS), "etf": ETF del settore}}."""
    global _MD
    if _MD is None:
        from src.portfolio import momentum_drop_portfolio as md
        ev, sec = md._events(), md._sector_of()
        _MD = {r.ticker: {"event": r.date, "etf": md.SECTOR_ETF.get(sec.get(r.ticker), "sector ETF")}
               for r in ev.itertuples()}          # in ordine di data: resta l'ultimo
    return _MD


def _holders() -> dict:
    """{ticker: 'NOME (REAL +x%)' dei portafogli in utile che lo detengono}, dall'ultima pagina NEWS:
    e' la seconda condizione d'ingresso di AI NEWS."""
    try:
        ix = json.load(open(os.path.join(os.path.dirname(OUT), "..", "web", "daily", "index.json")))
        snap = json.load(open(os.path.join(os.path.dirname(OUT), "..", "web", "daily", f"{ix['days'][0]}.json"),
                              encoding="utf-8"))
    except Exception:
        return {}
    pf = {p["id"]: p for p in snap.get("portfolios", [])}
    out = {}
    for tk, r in (snap.get("roles") or {}).items():
        pos = [pf[x] for x in r.get("held") or [] if x in pf and (pf[x].get("real") or 0) > 0]
        if pos:
            out[tk] = ", ".join(f"{p['name'].split('—')[0].strip()} ({p['real']:+.1f}%)" for p in pos)
    return out


def _criteria(tk) -> dict | None:
    """Prezzo rispetto al valore stimato (web/criteria/<tk>.json, BUSINESS CHECK), per il motivo di LONG TERM."""
    try:
        with open(os.path.join(WEB_DIR, "criteria", f"{tk}.json"), encoding="utf-8") as f:
            return json.load(f).get("price")
    except Exception:
        return None


def _why(pid: str, d: dict, ret: tuple = None) -> str | None:
    """Motivo leggibile per un ingresso di un portafoglio non AI, dal ranking."""
    if not d:
        return None
    if pid in ("longterm", "longterm_all"):                # non usa lo score: verdetto dei criteri, sconto sul valore stimato, QUALITY
        c = _criteria(d.get("ticker"))
        parts = ["good business, fair price"]
        if c and c.get("diff") is not None:
            parts.append(f"price {abs(c['diff']) * 100:.0f}% {'below' if c['diff'] < 0 else 'above'} its value")
        if d.get("quality") is not None:
            parts.append(f"qual {d['quality']}")
        return " · ".join(parts)
    parts = [f"score {d.get('score')} (#{d.get('rank')})"]
    if pid == "momdrop":
        st = _momdrop_events().get(d.get("ticker"))
        if st:
            parts.append(f"momentum drop {st['event']}, {st['etf']} oversold")
    if pid == "bigmovers":
        jump = _qualifying_jump(d.get("ticker")) or _mover(d)
        if jump:
            parts.append(jump)
    if pid in SMART:
        sig = [n for k, n in (("sm_insider", "insider"), ("sm_buyback", "buyback"), ("sm_congress", "politician"),
                              ("sm_short", "short spike")) if d.get(k)]
        parts.append(f"smart money {d.get('smartmoney') or 0:+d}" + (f" ({', '.join(sig)})" if sig else ""))
    if pid in ("regime", "regime_dip") and d.get("sector"):
        parts.append(d["sector"])
    fac = [f"{FACT[k]} {d[k]}" for k in WHY_KEYS.get(pid, []) if d.get(k) is not None]
    if fac:
        parts.append(" ".join(fac))
    if pid == "minvar" and d.get("volatility") is not None:
        parts.append(f"volatility {d['volatility'] * 100:.0f}%")
    # il CALO che fa entrare i DIP (ultimo mese <= 0) e i CONTRARIAN (ultimi 3 mesi <= 0)
    if pid in ("smartdip", "balanced_dip", "regime_dip") and ret and ret[0] is not None:
        parts.append(f"1-month return {ret[0]:+.1f}%")
    if pid in ("contrarian", "contrarianclaude", "contrarian_aggr", "momentumpullbackclaude") and ret and ret[1] is not None:
        parts.append(f"3-month return {ret[1]:+.1f}%")
    return " · ".join(parts)


def main():
    out = {}
    ev = _events()
    rk, rets, hold = _ranking(), _returns(), _holders()

    def why(pid, t):
        if not pid.startswith("ai"):
            return _why(pid, rk.get(t), rets.get(t))
        w = [ev.get(t)] if ev.get(t) else []
        if pid == "ainews" and hold.get(t):
            w.append(f"held by {hold[t]}")
        if pid == "aimovers":
            j = _last_jump(t) or _mover(rk.get(t))
            if j:
                w.append(j)
        return " · ".join(w) or None
    cache = price_cache.load()
    dates = _pending_sessions(cache.index[-1])
    # 17/11: la seduta su cui sono calcolati gli ordini (asof) e i titoli SENZA prezzo in quella seduta (noprice):
    # il sito avvisa se l'ordine e' deciso su una chiusura vecchia (vedi src/orchestrate/data_status.py)
    asof = cache.index[-1].strftime("%Y-%m-%d")
    last_row = cache.iloc[-1]
    noprice = lambda t: bool(t in cache.columns and pd.isna(last_row[t]))   # noqa: E731
    prev = {}
    for pid in BUILDERS:
        path = data(f"portfolio_state_{pid}.json")
        if os.path.exists(path):
            prev[pid] = set(json.load(open(path)).get("positions", {}))
    # una seduta finta alla volta: le operazioni di ogni seduta sono il confronto con quella prima
    for k, d in enumerate(dates, 1):
        ds = d.strftime("%Y-%m-%d")
        with _with_fake_sessions(k, dates):
            for pid in list(prev):
                try:
                    st = _build(pid)
                    nxt = set(st.get("positions", {}))
                except Exception as e:              # una strategia che fallisce non ferma le altre
                    print(f"  [{pid}] seduta {ds} non calcolata: {e}")
                    continue
                buy, sell = sorted(nxt - prev[pid]), sorted(prev[pid] - nxt)
                o = out.setdefault(pid, {"date": ds, "asof": asof, "buy": [], "sell": []})
                o["date"] = ds
                o["buy"] += [{"ticker": t, "date": ds, "why": why(pid, t), **({"noprice": True} if noprice(t) else {}),
                              # 26/12: importo in dollari deciso dal portafoglio (ETORO: 1/6 o 1/3 del suo conto)
                              **({"amount": st["positions"][t]["amount"]} if isinstance(st["positions"].get(t), dict)
                                 and st["positions"][t].get("amount") else {})}
                             for t in buy]
                o["sell"] += [{"ticker": t, "date": ds, **({"noprice": True} if noprice(t) else {})} for t in sell]
                # 26/12: TUTTI i candidati del giro che parte in questa seduta, anche quelli gia' in portafoglio (CONTRARIAN,
                # MOMENTUM PULLBACK li ripropongono): nei portafogli CLAUDE vanno valutati (SCARTA = vendita), ma non sono
                # fra gli acquisti (erano gia' tenuti) e senza questa lista evaluations.todo non li vedeva
                for r in st.get("rounds") or []:
                    if r.get("entry") == ds:
                        o.setdefault("rounds", []).append({"signal": r["signal"], "entry": ds, "candidates": list(r.get("candidates", []))})
                prev[pid] = nxt
                if buy or sell:
                    print(f"  [{pid}] {ds}: compra {buy}  vende {sell}")
    with open(OUT, "w") as f:
        json.dump(out, f, indent=2)
    print(f"  next_open: {sum(1 for v in out.values() if v['buy'] or v['sell'])} portafogli con operazioni "
          f"alle prossime aperture {[d.strftime('%Y-%m-%d') for d in dates]} ({len(out)} calcolati)")


if __name__ == "__main__":
    main()
