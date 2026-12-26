"""
evaluations.py — Registro delle valutazioni di Claude sui candidati di SECTOR REBOUND UPSIDE (24/12/2026).

Le valutazioni si fanno a mano, in una sessione di Claude Code lanciata dall'utente: scheda del titolo
(src.research.signal_card), lettura delle notizie, esito COMPRA / ATTENDI / SCARTA col motivo. Questo modulo le salva in
data/claude_evaluations.json e decide quali contano per il portafoglio SECTOR REBOUND CLAUDE.

REGOLA DEL TEMPO: una valutazione fa operare il portafoglio solo se e' stata scritta PRIMA dell'apertura della seduta in
cui il portafoglio compra (la seduta dopo il segnale). Quelle scritte dopo restano nello storico come "in ritardo" (si
vede cosa avrei deciso) ma il portafoglio non compra: niente decisioni prese sapendo come e' andata.
ATTENDI e SCARTA: il titolo non si compra in quel giro (il suo posto resta vuoto, l'uscita del giro e' quella del motore).

Formato di una valutazione: {signal_date, ticker, source, verdict, reason_en, reason_it, theme_en, theme_it (cosa dice
il macrotema: l'analisi del sito o, se il tema e' vuoto, la ricerca fatta per la valutazione), evaluated_at (UTC ISO),
deadline (UTC ISO, apertura della seduta d'ingresso), timely, checks: [{level, item, text}], facts: {...}}
BACKFILL: i candidati dei giri dal 22/10 al 15/12 (9 giri, 27 titoli) sono stati valutati il 24/12, a giri gia'
avviati, e hanno backfill: true: su richiesta dell'utente le loro COMPRA entrano nel portafoglio (dal 19/10, primo
giorno con le notizie raccolte; i giri prima sono stati tolti perche' valutabili solo coi numeri), ma sul
sito restano segnate 'a posteriori'. Da qui in avanti contano solo quelle in tempo.

Uso:
  python -m src.research.evaluations todo                 # candidati del motore ancora da valutare
  python -m src.research.evaluations add valutazioni.json # salva (lista di {signal_date, ticker, verdict, reason_en, reason_it})
  python -m src.research.evaluations list [TICKER]
  python -m src.research.evaluations todo --open --json   # solo quelli ancora in tempo (prima dell'apertura), in JSON
  python -m src.research.evaluations notify --since 2026-12-29T07:00:00Z   # verdetti scritti da allora -> Telegram

VALUTAZIONE PIANIFICATA (25/12, chiesta dall'utente): scripts/claude_eval/run_eval.ps1 gira nei giorni di borsa (Utilita' di
pianificazione di Windows, 8:00 e 13:00) in una copia separata del repo: git pull, `todo --open`, Claude Code senza
finestra (claude -p, scripts/claude_eval/prompt.md) scrive le valutazioni con `add`, poi lo SCRIPT (non Claude) fa commit e
push del solo data/claude_evaluations.json e manda i verdetti su Telegram (`notify`).
"""
import argparse
import json
import os

import pandas as pd

from src.paths import data
from src.rank import nyse_calendar as nc

FILE = data("claude_evaluations.json")
SOURCE = "sectorrebound"
# motori controllati da Claude: id del motore -> (portafoglio Claude, sedute di possesso per la scheda, da quando contano)
ENGINES = {"sectorrebound": ("sectorreboundclaude", 21), "contrarian_aggr": ("momentumpullbackclaude", 42),
           "quality": ("qualityclaude", 42), "postearning": ("postearningclaude", 63),        # 25/12: QUALITY e SMART POST EARNING
           "regime": ("regimeclaude", 21), "regime_dip": ("regimedipclaude", 21), "aievents": ("aieventsclaude", 10),   # 25/12
           "aggressive": ("aggressiveclaude", 42), "contrarian": ("contrarianclaude", 42)}


def _src(e: dict) -> str:
    return e.get("source") or SOURCE
VERDICTS = ("COMPRA", "ATTENDI", "SCARTA")
NAMES = {"sectorrebound": "SECTOR REBOUND CLAUDE", "contrarian_aggr": "MOMENTUM PULLBACK CLAUDE", "quality": "QUALITY CLAUDE",
         "postearning": "SMART POST EARNING CLAUDE", "regime": "SECTOR MOMENTUM VALUE CLAUDE", "regime_dip": "SECTOR MOMENTUM DIP CLAUDE",
         "aievents": "AI SHAREHOLDER CLAUDE", "aggressive": "STRONG MOMENTUM CLAUDE", "contrarian": "CONTRARIAN CLAUDE"}
VERDICT_EN = {"COMPRA": "BUY", "ATTENDI": "WAIT", "SCARTA": "SKIP"}


def load() -> list:
    if not os.path.exists(FILE):
        return []
    return json.load(open(FILE, encoding="utf-8")).get("evaluations", [])


def save(ev: list):
    ev = sorted(ev, key=lambda e: (e["signal_date"], e["ticker"]))
    with open(FILE, "w", encoding="utf-8") as f:
        json.dump({"updated": pd.Timestamp.now(tz="UTC").strftime("%Y-%m-%dT%H:%M:%SZ"), "evaluations": ev}, f,
                  ensure_ascii=False, indent=1)


def deadline(signal_date: str) -> pd.Timestamp:
    """Apertura (UTC) della seduta dopo il segnale: l'ora in cui il portafoglio compra."""
    nxt = nc.next_session(signal_date)
    return pd.Timestamp(nc.session_hours(nxt)[0]).tz_convert("UTC")


def is_timely(evaluated_at: str, signal_date: str) -> bool:
    return pd.Timestamp(evaluated_at).tz_convert("UTC") < deadline(signal_date)


def _counts(e: dict, source: str) -> bool:
    return _src(e) == source and e.get("verdict") == "COMPRA" and bool(e.get("timely") or e.get("backfill"))


def same_bet_drops(ev: list, source: str = SOURCE) -> dict:
    """STESSA SCOMMESSA (25/12, chiesto dall'utente: non raddoppiare il rischio sulla stessa scommessa). Due COMPRA dello
    stesso giro con correlazione >= 0.7 a 60 sedute (voce L della scheda, facts.same_bet): il portafoglio ne compra uno
    solo, quello col punteggio piu' alto (a parita', ordine alfabetico). Le valutazioni dovrebbero gia' scartarne uno:
    questa e' la rete di sicurezza. -> {(signal_date, ticker escluso): ticker tenuto}"""
    groups = {}
    for e in ev:
        if _counts(e, source):
            groups.setdefault(e["signal_date"], []).append(e)
    bets = lambda e: {x["ticker"] for x in (e.get("facts") or {}).get("same_bet") or []}
    out = {}
    for sig, es in groups.items():
        kept = []
        for e in sorted(es, key=lambda e: (-((e.get("facts") or {}).get("score") or 0), e["ticker"])):
            hit = next((k["ticker"] for k in kept if k["ticker"] in bets(e) or e["ticker"] in bets(k)), None)
            if hit:
                out[(sig, e["ticker"])] = hit
            else:
                kept.append(e)
    return out


def approved(ev: list, source: str = SOURCE):
    """Funzione allow(signal_date, ticker) per il motore: True per le COMPRA scritte in tempo e per quelle dei giri di
    dicembre valutati a posteriori (backfill: true, messe nel portafoglio su richiesta dell'utente il 24/12 e segnate
    come tali sul sito), tolte le doppie sulla stessa scommessa (same_bet_drops)."""
    drop = same_bet_drops(ev, source)
    ok = {(e["signal_date"], e["ticker"]) for e in ev if _counts(e, source) and (e["signal_date"], e["ticker"]) not in drop}
    return lambda sig, tk: (sig, tk) in ok


def rejected(ev: list, source: str = SOURCE):
    """Funzione sell(signal_date, ticker) per il motore (25/12, chiesto dall'utente): True per le SCARTA scritte in tempo o
    a posteriori (backfill). Se il titolo e' gia' in portafoglio quando il motore lo ripropone, si vende all'apertura del
    giro; se non c'e', non succede niente (non si compra). Un titolo riproposto conta come un acquisto nuovo in quel
    momento (25/12, utente): vale anche l'esclusione della stessa scommessa (same_bet_drops)."""
    no = {(e["signal_date"], e["ticker"]) for e in ev
          if _src(e) == source and e.get("verdict") == "SCARTA" and (e.get("timely") or e.get("backfill"))}
    no |= set(same_bet_drops(ev, source))
    return lambda sig, tk: (sig, tk) in no


def _facts(card: dict) -> dict:
    """I numeri della scheda che servono a rileggere la valutazione."""
    p, f, t = card.get("prices", {}), card.get("factors", {}), card.get("target", {})
    return {"sector": card.get("sector"), "etf": card.get("etf"), "corr": p.get("corr"), "beta": p.get("beta"),
            "resid_1m": p.get("resid_1m"), "from_high": p.get("from_high"), "ret_1m": p.get("ret_1m"),
            "rank": f.get("rank"), "score": f.get("score_100"), "quality": f.get("quality_p"), "upside": f.get("upside_p"),
            "target_chg": t.get("target_chg"), "verdict_business": (card.get("business") or {}).get("verdict"),
            "themes": [{"id": th["id"], "title": th["title"], "state": th.get("state"), "page": th.get("page")}
                       for th in card.get("themes", [])],
            "earnings": (card.get("earnings") or {}).get("date"), "same_bet": card.get("same_bet") or []}


def add(entries: list, now: pd.Timestamp = None, with_cards: bool = True) -> list:
    """Aggiunge le valutazioni (sostituisce quella con stessa data e titolo, ma non una gia' in tempo con una in
    ritardo). Allega la scheda automatica alla data del segnale."""
    now = now if now is not None else pd.Timestamp.now(tz="UTC")
    ev = load()
    cards = {}
    if with_cards:
        from src.research import signal_card as SC
        for src, sig in sorted({(_src(e), e["signal_date"]) for e in entries}):
            tks = [e["ticker"].upper() for e in entries if e["signal_date"] == sig and _src(e) == src]
            # con gli altri titoli gia' valutati nello stesso giro: la voce L (stessa scommessa) vede tutte le coppie
            tks += sorted({x["ticker"] for x in ev if x["signal_date"] == sig and _src(x) == src} - set(tks))
            for c in SC.build(tks, sig, hold=ENGINES.get(src, (None, 21))[1], profile=src)["cards"]:
                cards[(src, sig, c["ticker"])] = c
    for e in entries:
        v = str(e["verdict"]).upper()
        if v not in VERDICTS:
            raise ValueError(f"{e['ticker']}: esito {v} non valido ({', '.join(VERDICTS)})")
        rec = {"signal_date": e["signal_date"], "ticker": e["ticker"].upper(), "source": e.get("source", SOURCE),
               "verdict": v, "reason_en": e.get("reason_en", ""), "reason_it": e.get("reason_it", ""),
               "theme_en": e.get("theme_en", ""), "theme_it": e.get("theme_it", ""),
               "evaluated_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "deadline": deadline(e["signal_date"]).strftime("%Y-%m-%dT%H:%M:%SZ")}
        rec["timely"] = bool(now < deadline(e["signal_date"]))
        if e.get("backfill"):
            rec["backfill"] = True
        c = cards.get((rec["source"], rec["signal_date"], rec["ticker"]))
        if c:
            rec["checks"] = c["checks"]
            rec["facts"] = _facts(c)
        key = lambda x: (_src(x), x["signal_date"], x["ticker"])
        old = [x for x in ev if key(x) == key(rec)]
        if old and old[0].get("timely") and not rec["timely"]:
            print(f"  [SALTO] {rec['ticker']} {rec['signal_date']}: c'e' gia' una valutazione in tempo, non la sostituisco dopo l'apertura")
            continue
        ev = [x for x in ev if key(x) != key(rec)] + [rec]
        print(f"  [{rec['source']}] {rec['ticker']} {rec['signal_date']}: {v} ({'in tempo' if rec['timely'] else 'a posteriori (backfill): conta' if rec.get('backfill') else 'IN RITARDO: non fa operare il portafoglio'})")
    save(ev)
    return ev


def todo(source: str = SOURCE) -> list:
    """Candidati del motore senza valutazione: acquisti in attesa alla prossima apertura (next_open.json) e giri gia'
    fatti dal 24/12 in poi."""
    SOURCE = source
    ev = {(e["signal_date"], e["ticker"]) for e in load() if _src(e) == source}
    out = []
    try:
        nx = json.load(open(data("next_open.json"))).get(SOURCE) or {}
    except Exception:
        nx = {}
    for b in nx.get("buy", []):
        sig = nx.get("asof")
        if sig and (sig, b["ticker"]) not in ev:
            out.append({"signal_date": sig, "ticker": b["ticker"], "entry": b.get("date"), "deadline": deadline(sig).isoformat(), "kind": "in attesa"})
    # 26/12: tutti i candidati del giro in arrivo, anche quelli gia' in portafoglio (next_open.json rounds)
    seen = {(x["signal_date"], x["ticker"]) for x in out}
    for r in nx.get("rounds", []):
        for tk in r.get("candidates", []):
            if (r["signal"], tk) not in ev and (r["signal"], tk) not in seen:
                seen.add((r["signal"], tk))
                out.append({"signal_date": r["signal"], "ticker": tk, "entry": r.get("entry"), "deadline": deadline(r["signal"]).isoformat(), "kind": "in attesa"})
    try:
        st = json.load(open(data(f"portfolio_state_{SOURCE}.json")))
    except Exception:
        st = {}
    for r in st.get("rounds", []):
        if r["signal"] >= "2026-12-24":
            for tk in r["candidates"]:
                if (r["signal"], tk) not in ev:
                    out.append({"signal_date": r["signal"], "ticker": tk, "entry": r["entry"], "deadline": deadline(r["signal"]).isoformat(), "kind": "giro gia' fatto"})
    for x in out:
        x["source"] = source
    return out


def open_todo(now: pd.Timestamp = None) -> list:
    """Candidati di tutti i motori ancora valutabili IN TEMPO (scadenza = apertura della seduta d'ingresso nel futuro)."""
    now = now if now is not None else pd.Timestamp.now(tz="UTC")
    return [r for src in ENGINES for r in todo(src) if pd.Timestamp(r["deadline"]).tz_convert("UTC") > now]


def notify_text(ev: list, since: str) -> str:
    """Messaggio Telegram (in inglese, come il resto del bot) con le valutazioni scritte da `since` in poi; '' se nessuna."""
    t0 = pd.Timestamp(since).tz_convert("UTC") if pd.Timestamp(since).tzinfo else pd.Timestamp(since).tz_localize("UTC")
    new = [e for e in ev if pd.Timestamp(e["evaluated_at"]) >= t0]
    if not new:
        return ""
    out = ["<b>Claude evaluations</b>"]
    for src in ENGINES:
        rows = sorted((e for e in new if _src(e) == src), key=lambda e: (e["signal_date"], e["ticker"]))
        if not rows:
            continue
        out.append(f"\n<b>{NAMES.get(src, src)}</b>")
        for e in rows:
            late = "" if e.get("timely") else " (late: not bought)"
            out.append(f"{e['ticker']} {VERDICT_EN.get(e['verdict'], e['verdict'])}{late} - {e.get('reason_en', '')[:220]}")
    return "\n".join(out)


def site_rows(ev: list, base: dict | None, source: str = SOURCE, ret_fn=None, own: dict | None = None) -> list:
    """Righe per la pagina: ogni valutazione col risultato del giro del motore sul titolo (anche se scartato), per vedere
    se la scelta era giusta. base = il portafoglio controllato gia' esportato (holdings + exited).
    GIA' TENUTO DAL MOTORE (25/12): nei motori mensili (QUALITY, SECTOR MOMENTUM, MOMENTUM PULLBACK) e nei rinnovi di AI
    SHAREHOLDER il motore puo' avere il titolo da un giro PRIMA (AVGO in SECTOR MOMENTUM DIP dal 3/9, valutato al 30/10):
    non c'e' un giro che parte il giorno d'ingresso e la riga restava senza rendimento. Si prende allora il giro del motore
    aperto quel giorno e, con ret_fn(ticker, ingresso, uscita) -> % (apertura -> apertura, aperto = ultima chiusura), il
    rendimento dall'ingresso del giro valutato all'uscita del motore, e SPY negli stessi giorni.
    own = il portafoglio CLAUDE gia' esportato: una SCARTA su un titolo che il portafoglio CLAUDE vende all'apertura del
    giro (uscita = ingresso del giro) e' segnata sold (25/12, vendita da valutazione)."""
    sold_on = {(x["ticker"], x.get("exit_date")) for x in (own or {}).get("exited", [])}
    own_spans = [(x["ticker"], x.get("buy_date"), x.get("exit_date")) for k in ("exited", "holdings") for x in (own or {}).get(k, [])]
    held = lambda tk, d: any(t == tk and a and a < d and (b is None or b > d) for t, a, b in own_spans)
    res, spans = {}, {}
    if base:
        for x in base.get("exited", []):
            res[(x["ticker"], x["buy_date"])] = {"ret": x.get("ret"), "bret": x.get("bret"), "exit": x.get("exit_date"), "open": False}
            spans.setdefault(x["ticker"], []).append((x["buy_date"], x.get("exit_date")))
        for x in base.get("holdings", []):
            res[(x["ticker"], x.get("buy_date"))] = {"ret": x.get("ret_live"), "bret": x.get("bret"), "exit": None, "open": True}
            spans.setdefault(x["ticker"], []).append((x.get("buy_date"), None))
    bench = (base or {}).get("benchmark") or "SPY"
    drop = same_bet_drops(ev, source)
    out = []
    for e in sorted((e for e in ev if _src(e) == source), key=lambda e: (e["signal_date"], e["ticker"]), reverse=True):
        entry = nc.next_session(e["signal_date"]).strftime("%Y-%m-%d")
        r = res.get((e["ticker"], entry), {})
        if not r and ret_fn is not None:
            cov = [(a, b) for a, b in spans.get(e["ticker"], []) if a and a < entry and (b is None or b > entry)]
            if cov:
                ex = cov[-1][1]
                r = {"ret": ret_fn(e["ticker"], entry, ex), "bret": ret_fn(bench, entry, ex), "exit": ex, "open": ex is None}
        out.append({**{k: e.get(k) for k in ("signal_date", "ticker", "verdict", "reason_en", "reason_it", "theme_en", "theme_it", "evaluated_at",
                                              "timely", "backfill", "checks", "facts")},
                    "entry": entry, "ret": r.get("ret"), "bret": r.get("bret"), "exit": r.get("exit"), "open": r.get("open"),
                    "same_bet_of": drop.get((e["signal_date"], e["ticker"])),
                    "held": held(e["ticker"], entry),
                    # 25/12: SCARTA su un titolo gia' tenuto = venduto all'apertura del giro
                    "sold": e.get("verdict") == "SCARTA" and (e["ticker"], entry) in sold_on})
    return out


def main():
    ap = argparse.ArgumentParser(description="Valutazioni di Claude sui portafogli CLAUDE (motori in ENGINES)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    td = sub.add_parser("todo")
    td.add_argument("--open", action="store_true", help="solo quelli ancora in tempo, di tutti i motori")
    td.add_argument("--json", action="store_true")
    nt = sub.add_parser("notify")
    nt.add_argument("--since", required=True, help="istante UTC ISO: le valutazioni scritte da allora")
    nt.add_argument("--dry", action="store_true")
    a = sub.add_parser("add")
    a.add_argument("file")
    ls = sub.add_parser("list")
    ls.add_argument("ticker", nargs="?")
    x = ap.parse_args()
    if x.cmd == "todo" and (x.open or x.json):
        rows = open_todo() if x.open else [r for src in ENGINES for r in todo(src)]
        if x.json:
            print(json.dumps(rows, ensure_ascii=False))
        else:
            for r in rows:
                print(f"{r['source']:15s} {r['ticker']:6s} segnale {r['signal_date']}, entro {r['deadline']}")
    elif x.cmd == "notify":
        txt = notify_text(load(), x.since)
        if not txt:
            print("nessuna valutazione nuova")
        elif x.dry:
            print(txt)
        else:
            from src.notify.telegram_notify import alert_admins
            print(f"mandato a {alert_admins(txt)} chat")
    elif x.cmd == "todo":
        for src, (cid, hold) in ENGINES.items():
            t = todo(src)
            print(f"== {src} -> {cid}: " + ("niente da valutare" if not t else f"{len(t)} da valutare (source: {src})"))
            for r in t:
                print(f"{r['ticker']:6s} segnale {r['signal_date']}, ingresso {r['entry']} ({r['kind']}), valutare entro {r['deadline']}")
            for s in sorted({r["signal_date"] for r in t}):
                print(f"python -m src.research.signal_card {' '.join(r['ticker'] for r in t if r['signal_date'] == s)} --date {s} --profile {src}")
    elif x.cmd == "add":
        add(json.load(open(x.file, encoding="utf-8")))
    else:
        for e in load():
            if x.ticker and e["ticker"] != x.ticker.upper():
                continue
            print(f"{_src(e):15s} {e['signal_date']} {e['ticker']:6s} {e['verdict']:8s} {'in tempo' if e.get('timely') else 'in ritardo'}  {e.get('reason_it', '')[:120]}")


if __name__ == "__main__":
    main()
