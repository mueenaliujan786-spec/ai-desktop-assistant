import datetime
import json
import os
import re
import ssl
import sys
import time
import urllib.error
import urllib.request

import settings                      # loads the key from .env

PLACE = "Karachi, Pakistan"          # used for local prices
WEB_MODEL = ""                       # optional: a model to try first (empty = Settings model)
FALLBACK_MODELS = [
    "gemini-2.5-flash-lite", "gemini-flash-lite-latest", "gemini-3.1-flash-lite",
    "gemini-3.5-flash", "gemini-flash-latest",
]
MAX_SECONDS = 70                     # total time for all models together

last_log = []                        # what happened with each model (for debugging)
last_model = ""

# questions about code, writing or explanations stay with the normal AI
_SKIP = re.compile(r"^(?:write|explain|define|what does|how do i|how to|create|make|"
                   r"generate|code|debug|fix|translate|summarize|summarise)\b")

# words that mean the answer changes over time
_LIVE = re.compile(
    r"\b(?:price|prices|rate|rates|exchange rate|gold|silver|petrol|diesel|dollar|usd|pkr|"
    r"euro|bitcoin|btc|crypto|stock|stocks|share price|psx|kse|news|headlines|latest|"
    r"breaking|score|scores|match|winner|who won|trending|current|currently|right now|"
    r"this week|election|results?)\b"
    r"|who is the (?:current )?(?:president|prime minister|ceo|chief minister|governor)"
    r"|search (?:the )?(?:web|internet|online)|look up online")


def needs_web(text):
    t = " ".join(str(text).lower().split()).rstrip(".!?")
    if not t or len(t.split()) > 30 or _SKIP.match(t):
        return False
    return bool(_LIVE.search(t))


def _contexts():
    contexts = [ssl.create_default_context()]
    try:
        import certifi
        contexts.append(ssl.create_default_context(cafile=certifi.where()))
    except Exception:
        pass
    return contexts


def _system_prompt():
    now = datetime.datetime.now().strftime("%A, %d %B %Y, %I:%M %p")
    return ("You are the voice assistant inside a Windows desktop app. "
            f"Today is {now}. The user is in {PLACE}. "
            "Use Google Search for anything that changes over time. "
            "Answer in plain text with no markdown, in at most 70 words. "
            "Give the number or fact first, with its unit and the date or source it is from. "
            "For prices use Pakistani rupees (PKR) unless the user asks for another currency. "
            "If you could not find a reliable current figure, say so instead of guessing.")


def _model_chain():
    chain = []
    for m in [WEB_MODEL, settings.get("gemini_model")] + FALLBACK_MODELS:
        m = str(m or "").replace("models/", "").strip()
        if m and m not in chain:
            chain.append(m)
    return chain


def _post(model, body, key, timeout):
    """Returns (status, text). status 0 means no connection."""
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    req = urllib.request.Request(url, data=body, headers={
        "Content-Type": "application/json", "x-goog-api-key": key})
    last = None
    for ctx in _contexts():
        try:
            with urllib.request.urlopen(req, timeout=timeout, context=ctx) as r:
                return r.status, r.read().decode("utf-8")
        except urllib.error.HTTPError as e:
            raw = e.read().decode("utf-8", "replace")
            try:
                msg = json.loads(raw)["error"]["message"]
            except Exception:
                msg = raw
            return e.code, msg
        except urllib.error.URLError as e:
            last = e
            if not isinstance(e.reason, ssl.SSLError):
                break
        except Exception as e:
            last = e
            break
    return 0, f"No connection to Google: {str(last)[:100]}"


def _extract(raw):
    try:
        cand = (json.loads(raw).get("candidates") or [None])[0]
    except ValueError:
        return ""
    if not cand:
        return ""
    parts = (cand.get("content") or {}).get("parts") or []
    text = "".join(p.get("text", "") for p in parts if not p.get("thought")).strip()
    if not text:
        return ""
    sources = []
    for chunk in (cand.get("groundingMetadata") or {}).get("groundingChunks") or []:
        title = (chunk.get("web") or {}).get("title")
        if title and title not in sources:
            sources.append(title)
    if sources:
        text += "\nSource: " + ", ".join(sources[:3])
    return text


def _friendly():
    joined = " ".join(last_log)
    if "HTTP 429" in joined:
        return "The free quota for Gemini web search is used up (it usually resets after a day)."
    if "No connection" in joined:
        return "There is no connection to Google."
    if not last_log:
        return "Unknown error."
    return last_log[-1][:150]


def answer(question, timeout=40):
    """Returns (text, error). Exactly one of them is None."""
    global last_log, last_model
    last_log, last_model = [], ""
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key:
        return None, "No Gemini key. Add it in Settings."
    body = json.dumps({
        "systemInstruction": {"parts": [{"text": _system_prompt()}]},
        "contents": [{"role": "user", "parts": [{"text": str(question)}]}],
        "tools": [{"google_search": {}}],
    }).encode("utf-8")

    started = time.monotonic()
    for model in _model_chain():
        if time.monotonic() - started > MAX_SECONDS:
            last_log.append("time limit reached")
            break
        status, data = _post(model, body, key, timeout)
        if status == 200:
            text = _extract(data)
            if text:
                last_model = model
                return text, None
            last_log.append(f"{model}: empty answer")
            continue
        last_log.append(f"{model}: HTTP {status} {str(data)[:90]}")
        if status in (0, 401):          # no connection or bad key: other models will not help
            break
    return None, _friendly()


if __name__ == "__main__":
    q = " ".join(sys.argv[1:]) or "what is the rate of gold today"
    print("Question:", q)
    print("Goes to web search:", needs_web(q))
    ans, err = answer(q)
    print(ans if ans else "FAILED: " + err)
    print("Model used:", last_model or "(none)")
    for line in last_log:
        print("  tried ->", line)