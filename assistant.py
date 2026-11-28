import os

import tool_defs
import tools
from providers import ask_gemini, ask_ollama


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


def ask(text):
    """Return (mode_label, reply, note)."""
    tool_defs.ACTIONS.clear()
    fallback_note = ""
    if get_mode() == "online":
        try:
            reply = ask_gemini(text)
            return "Online (Gemini)", reply, _build_note(fallback_note)
        except Exception:
            fallback_note = "Gemini was not available, so the local AI answered."
    reply = ask_ollama(text)
    return "Offline (Ollama)", reply, _build_note(fallback_note)