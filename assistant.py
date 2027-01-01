import os
import json
import time
import logging
import threading

import settings
import tool_defs
import tools
import tts
from providers import ask_gemini, ask_ollama, Cancelled

log = logging.getLogger("assistant")

HISTORY_FILE = tools.BASE / "chat_history.json"
HISTORY = []
_LOCK = threading.Lock()
ONLINE_TTL = 5
MAX_HISTORY = 40          # keep only the last 40 messages (20 question/answer pairs)
_online_cache = (0.0, False)


# ---------- history helpers ----------
def _clean_messages(messages):
    """Return a safe copy of a message list:
    - only 'user' / 'assistant' roles with non-empty text
    - two messages in a row from the same role are merged into one
    - the list always starts with a 'user' message
    """
    out = []
    for m in messages:
        if not isinstance(m, dict):
            continue
        role = m.get("role")
        content = m.get("content")
        if role not in ("user", "assistant") or not isinstance(content, str):
            continue
        if not content.strip():
            continue
        if out and out[-1]["role"] == role:
            out[-1]["content"] += "\n\n" + content
        else:
            out.append({"role": role, "content": content})
    while out and out[0]["role"] != "user":
        out.pop(0)
    return out


def _trim_history():
    """Keep HISTORY short and make sure it starts with a user message."""
    if len(HISTORY) > MAX_HISTORY:
        del HISTORY[:len(HISTORY) - MAX_HISTORY]
    while HISTORY and HISTORY[0]["role"] != "user":
        del HISTORY[0]


# ---------- history on disk ----------
def _load_history():
    try:
        if HISTORY_FILE.exists():
            data = json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
            if isinstance(data, list):
                HISTORY.extend(_clean_messages(data))
                _trim_history()
    except (OSError, ValueError) as e:
        log.warning("Could not load history: %s", e)


def _save_history():
    try:
        _trim_history()
        tmp = HISTORY_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(HISTORY, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, HISTORY_FILE)
    except OSError as e:
        log.warning("Could not save history: %s", e)


_load_history()


def reset_history():
    """Clear memory (and the saved file). Called by 'New chat'."""
    with _LOCK:
        HISTORY.clear()
        try:
            HISTORY_FILE.unlink(missing_ok=True)
        except OSError:
            pass


def load_history_from_transcript(transcript):
    """Load a saved UI transcript back into AI memory so old chats are remembered.
    transcript = [("You", text), ("Assistant", text), ...]
    """
    msgs = []
    for item in transcript:
        try:
            role, text = item
        except (TypeError, ValueError):
            continue
        ai_role = "user" if role in ("You", "user") else "assistant"
        # Strip any hidden tool notes to avoid confusing the AI
        clean = str(text).split("\n[Tool results]")[0]
        msgs.append({"role": ai_role, "content": clean})
    with _LOCK:
        HISTORY.clear()
        HISTORY.extend(_clean_messages(msgs))
        _trim_history()
        _save_history()


def get_display_history():
    """[(role, text)] for showing the old chat, without the hidden tool notes."""
    out = []
    for t in list(HISTORY):
        text = t["content"]
        cut = text.find("\n[Tool results]")
        if cut != -1:
            text = text[:cut]
        out.append((t["role"], text))
    return out


def _discard_turn(text, start_len, summary):
    """A reply failed or was stopped. Remove the half-finished messages from memory.
    If an action (delete file, open app...) already ran, keep a short record of it
    so the AI still knows it happened."""
    del HISTORY[start_len:]
    if tool_defs.ACTIONS:
        done = " | ".join(str(a) for a in tool_defs.ACTIONS)
        HISTORY.append({"role": "user", "content": text})
        HISTORY.append({"role": "assistant",
                        "content": f"{summary} Actions that already ran: {done}"})
    _save_history()


def stop():
    """Stop button: cancels searches, AI replies and speech."""
    tool_defs.STOP_EVENT.set()
    tts.stop()


# ---------- mode ----------
def set_preference(pref):
    pref = (pref or "auto").lower()
    if pref not in ("auto", "online", "offline"):
        pref = "auto"
    settings.set_value("mode", pref)


def get_preference():
    return settings.get("mode")


def _internet_ok():
    global _online_cache
    now = time.time()
    if now - _online_cache[0] < ONLINE_TTL:
        return _online_cache[1]
    try:
        ok = bool(tools.is_online())
    except Exception:
        ok = False
    _online_cache = (now, ok)
    return ok


def get_mode():
    if get_preference() == "offline":
        return "offline"
    if os.getenv("GEMINI_API_KEY") and _internet_ok():
        return "online"
    return "offline"


def _build_note(extra=""):
    parts = []
    if extra:
        parts.append(extra)
    if tool_defs.ACTIONS:
        parts.append("Action result: " + " | ".join(str(a) for a in tool_defs.ACTIONS))
    else:
        parts.append("No action was performed.")
    return "\n".join(parts)


def _ask_offline(text, on_token):
    try:
        return ask_ollama(text, HISTORY, on_token), "Offline (Ollama)"
    except Cancelled:
        raise
    except Exception as e:
        log.exception("Ollama failed")
        return (f"The local AI failed: {e}\n"
                "Check that Ollama is running (open a terminal and run: ollama serve)."), "Error"


# ---------- main entry ----------
def ask(text, on_token=None):
    """Return (mode_label, reply, note). on_token(str) streams text; on_token(None) resets it."""
    with _LOCK:
        tool_defs.ACTIONS.clear()
        tool_defs.STOP_EVENT.clear()
        note = ""
        start_len = len(HISTORY)   # remember where this turn starts, so we can undo it
        try:
            if get_mode() == "online":
                try:
                    reply = ask_gemini(text, HISTORY, on_token)
                    _save_history()
                    return "Online (Gemini)", reply or "", _build_note()
                except Cancelled:
                    raise
                except Exception as e:
                    log.exception("Gemini failed")
                    if tool_defs.ACTIONS:
                        msg = (f"Gemini failed after an action already ran ({e}). "
                               "I did not retry, to avoid doing it twice.")
                        _discard_turn(text, start_len, "The reply failed.")
                        return "Error", msg, _build_note()
                    _discard_turn(text, start_len, "")
                    note = "Gemini was not available, so the local AI answered."
                    if on_token:
                        on_token(None)
            elif get_preference() == "online":
                note = "Online mode is not available (no internet or API key), so the local AI answered."

            reply, label = _ask_offline(text, on_token)
            if label == "Error":
                _discard_turn(text, start_len, "The local AI failed to answer.")
            else:
                _save_history()
            return label, reply or "", _build_note(note)
        except Cancelled:
            _discard_turn(text, start_len, "The request was stopped before a reply.")
            return "Stopped", "Stopped.", _build_note()