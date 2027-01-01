"""
news_score.py — SCORE DELLE NOTIZIE per titolo, dato da un LLM (src.llm, Groq gratuito).

DAL 30/10/2026 NON GIRA PIU' NEL CRON: gli aspetti si leggono dai COMUNICATI UFFICIALI 8-K
(src.brief.release_score, data/release_scores.csv), deciso con l'utente: le notizie hanno troppo rumore.
Resta per lo storico (data/news_scores.csv, 26-30/10) e per riprovarlo; release_score ne riusa verdict e
la rotazione delle chiavi.

Per ogni titolo SEGUITO (in portafoglio, big mover dell'ultima seduta, appena riportato: i ruoli della
pagina NEWS) l'LLM legge SOLO le notizie del giorno su quel titolo (Yahoo + 8-K) e risponde:
  score      +2/-2 fatto rilevante chiaramente buono/cattivo | +1/-1 fatto minore o opinione degli
             analisti (upgrade, target price: mai oltre +-1, mai 0) | 0 fatti misti |
             null nessun fatto ne' opinione sulla societa' (niente zero di comodo)
  key_event  il fatto principale, in una frase
  reason     perche' quello score, in una frase

SOLO NOTIZIE, di proposito: niente ranking, prezzi o fattori nel prompt. Cosi' lo score e' un segnale
INDIPENDENTE da quelli che il sistema misura gia', e si puo' verificare se aggiunge qualcosa (event
study sullo storico: i +2 battono i -2 a 1/5/20 sedute?). Letteratura: il sentiment dei titoli letto
da un LLM prevede in parte i rendimenti dei giorni successivi (Lopez-Lira & Tang 2023), effetto breve.
Finche' non e' verificato sui nostri dati NON entra in nessuna decisione.

METODO DAL 29/10/2026 (aspects-v1, deciso con l'utente dopo il caso FFIV): GRIGLIA notizia x aspetto.
  Un titolo per chiamata; per OGNI notizia il modello valuta ogni ASPETTO (utili, ricavi, guidance,
  reazione del titolo, dividendi/buyback, analisti, accordi, legale, management, altro) con +1/0/-1/null.
  Il codice aggrega: voto dell'aspetto = segno della media delle notizie che ne parlano (un fatto ripetuto
  da sei testate conta una volta; notizie in conflitto sullo stesso aspetto si vedono).
  ENTRA nei portafogli AI chi ha NESSUN aspetto negativo e ALMENO un +1 (colonna passes). Lo 'score'
  (somma degli aspetti, tra -2 e +2) resta per la pagina e per i giorni col metodo vecchio.
  Perche': il voto complessivo dava +2 a FFIV (beat, ma titolo -8% dopo il report: le notizie lo
  dicevano) e variava da un giro all'altro sui titoli con notizie contrastanti; regole nel prompt,
  deduplica e sintesi provate non bastavano. Sul 28/10: chi passa +1.7% (apertura 28 -> 29), esclusi -1.1%.
  Dal 30/10 SOLO gpt-oss-120b sulle chiavi Groq alternate (GROQ_API_KEY, _2, _3; 8000 token/minuto e
  200k/giorno ciascuna); una chiave che esaurisce la quota del giorno viene saltata. Ogni riga registra
  chiave e modello (model_1). Notizie che non nominano la societa' tolte prima del modello (mentions).

METODO FINO AL 28/10 (voto complessivo, colonna method vuota) - SCELTE del 2026-10-26:
  - UN SOLO MODELLO, il grande (gpt-oss-120b), per tutti i titoli: con i blocchi alternati sui due
    modelli il 20b era molto piu' ottimista (25 positivi su 27) e meta' dei titoli aveva un metro diverso.
  - Il primo prompt (scala solo accennata) sbagliava l'INTENSITA' (opinioni a +2 come i fatti); qui la
    scala e' definita livello per livello, senza cambiare il tipo di domanda. Le alternative provate e
    scartate: classificazione fatto/opinione con score calcolato dal codice (dava +2 a ogni fatto, anche
    "ha depositato un 8-K"), revisione da un secondo modello con correzione +-1 (invertiva la direzione:
    "dovrebbe essere +2" e correggeva di -1), scala -3..+3 (il +3 andava al caso piu' debole).
  - Anche a parita' di prompt i giudizi cambiano un po' da un giro all'altro: ritoccare il prompt a
    occhio su pochi giorni e' overfitting. Si cambia solo se l'event study lo giustifica.
  La revisione resta nel codice (--review) per riprovarla, ma e' spenta.

Salva lo storico in data/news_scores.csv (una riga per giorno e titolo; il rerun dello stesso giorno
sostituisce le sue righe) e lo inserisce nel file della pagina NEWS (news_scores).

Uso:  python -m src.brief.news_score                 # ultimo giorno di web/daily
      python -m src.brief.news_score --day 2026-10-26
      python -m src.brief.news_score --review        # + secondo giro di revisione (sperimentale)
"""
import argparse
import datetime as dt
import json
import os
import re

import pandas as pd

from src import llm
from src.brief.daily_brief import DAILY_DIR, NOISE, _latest_day, by_relevance, mentions
from src.collect import context_collector as cc
from src.paths import data

HISTORY = data("news_scores.csv")
TICKERS_PER_CALL = 15
MAX_HEADLINES = 8             # notizie per titolo (le piu' recenti)
TIER = "large"                # gpt-oss-120b per tutti i titoli (vedi SCELTE)

PROMPT = """You are an equity news analyst. For each stock below you get ONLY today's news headlines about it
(and SEC 8-K filings). Judge what the NEWS says for the stock's prospects - not the price, not your memory
of the company. Use only facts in the headlines.

score:  +2 / -2  a MATERIAL fact clearly good / bad for the company: results beat or miss with guidance raised
                 or cut, a guidance change, a pivotal trial result, approval or rejection of a key product,
                 a large acquisition, a NEW buyback program or a dividend increase or cut, a probe or fraud.
        +1 / -1  a smaller fact (an order or contract, a product launch, a management change) OR an opinion:
                 analyst upgrade or downgrade, price target raised or cut. Opinions are never more than +1/-1
                 and never 0: a price target cut is -1, a raise is +1.
        0        mixed facts (good and bad together, e.g. results beat but guidance cut).
        null     NO fact and NO opinion about THIS company: generic market pieces, listicles, earnings previews
                 ("what to expect"), news about other companies, filings that do not say the outcome.
                 Do not force a 0.
Routine items are not material: the regular quarterly dividend, conferences, small orders for a large company.
An acquisition is not automatically good for the BUYER. If the stock just reported, results and guidance are
the main fact.

Reply ONLY with JSON: {{"scores": [{{"ticker": "XXX", "score": 1, "key_event": "one sentence",
"reason": "one short sentence"}}]}} with one entry per stock, in the same order.

STOCKS:
{items}
"""

METHOD = "aspects-v1"
# SOLO il 120b (dal 30/10): il 20b ignora le eccezioni del prompt (dividendo ordinario a +1, beat a +2 col
# titolo in calo). Le chiavi Groq si alternano (quota separata, stesso modello).
MODELS = ["openai/gpt-oss-120b"]


def _rotation() -> list:
    """Combinazioni fornitore:modello da alternare: i due modelli sulla prima chiave Groq e, se c'e', anche
    sulla seconda (GROQ_API_KEY_2: quota separata, stessi modelli)."""
    if llm.claude_on():                  # Claude sul PC (01/01/2027): un solo "fornitore", chat_json lo smista
        return [f"claude:{llm.CLAUDE_MODELS['large']}"]
    # tutte le chiavi Groq configurate (groq, groq2, groq3, ...): aggiungerne una non richiede codice nuovo
    keys = [p["name"] for p in llm.PROVIDERS if p["name"].startswith("groq") and llm._key(p["key"])]
    return [f"{k}:{m}" for m in MODELS for k in keys]
ASPECTS = ["earnings", "revenue", "guidance", "stock_reaction", "capital_return", "analysts", "deals",
           "legal_regulatory", "management", "other"]
ASPECT_PROMPT = """Below are today's news headlines about {name} ({tk}), numbered. For EACH headline separately, rate
each ASPECT using ONLY that headline: +1 positive, -1 negative, 0 neutral/in line/mixed, null if that headline
says nothing about it (most aspects are null for most headlines). Rate only facts about {name} itself:
a headline about another company, a preview ("what to expect", "analysts estimate", "ahead of earnings"),
or a generic article (listicles, "how much to invest", valuation pieces) is null on every aspect.

earnings          profit / EPS vs ESTIMATES only ("beat", "top", "surpass" +1; "miss", "below", "lag" -1;
                  in line 0). Growth vs last year ("earnings rise") without estimates is null
revenue           sales vs ESTIMATES only, same rule as earnings ("revenue rise" alone is null)
guidance          the COMPANY's outlook: raised +1, cut or weak -1, maintained or only matching expectations 0;
                  "provides" / "issues" / "sets" guidance without a direction is 0. An analyst's outlook is
                  not guidance
stock_reaction    only when the headline says THIS stock moved on THIS news (incl. after hours / premarket):
                  rose +1, fell -1, flat 0. Moves of a whole sector or the market, or over weeks, are null
capital_return    NEW buyback program or dividend INCREASE +1, dividend cut or suspended -1; a regular or
                  unchanged dividend declaration, or a preferred-stock dividend, is null
analysts          upgrades / price targets raised +1, downgrades / targets cut -1, mixed 0. A price target
                  "to $X from $Y" is RAISED if X > Y, CUT if X < Y
deals             favorable acquisition, contract, partnership +1; failed or criticized deal -1
legal_regulatory  approval +1; probe, fine, lawsuit -1
management        CEO/CFO exit without successor -1; orderly change 0
other             any other company-specific fact: positive +1, negative -1

Reply ONLY with JSON: {{"headlines": [{{"id": 1, "earnings": null, "revenue": null, "guidance": null,
"stock_reaction": null, "capital_return": null, "analysts": null, "deals": null, "legal_regulatory": null,
"management": null, "other": null}}]}} with one entry per headline id.

HEADLINES:
{items}
"""


def aggregate(grid: list) -> dict:
    """Griglia del modello (una riga per notizia) -> {aspetto: voto}, voto = segno della media delle
    notizie che ne parlano (0 in parita'). Gli aspetti di cui nessuna notizia parla non compaiono."""
    out = {}
    for a in ASPECTS:
        vals = [int(h[a]) for h in grid if isinstance(h, dict) and isinstance(h.get(a), (int, float))
                and -1 <= h[a] <= 1]
        if vals:
            m = sum(vals) / len(vals)
            out[a] = 0 if m == 0 else (1 if m > 0 else -1)
    return out


def verdict(aspects: dict) -> tuple:
    """(score, passes): score = somma degli aspetti tra -2 e +2 (pagina, compatibilita'); passes = nessun
    aspetto negativo e almeno un +1 (la regola di ingresso dei portafogli AI)."""
    if not aspects:
        return None, False
    vals = list(aspects.values())
    return max(-2, min(2, sum(vals))), (min(vals) >= 0 and max(vals) > 0)


def _score_aspects(snap: dict, tk: str, name: str, order: list, dead: set) -> tuple:
    """(aspetti, modello) per un titolo; prova i modelli nell'ordine dato saltando quelli senza quota."""
    # SOLO notizie che NOMINANO la societa' (ticker, nome, sigla) o i suoi 8-K: Yahoo mette sotto un ticker
    # anche articoli su altre societa' (JNJ: "Cooper CEO steps down", EVRG: "FE Q3 earnings beat") e il
    # modello li attribuiva al titolo. Filtro nel codice, non nel prompt: deterministico.
    news = sorted((n for n in _ticker_news(snap, tk) if n.get("source") == "edgar" or mentions(n.get("title"), tk)),
                  key=lambda n: n.get("published") or "")
    if not news:
        return {}, "no headline naming the company"
    prompt = ASPECT_PROMPT.format(name=name, tk=tk,
                                  items="\n".join(f"{k}. {n.get('title')}" for k, n in enumerate(news, 1)))
    for m in order:
        if m in dead:
            continue
        res = llm.chat_json([{"role": "user", "content": prompt}], tier="large", effort="low", max_tokens=3000,
                            tries=4, log=False, model=m)
        if isinstance(res, dict) and isinstance(res.get("headlines"), list):
            return aggregate(res["headlines"]), m
        if re.search(r"per day|TPD|RPD", str(llm.LAST_ERROR)):
            dead.add(m)                              # quota del GIORNO finita: oggi non ci si riprova
    return None, None


REVIEW_PROMPT = """You are reviewing another analyst's NEWS SCORES. For each stock below you get today's headlines
about it, the score the first analyst gave (-2 to +2) and the event they based it on. Check the score against
the headlines only (not the price, not your memory) and answer with a correction:
  -1  the score is too HIGH: e.g. an analyst opinion, price target or minor/routine fact scored as a strong
      positive; old news re-discussed; a negative fact scored as neutral
  +1  the score is too LOW: e.g. a clear material fact (results beat and guidance raise, pivotal trial,
      dividend increase, big buyback) scored too weakly; a minor negative scored as a strong negative
   0  the score is right
Scale used: +2/-2 = material fact clearly good/bad for the company; +1/-1 = smaller fact or an opinion
(upgrade, downgrade, price target); 0 = mixed.

Reply ONLY with JSON: {{"reviews": [{{"ticker": "XXX", "adjust": 0, "reason": "one short sentence"}}]}}
with one entry per stock, in the same order.

STOCKS:
{items}
"""


def _followed(snap: dict) -> list:
    """Titoli seguiti che hanno notizie oggi: in portafoglio, big mover, appena riportato (8-K 2.02) o con
    un altro 8-K rilevante (accordi, acquisizioni, cambi al vertice, comunicazioni agli investitori)."""
    return sorted(tk for tk, r in (snap.get("roles") or {}).items()
                  if r.get("held") or r.get("mover") or r.get("reported") or r.get("filing"))


def _ticker_news(snap: dict, tk: str) -> list:
    """Notizie del titolo VISTE PER LA PRIMA VOLTA nella giornata (quelle della pagina NEWS): ogni
    notizia e' valutata una volta sola, il giorno in cui la raccogliamo.
    Gli 8-K del titolo entrano SEMPRE (fuori dal tetto: sono i depositi ufficiali e, piu' vecchi delle
    altre notizie, il tetto per data li escludeva: EQT e SLB il 26/10). Le altre fino a MAX_HEADLINES,
    prima quelle che nominano la societa' (by_relevance).
    Solo notizie PUBBLICATE dall'ultima giornata di borsa prima del giorno in poi: una notizia vecchia
    raccolta oggi per la prima volta (Yahoo la ripesca) farebbe rivalutare un fatto gia' valutato
    (il 27/10: JNJ di nuovo +2 sul trial del 26, EQT da +2 a -2 sulla stessa acquisizione)."""
    since = cc.prev_session_start(snap["day"]).strftime("%Y-%m-%d")
    mine = [n for n in snap["news"] if n.get("ticker") == tk and not NOISE.search(n.get("title") or "")
            and (n.get("published") or "") >= since]
    filings = sorted((n for n in mine if n.get("source") == "edgar"), key=lambda n: n.get("published") or "", reverse=True)
    others = by_relevance([n for n in mine if n.get("source") != "edgar"], tk)[:MAX_HEADLINES]
    return filings + others


def _block(snap: dict, tickers: list, names: dict) -> str:
    out = []
    for tk in tickers:
        r = snap["roles"].get(tk, {})
        news = _ticker_news(snap, tk)
        head = f"## {tk} ({names.get(tk, '-')})" + (" - JUST REPORTED EARNINGS" if r.get("reported") else "")
        lines = [f"- [{(n.get('published') or '')[:10]}] {n.get('title')}"
                 + (f" (8-K items: {n['extra']})" if n.get("source") == "edgar" and n.get("extra") else "")
                 + (f" - {n['publisher']}" if n.get("publisher") else "") for n in news]
        out.append(head + "\n" + ("\n".join(lines) if lines else "- (no headlines)"))
    return "\n\n".join(out)


def _score_batch(snap, tickers, names, tier=TIER):
    res = llm.chat_json([{"role": "user", "content": PROMPT.format(items=_block(snap, tickers, names))}],
                        tier=tier, effort="low", max_tokens=4000, tries=4, log=False)
    if not isinstance(res, dict) or not isinstance(res.get("scores"), list):
        return None
    got = {}
    for s in res["scores"]:
        tk = str(s.get("ticker") or "").upper()
        if tk not in tickers:
            continue
        v = s.get("score")
        v = int(v) if isinstance(v, (int, float)) and -2 <= v <= 2 else None
        got[tk] = {"score": v, "key_event": s.get("key_event"), "reason": s.get("reason"),
                   "model": llm.LAST_MODEL}            # chi ha risposto: Groq o la riserva OpenRouter
    return got


def _review_batch(snap, tickers, names, first, tier=TIER):
    blocks = _block(snap, tickers, names).split("\n\n")
    items = "\n\n".join(f"{b}\nFIRST SCORE: {first[tk]['score']:+d} - event: {first[tk].get('key_event') or '-'}"
                        for tk, b in zip(tickers, blocks))
    res = llm.chat_json([{"role": "user", "content": REVIEW_PROMPT.format(items=items)}],
                        tier=tier, effort="low", max_tokens=4000, tries=4, log=False)
    if not isinstance(res, dict) or not isinstance(res.get("reviews"), list):
        return None
    got = {}
    for r in res["reviews"]:
        tk = str(r.get("ticker") or "").upper()
        a = r.get("adjust")
        if tk in tickers and isinstance(a, (int, float)) and a in (-1, 0, 1):
            got[tk] = {"adjust": int(a), "review_reason": r.get("reason")}
    return got


def _batches(tks: list) -> list:
    return [tks[i:i + TICKERS_PER_CALL] for i in range(0, len(tks), TICKERS_PER_CALL)]


def save(day: str, snap: dict, path: str, scores: dict):
    """Storico (righe del giorno sostituite) + file della pagina NEWS."""
    rows = pd.DataFrame([{"day": day, "ticker": tk, **s} for tk, s in sorted(scores.items())])
    if os.path.exists(HISTORY):
        old = pd.read_csv(HISTORY)
        rows = pd.concat([old[old["day"] != day], rows], ignore_index=True)
    rows.sort_values(["day", "ticker"]).to_csv(HISTORY, index=False)
    snap["news_scores"] = scores
    with open(path, "w", encoding="utf-8") as f:
        json.dump(snap, f, ensure_ascii=False, separators=(",", ":"))


def _existing(day: str) -> dict:
    """Score gia' dati per il giorno (righe dello storico), {ticker: riga come dict}."""
    if not os.path.exists(HISTORY):
        return {}
    h = pd.read_csv(HISTORY)
    h = h[h["day"] == day]
    clean = lambda v: None if pd.isna(v) else (int(v) if isinstance(v, float) and v.is_integer() else v)
    return {r["ticker"]: {k: clean(v) for k, v in r.items() if k not in ("day", "ticker")} for _, r in h.iterrows()}


def build(day: str = None, with_review: bool = False, rescore: bool = False) -> dict | None:
    day = day or _latest_day()
    if not day:
        print("  news score: nessun giorno in web/daily")
        return None
    path = os.path.join(DAILY_DIR, f"{day}.json")
    snap = json.load(open(path, encoding="utf-8"))
    if not llm.available():
        print("  news score: nessuna chiave LLM configurata")
        return None
    tks = _followed(snap)
    if not tks:
        print("  news score: nessun titolo seguito con notizie")
        return None
    cons = cc._constituents()
    names = dict(zip(cons["ticker"], cons["Security"]))
    model = llm.PROVIDERS[0]["models"][TIER]
    # RERUN dello stesso giorno: gli score gia' dati restano (rifarli li cambierebbe per la sola
    # variabilita' del modello); si valutano solo i titoli nuovi, es. notizie recuperate dopo.
    # Si rivaluta solo chi ha PIU' notizie di quando e' stato valutato (es. notizie recuperate dopo).
    kept = {} if rescore else {tk: v for tk, v in _existing(day).items()
                               if tk in tks and v.get("method") == METHOD
                               and (v.get("n_headlines") or 0) >= len(_ticker_news(snap, tk))}
    tks = [tk for tk in tks if tk not in kept]

    # METODO aspects-v1: un titolo per chiamata, modelli alternati
    dead, scores, failed, rot = set(), {}, [], _rotation()
    scored_at = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")   # quando lo score e' noto:
    for i, tk in enumerate(tks):                                                    # si compra a un open DOPO
        asp, used = _score_aspects(snap, tk, names.get(tk, tk), rot[i % len(rot):] + rot[:i % len(rot)], dead)
        if i % 20 == 19:
            print(f"  news score: {i + 1}/{len(tks)} titoli", flush=True)
        if asp is None:
            failed.append(tk)
            continue
        sc, ok = verdict(asp)
        scores[tk] = {"score": sc, "passes": ok, "method": METHOD, "aspects": json.dumps(asp),
                      "key_event": ", ".join(f"{k} {v:+d}" for k, v in asp.items()) or None,
                      "reason": None if asp else "no fact in the headlines",
                      "score_1": sc, "model_1": used,
                      "n_headlines": len(_ticker_news(snap, tk)), "scored_at": scored_at}
    if failed:
        print(f"  news score: {len(failed)} titoli non valutati ({llm.LAST_ERROR}): {failed[:12]}")
    if dead:
        print(f"  news score: quota giornaliera finita su {sorted(dead)}")
    if not scores and tks:
        return None
    new = len(scores)
    scores = {**kept, **scores}
    save(day, snap, path, scores)
    dist = pd.Series([s["score"] for s in scores.values()]).value_counts(dropna=False).sort_index().to_dict()
    n_pass = sum(1 for s in scores.values() if s.get("passes") is True)
    print(f"  news score {day}: {len(scores)} titoli ({new} nuovi, {len(kept)} gia' valutati), "
          f"passano {n_pass}, distribuzione {dist}")
    return scores


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--day")
    ap.add_argument("--review", action="store_true", help="aggiunge il secondo giro di revisione (sperimentale)")
    ap.add_argument("--rescore", action="store_true", help="rivaluta anche i titoli gia' valutati nel giorno")
    a = ap.parse_args()
    raise SystemExit(0 if build(a.day, a.review, a.rescore) else 1)
