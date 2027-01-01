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

CLAUDE SUL PC (01/01/2027, deciso con l'utente): brief, voti degli 8-K e verifica dei buyback li fa Claude sul PC
(src.orchestrate.pc_llm, dall'attivita' pianificata delle valutazioni), con l'abbonamento: niente chiave API.
WHERE = "pc" -> il giro su GitHub salta questi passi (skip_here()); il codice di Groq/Gemini resta intatto e
WHERE = "github" lo riaccende com'era. Sul PC LLM_PROVIDER=claude manda OGNI chiamata di chat_json a `claude -p`
(senza strumenti, prompt di sistema minimo: ~900 token di contorno), qualunque fornitore chiedesse il chiamante.
"""
import glob
import json
import os
import re
import shutil
import ssl
import subprocess
import tempfile
import threading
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
WHERE = "pc"                  # "pc": brief/8-K/buyback con Claude sul PC, saltati su GitHub; "github": come prima
# modelli di Claude (alias di claude -p: seguono l'ultima versione). Il CONTROLLORE del brief (chi chiedeva Gemini)
# e' Sonnet: un modello diverso da chi scrive, come era Gemini per gpt-oss.
CLAUDE_MODELS = {"small": "opus", "large": "opus", "check": "sonnet"}
CLAUDE_SYSTEM = "You are a JSON API. Reply with one valid JSON object only: no prose, no code fences."
LAST_ERROR = None             # ultimo errore (fornitore, codice, messaggio): finisce nei file di stato
LAST_MODEL = None             # "fornitore:modello" dell'ultima risposta riuscita (gli score lo registrano)
LAST_USAGE = {}               # token dell'ultima risposta riuscita (prompt_tokens, completion_tokens, total_tokens)
# REGISTRO DELLE CHIAMATE A CLAUDE (01/01/2027): con LLM_USAGE_LOG=<file> ogni tentativo di _chat_claude aggiunge una
# riga JSON (passo LLM_STEP, modello, secondi, token, errore). pc_llm lo riassume in data/pc_llm_status.json: sul PC
# non c'e' il log di GitHub Actions, la traccia di cosa e' andato storto resta cosi' anche nel repo dei dati.
_USAGE_LOCK = threading.Lock()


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


def claude_on() -> bool:
    """Chiamate a Claude (claude -p) al posto di Groq/Gemini: solo sul PC, con LLM_PROVIDER=claude."""
    return os.environ.get("LLM_PROVIDER") == "claude"


def skip_here() -> bool:
    """Il passo LLM (brief, 8-K, buyback) si salta qui: sul giro di GitHub quando lo fa Claude sul PC."""
    return WHERE == "pc" and os.environ.get("GITHUB_ACTIONS") == "true"


def available() -> list:
    """Nomi dei fornitori con una chiave configurata."""
    if claude_on():
        return ["claude"]
    return [p["name"] for p in PROVIDERS if not p.get("explicit") and _key(p["key"])]


def has_gemini() -> bool:
    if claude_on():                                  # il controllore c'e': Sonnet (CLAUDE_MODELS["check"])
        return True
    return any(p["name"].startswith("gemini") and _key(p["key"]) for p in PROVIDERS)


def _claude_exe() -> str | None:
    """claude sul PATH o il piu' recente dentro l'estensione di VS Code (come run_eval.ps1)."""
    exe = shutil.which("claude")
    if exe:
        return exe
    found = glob.glob(os.path.expanduser(
        "~/.vscode/extensions/anthropic.claude-code-*/resources/native-binary/claude.exe"))
    return max(found, key=os.path.getmtime) if found else None


def _claude(messages: list, model: str, effort: str, timeout: int) -> tuple:
    """Una chiamata a `claude -p` senza strumenti ne' impostazioni del progetto; (testo, usage, modello vero)."""
    exe = _claude_exe()
    if not exe:
        raise RuntimeError("claude non trovato (PATH o estensione di VS Code)")
    cmd = [exe, "-p", "--model", model, "--tools", "", "--strict-mcp-config", "--setting-sources", "",
           "--no-session-persistence", "--system-prompt", CLAUDE_SYSTEM, "--output-format", "json"]
    if effort in ("low", "medium", "high"):
        cmd += ["--effort", effort]
    p = subprocess.run(cmd, input="\n\n".join(m["content"] for m in messages), capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=timeout, cwd=tempfile.gettempdir())
    try:
        out = json.loads(p.stdout)
    except Exception:
        raise RuntimeError(f"claude uscita {p.returncode}: {(p.stderr or p.stdout).strip()[:1000]}")
    if out.get("is_error") or out.get("subtype") != "success":
        raise RuntimeError(f"claude: {str(out.get('result') or out.get('api_error_status') or out.get('subtype'))[:1000]}")
    u = out.get("usage") or {}
    tin = sum(u.get(k) or 0 for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))
    used = next((m for m in (out.get("modelUsage") or {}) if not m.startswith("claude-haiku")), model)
    return out.get("result") or "", {"prompt_tokens": tin, "completion_tokens": u.get("output_tokens"),
                                     "total_tokens": tin + (u.get("output_tokens") or 0),
                                     "cost_usd": out.get("total_cost_usd")}, used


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
    if claude_on():
        return _chat_claude(messages, tier, timeout, tries, log, effort, model, meta)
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


def _chat_claude(messages, tier, timeout, tries, log, effort, model, meta) -> dict | None:
    """chat_json con Claude: chi chiedeva Gemini (il controllore) ha Sonnet, tutti gli altri Opus. Stesse regole
    di risposta (il primo oggetto JSON nel testo), stessi LAST_* e meta."""
    global LAST_ERROR, LAST_MODEL, LAST_USAGE
    want = CLAUDE_MODELS["check"] if (model or "").startswith("gemini") else CLAUDE_MODELS.get(tier, "opus")
    for k in range(max(tries, 2)):                   # almeno 2: una risposta senza JSON di solito si sistema
        t0, usage, used = time.time(), {}, want
        try:
            text, usage, used = _claude(messages, want, effort, max(timeout, 600))
            m = re.search(r"\{.*\}", text, re.DOTALL)
            if not m:
                raise ValueError(f"risposta senza JSON: {text[:300]!r}")
            res = json.loads(m.group())
            LAST_MODEL, LAST_USAGE = f"claude:{used}", usage
            meta.update(model=LAST_MODEL, usage=usage, error=None)
            _usage_log(used, time.time() - t0, usage, None)
            if log:
                print(f"  [llm claude] {used} {time.time() - t0:.0f}s, token {usage.get('prompt_tokens')} -> "
                      f"{usage.get('completion_tokens')}", flush=True)
            return res
        except Exception as e:
            LAST_ERROR = meta["error"] = f"claude {type(e).__name__}: {str(e)[:300]}"
            _usage_log(used, time.time() - t0, usage, f"{type(e).__name__}: {str(e)[:1000]}")
            if log:                                  # nel log il messaggio intero, nei file di stato 300 caratteri
                print(f"  [llm claude] {type(e).__name__}: {str(e)[:1000]} (tentativo {k + 1})", flush=True)
            time.sleep(5 * (k + 1))
    return None


def _usage_log(model: str, seconds: float, usage: dict, error: str | None):
    """Una riga nel registro LLM_USAGE_LOG, se c'e' (vedi _USAGE_LOCK). Mai un errore per colpa del registro."""
    path = os.environ.get("LLM_USAGE_LOG")
    if not path:
        return
    row = {"at": time.strftime("%Y-%m-%dT%H:%M:%S"), "step": os.environ.get("LLM_STEP") or "?", "model": model,
           "seconds": round(seconds, 1), "in": (usage or {}).get("prompt_tokens") or 0,
           "out": (usage or {}).get("completion_tokens") or 0, "error": error}
    try:
        with _USAGE_LOCK, open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    except Exception:
        pass
