"""
llm.py — Modulo UNICO per le chiamate LLM del progetto (API compatibile OpenAI).

Fornitori in ordine di preferenza, scelti in base alle chiavi disponibili (ambiente o key.env):
  1. Groq        GROQ_API_KEY        gratuito: 1.000 richieste/giorno, 8.000 token/minuto e 200.000 token/GIORNO
                                     per modello (il 29/10 le prove hanno esaurito il giorno del 120b)
  2. OpenRouter  OPENROUTER_API_KEY  riserva facoltativa (modelli ':free', ~50 richieste/giorno)
Se il primo fornitore fallisce (errore di rete, limite esaurito, JSON non valido) si passa al successivo.

Due livelli di modello:
  small  compiti strutturati e brevi (estrazione eventi, verifica buyback)
  large  sintesi su molti dati (brief di mercato)
I modelli gpt-oss "ragionano" prima di rispondere: max_tokens deve lasciare spazio al ragionamento
(con 20 token la risposta torna VUOTA), e reasoning_effort regola quanto ragionano.

Uso:  from src.llm import chat_json
      res = chat_json([{"role": "user", "content": prompt}], tier="small")   # -> dict o None
"""
import json
import os
import re
import ssl
import time
import urllib.error
import urllib.request

import certifi

from src.paths import KEY_FILE

_SSL = ssl.create_default_context(cafile=certifi.where())

PROVIDERS = [
    {"name": "groq", "key": "GROQ_API_KEY", "url": "https://api.groq.com/openai/v1/chat/completions",
     "models": {"small": "openai/gpt-oss-20b", "large": "openai/gpt-oss-120b"}},
    # SECONDA CHIAVE Groq (facoltativa): stessi modelli, quota separata. Il news score la alterna con la
    # prima; per gli altri compiti e' la prima riserva, prima di OpenRouter (modello diverso).
    {"name": "groq2", "key": "GROQ_API_KEY_2", "url": "https://api.groq.com/openai/v1/chat/completions",
     "models": {"small": "openai/gpt-oss-20b", "large": "openai/gpt-oss-120b"}},
    # altre chiavi Groq (account diversi, quota separata: 200k token/giorno ciascuna), fino a GROQ_API_KEY_12.
    # Quelle non configurate si saltano; gli 8-K (release score) le usano tutte in parallelo.
    *({"name": f"groq{n}", "key": f"GROQ_API_KEY_{n}", "url": "https://api.groq.com/openai/v1/chat/completions",
       "models": {"small": "openai/gpt-oss-20b", "large": "openai/gpt-oss-120b"}} for n in range(3, 13)),
    # RISERVA (29/10/2026): i gpt-oss non sono piu' gratuiti su OpenRouter ("unavailable for free").
    # Nemotron Ultra 550B (grande) e Nemotron 3.5 Super (piccolo): gratuiti, provati su un titolo misto
    # (FFIV "beats but stock drops" -> 0). MODELLO DIVERSO da Groq: gli score ne registrano il nome.
    # no_json: modelli senza response_format (la risposta si legge comunque cercando il JSON nel testo).
    {"name": "openrouter", "key": "OPENROUTER_API_KEY", "url": "https://openrouter.ai/api/v1/chat/completions",
     "models": {"small": "nvidia/nemotron-3.5-super-vl:free", "large": "nvidia/nemotron-3-ultra-550b-a55b:free"},
     "no_json": {"nvidia/nemotron-3-ultra-550b-a55b:free"}},
    # GEMINI (07/11): CONTROLLORE del brief, un modello DIVERSO da chi scrive (gpt-oss sbagliava le stesse cose che
    # doveva trovare). explicit = solo se chiesto (model="gemini:<modello>"), mai come riserva automatica.
    # API NATIVA (generateContent): quella compatibile OpenAI risponde 402 "prepayment credits depleted" anche per i
    # modelli gratuiti, la nativa no (provato il 07/11 con gemini-3-flash-preview). Chiave GEMINI_API_KEY[_<n>].
    *({"name": "gemini" if n == 0 else f"gemini{n}", "key": "GEMINI_API_KEY" if n == 0 else f"GEMINI_API_KEY_{n}",
       "url": "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent", "explicit": True,
       "native": "gemini", "models": {"small": "gemini-3-flash-preview", "large": "gemini-3-flash-preview"}}
      for n in range(0, 10)),
]
GEMINI_CHECK = "gemini:gemini-3-flash-preview"
EFFORT = {"small": "low", "large": "medium"}
LAST_ERROR = None             # ultimo errore (fornitore, codice, messaggio): finisce nei file di stato
LAST_MODEL = None             # "fornitore:modello" dell'ultima risposta riuscita (gli score lo registrano)
LAST_USAGE = {}               # token dell'ultima risposta riuscita (prompt_tokens, completion_tokens, total_tokens)


def _paid_policy(name: str) -> bool:
    """CHIAVI GROQ PER AMBIENTE (09/11, deciso con l'utente): GROQ_API_KEY e' A PAGAMENTO (250k token/minuto).
    - giro schedulato (GitHub Actions): SOLO la chiave a pagamento; le gratuite di altri account no (account
      multipli = rischio blocco, 6 gia' bloccate il 07/11)
    - in locale (prove, sviluppo): SOLO le gratuite; la chiave a pagamento solo con LLM_PAID=1"""
    if not name.startswith("GROQ_API_KEY"):
        return True
    paid = name == "GROQ_API_KEY"
    if os.environ.get("GITHUB_ACTIONS") == "true":
        return paid
    return (not paid) or os.environ.get("LLM_PAID") == "1"


def _key(name: str) -> str | None:
    if not _paid_policy(name):
        return None
    if os.environ.get(name):
        return os.environ[name]
    try:
        with open(KEY_FILE, encoding="utf-8") as f:
            for line in f:
                m = re.match(rf"\s*{name}\s*=\s*['\"]?([^'\"\s]+)", line)
                if m:
                    return m.group(1)
    except FileNotFoundError:
        pass
    return None


def available() -> list:
    """Nomi dei fornitori con una chiave configurata."""
    return [p["name"] for p in PROVIDERS if not p.get("explicit") and _key(p["key"])]


def has_gemini() -> bool:
    return any(p["name"].startswith("gemini") and _key(p["key"]) for p in PROVIDERS)


def _post(p: dict, key: str, body: dict, timeout: int) -> dict:
    req = urllib.request.Request(p["url"], data=json.dumps(body).encode(),
                                 headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json",
                                          "User-Agent": "stock-research"})
    return json.loads(urllib.request.urlopen(req, timeout=timeout, context=_SSL).read())


def _gemini(p: dict, key: str, body: dict, timeout: int) -> tuple:
    """Chiamata all'API nativa di Gemini; ritorna (testo, usage nel formato OpenAI)."""
    text = "\n\n".join(m["content"] for m in body["messages"])
    req_body = {"contents": [{"role": "user", "parts": [{"text": text}]}],
                "generationConfig": {"temperature": 0, "maxOutputTokens": body["max_tokens"],
                                     "responseMimeType": "application/json"}}
    req = urllib.request.Request(p["url"].format(model=body["model"]), data=json.dumps(req_body).encode(),
                                 headers={"x-goog-api-key": key, "Content-Type": "application/json",
                                          "User-Agent": "stock-research"})
    out = json.loads(urllib.request.urlopen(req, timeout=timeout, context=_SSL).read())
    cand = (out.get("candidates") or [{}])[0]
    parts = (cand.get("content") or {}).get("parts") or []
    txt = "".join(x.get("text", "") for x in parts if not x.get("thought"))
    if not txt:
        raise ValueError(f"nessuna risposta: {cand.get('finishReason') or str(out)[:200]}")
    u = out.get("usageMetadata") or {}
    return txt, {"prompt_tokens": u.get("promptTokenCount"), "completion_tokens": u.get("candidatesTokenCount"),
                 "reasoning_tokens": u.get("thoughtsTokenCount"), "total_tokens": u.get("totalTokenCount")}


def chat_json(messages: list, tier: str = "small", max_tokens: int = 4000, timeout: int = 120,
              tries: int = 3, log: bool = True, effort: str = None, model: str = None,
              meta: dict = None, min_wait: float = 20) -> dict | None:
    """Chiamata con risposta JSON. Prova i fornitori in ordine; per ognuno ritenta su errori di rete,
    limiti al minuto (429: attende) e JSON non valido. None se falliscono tutti.
    Il limite di token al minuto e' PER MODELLO: chi fa molte chiamate puo' alternare tier="small" e
    tier="large" in parallelo per raddoppiare la capacita'. effort sostituisce il ragionamento di
    default del tier (EFFORT): un compito semplice sul modello grande non ha bisogno di "medium".
    model: un modello preciso e solo quello, senza riserve: "openai/gpt-oss-20b" (prima chiave Groq) o
    "groq2:openai/gpt-oss-20b" (fornitore:modello). Serve a chi alterna i modelli (news score).
    meta: dict riempito con model / usage / error di QUESTA chiamata. Serve a chi chiama in parallelo
    (release score, una chiave per thread): LAST_MODEL / LAST_USAGE / LAST_ERROR sono globali e con piu'
    chiamate contemporanee si mescolerebbero.
    min_wait: attesa minima dopo un 429 (al minuto), che cresce a ogni tentativo. 20 s per chi fa poche
    chiamate in fila (brief); chi alterna molte chiavi in parallelo passa 0 e aspetta solo quanto dice
    Groq ("try again in 1.4s"): 20 s fissi erano tempo buttato."""
    global LAST_ERROR, LAST_MODEL, LAST_USAGE
    meta = {} if meta is None else meta
    # MODALITA' VELOCE per le prove (LLM_FAST=1): un tentativo, 20 s al massimo, nessuna attesa dopo un
    # rifiuto. Una prova o va o fallisce subito col motivo; il cron (senza la variabile) resta com'e'.
    fast = os.environ.get("LLM_FAST") == "1"
    if fast:
        tries, timeout = 1, min(timeout, 20)
    if not available():
        LAST_ERROR = meta["error"] = "nessuna chiave LLM configurata (GROQ_API_KEY / OPENROUTER_API_KEY)"
    if model:
        head, _, rest = model.partition(":")       # "groq2:openai/gpt-oss-20b" oppure solo il modello
        name, m = (head, rest) if head in {x["name"] for x in PROVIDERS} else ("groq", model)
        if name == "gemini":
            # tutte le chiavi Gemini, dalla piu' recente (numero piu' alto): se una e' senza credito (402) si passa alla
            # successiva (07/11: GEMINI_API_KEY esaurita, GEMINI_API_KEY_6 funzionante)
            providers = [dict(x, models={tier: m}) for x in PROVIDERS[::-1] if x["name"].startswith("gemini")]
        else:
            base = next(x for x in PROVIDERS if x["name"] == name)
            providers = [dict(base, models={tier: m})]
    else:
        providers = [p for p in PROVIDERS if not p.get("explicit")]
    for p in providers:
        key = _key(p["key"])
        if not key:
            continue
        body = {"model": p["models"][tier], "messages": messages, "max_tokens": max_tokens, "temperature": 0}
        if p["models"][tier] not in p.get("no_json", ()):
            body["response_format"] = {"type": "json_object"}
        if p["name"].startswith("groq"):                # i gpt-oss regolano il ragionamento
            body["reasoning_effort"] = effort or EFFORT[tier]
        for k in range(tries):
            try:
                if p.get("native") == "gemini":
                    text, usage = _gemini(p, key, body, timeout)
                else:
                    out = _post(p, key, body, timeout)
                    if not out.get("choices"):              # OpenRouter: errore dentro una risposta 200
                        raise ValueError(f"nessuna risposta: {str(out.get('error') or out)[:200]}")
                    text, usage = out["choices"][0]["message"].get("content") or "", out.get("usage") or {}
                m = re.search(r"\{.*\}", text, re.DOTALL)
                if not m:
                    raise ValueError("risposta senza JSON (vuota o troncata?)")
                res = json.loads(m.group())
                LAST_MODEL = f"{p['name']}:{p['models'][tier]}"
                LAST_USAGE = usage
                meta.update(model=LAST_MODEL, usage=LAST_USAGE, error=None)
                return res
            except urllib.error.HTTPError as e:
                wait = float(e.headers.get("retry-after") or 0) if e.headers else 0
                try:                                         # il messaggio del fornitore spiega il perche'
                    detail = " ".join(e.read().decode("utf-8", "ignore")[:400].split())   # 400: ci sta "try again in Xs"
                except Exception:
                    detail = ""
                LAST_ERROR = meta["error"] = f"{p['name']} HTTP {e.code}: {detail}"
                if log:
                    print(f"  [llm {p['name']}] HTTP {e.code} (tentativo {k + 1}): {detail}")
                if e.code in (401, 402, 403) or "restricted" in detail:
                    break                                   # chiave non valida, bloccata o senza credito: inutile ritentare
                # QUOTA GIORNALIERA esaurita (Groq: "tokens per day (TPD)" / "requests per day"): non si libera
                # in pochi secondi -> subito il fornitore di riserva, senza i tentativi con attesa
                if e.code == 429 and re.search(r"per day|TPD|RPD", detail, re.I):
                    break
                # 413 "Request too large ... tokens per minute" di Groq e' anche lui il budget del minuto
                # (la stessa richiesta passa a budget pieno, verificato il 28/10): si aspetta come per il 429
                # 429: il retry-after di Groq e' il tempo per QUESTA richiesta, ma il budget si ricarica
                # piano mentre le chiamate in fila lo consumano (brief + verifica: 3 tentativi bruciati in
                # pochi secondi il 29/10) -> almeno 20 s in piu' a ogni tentativo
                if fast:
                    break                                   # prova veloce: niente attese, avanti
                said = re.search(r"try again in (?:(\d+)m)?([\d.]+)s", detail)
                if said:                                    # il tempo esatto detto da Groq, piu' preciso dell'header
                    wait = max(wait, int(said.group(1) or 0) * 60 + float(said.group(2)))
                time.sleep(min(max(wait + 1, min_wait * (k + 1)), 65) if e.code == 429
                           else 61 if e.code == 413 else 3 * (k + 1))
            except Exception as e:
                LAST_ERROR = meta["error"] = f"{p['name']} {type(e).__name__}: {str(e)[:200]}"
                if log:
                    print(f"  [llm {p['name']}] {type(e).__name__}: {e} (tentativo {k + 1})")
                if not fast:
                    time.sleep(3 * (k + 1))
    return None
