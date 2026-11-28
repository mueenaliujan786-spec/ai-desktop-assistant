import os

import tool_defs
import tools
from providers import ask_gemini, ask_ollama

# ---------- conversation memory ----------
HISTORY = []
MAX_TURNS = 12          # ~6 user/assistant exchanges


def reset_history():
    """Clear memory. Called by 'New chat' in the GUI."""
    HISTORY.clear()


def _history_text():
    """Flatten HISTORY into a plain transcript the AI can read."""
    if not HISTORY:
        return ""
    lines = []
    for turn in HISTORY:
        who = "User" if turn["role"] == "user" else "Assistant"
        lines.append(f"{who}: {turn['content']}")
    return "\n".join(lines)


def _remember(user_text, assistant_text):
    HISTORY.append({"role": "user", "content": user_text})
    HISTORY.append({"role": "assistant", "content": assistant_text})
    while len(HISTORY) > MAX_TURNS:
        HISTORY.pop(0)


def _with_context(text):
    """Prepend the recent transcript so the model can resolve follow-ups."""
    transcript = _history_text()
    if not transcript:
        return text
    return (
        "Recent conversation (use it to understand follow-up messages "
        "like 'the first one' or 'open it'):\n"
        f"{transcript}\n\n"
        f"New user message: {text}"
    )


# ---------- mode / status ----------
def get_mode():
    """Return 'online' if the internet and a Gemini key are available."""
    if tools.is_online() and os.getenv("GEMINI_API_KEY"):
        return "online"
    return "offline"


def _build_note(fallback_note):
    parts = []
    if fallback_note:
        parts.append(fallback_note)
    if tool_defs.ACTIONS:
        parts.append("Action result: " + " | ".join(tool_defs.ACTIONS))
    else:
        parts.append("No action was performed.")
    return "\n".join(parts)


# ---------- main entry ----------
def ask(text):
    """Return (mode_label, reply, note)."""
    tool_defs.ACTIONS.clear()
    fallback_note = ""
    prompt = _with_context(text)

    if get_mode() == "online":
        try:
            reply = ask_gemini(prompt)
            mode_label = "Online (Gemini)"
        except Exception:
            fallback_note = "Gemini was not available, so the local AI answered."
            reply = ask_ollama(prompt)
            mode_label = "Offline (Ollama)"
    else:
        reply = ask_ollama(prompt)
        mode_label = "Offline (Ollama)"

    _remember(text, reply or "")
    return mode_label, reply, _build_note(fallback_note)