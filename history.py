import json
import os
import re
import threading
from datetime import datetime
from pathlib import Path

BASE = Path(__file__).resolve().parent
HISTORY_DIR = BASE / "history"
HISTORY_DIR.mkdir(parents=True, exist_ok=True)

MAX_SESSIONS_SHOWN = 200
_RESERVED = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)),
             *(f"lpt{i}" for i in range(1, 10))}
_lock = threading.Lock()


def new_session_id():
    """Unique id for one chat, e.g. 20261203_104530_123456."""
    return datetime.now().strftime("%Y%m%d_%H%M%S_%f")


def _safe_stem(text):
    stem = "".join(c for c in (text or "") if c.isalnum() or c in " ._-")
    stem = stem.strip(" .")[:40]
    if not stem or stem.lower() in _RESERVED:
        stem = "chat_" + datetime.now().strftime("%Y%m%d_%H%M%S")
    return stem


def _clean_messages(transcript):
    out = []
    for item in transcript or []:
        try:
            role, text = item
        except (TypeError, ValueError):
            continue
        out.append([str(role), str(text)])
    return out


def save_session(session_name, transcript, session_id=None):
    """Saves one chat. With a session_id the same chat always updates the same file.
    Returns the file path, or None if there was nothing to save."""
    messages = _clean_messages(transcript)
    if not messages:
        return None

    if session_id:
        stem = re.sub(r"[^0-9A-Za-z_-]", "", str(session_id)) or new_session_id()
    else:
        stem = _safe_stem(session_name)           # old behaviour, kept for compatibility

    name = (session_name or "").strip()[:60] or "Chat"
    path = HISTORY_DIR / f"{stem}.json"
    tmp = HISTORY_DIR / f"{stem}.tmp"

    with _lock:
        HISTORY_DIR.mkdir(parents=True, exist_ok=True)
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"name": name, "messages": messages}, f, indent=2, ensure_ascii=False)
        os.replace(tmp, path)                     # safe swap: never leaves a half-written file
    return path


def load_session(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return None
    if not isinstance(data, dict):
        return None
    data["messages"] = _clean_messages(data.get("messages"))
    if not data["messages"]:
        return None
    return data


def get_all_sessions():
    """Returns [(name, path), ...], newest first."""
    found = []
    for f in HISTORY_DIR.glob("*.json"):
        try:
            mtime = f.stat().st_mtime
            data = json.loads(f.read_text(encoding="utf-8"))
            if not isinstance(data, dict) or not data.get("messages"):
                continue
            found.append((mtime, str(data.get("name") or f.stem), f))
        except Exception:
            continue
    found.sort(key=lambda x: x[0], reverse=True)
    return [(name, f) for _, name, f in found[:MAX_SESSIONS_SHOWN]]


def delete_session(path):
    try:
        Path(path).unlink()
        return True
    except OSError:
        return False