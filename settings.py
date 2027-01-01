import json
import logging
import os
import re
import threading
from pathlib import Path

try:
    from tools import BASE
except Exception:                       # still works if tools.py cannot be imported
    BASE = Path(__file__).resolve().parent

log = logging.getLogger("settings")

SETTINGS_FILE = BASE / "settings.json"
ENV_FILE = BASE / ".env"

SETTINGS_VERSION = 1
DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"

DEFAULTS = {
    "settings_version": SETTINGS_VERSION,
    "gemini_model": DEFAULT_GEMINI_MODEL,
    "gemini_timeout": 30,
    "ollama_model": "qwen2.5:3b",
    "voice_seconds": 30,
    "whisper_model": "base.en",         # legacy: no longer used by the app
    "speak_replies": False,
    "mode": "auto",
}

MODES = ("auto", "online", "offline")

_lock = threading.RLock()
_data = None

_ENV_LINE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$")
_KEY_LINE = re.compile(r"^\s*(?:export\s+)?GEMINI_API_KEY\s*=")


# ---------------------------------------------------------------- .env
def _parse_env_line(line):
    line = line.strip()
    if not line or line.startswith("#"):
        return None
    m = _ENV_LINE.match(line)
    if not m:
        return None
    key, val = m.group(1), m.group(2).strip()
    if len(val) >= 2 and val[0] == val[-1] and val[0] in "\"'":
        val = val[1:-1]
    else:
        val = re.split(r"\s+#", val, maxsplit=1)[0].strip()
    return key, val


def _load_env():
    """Values in .env win over inherited Windows variables, so a key saved in the
    app is the one that is used after a restart."""
    try:
        if not ENV_FILE.exists():
            return
        text = ENV_FILE.read_text(encoding="utf-8-sig")
    except (OSError, ValueError) as e:
        log.warning("Could not read .env: %s", e)
        return
    for line in text.splitlines():
        item = _parse_env_line(line)
        if item and item[1]:
            os.environ[item[0]] = item[1]


# ---------------------------------------------------------------- settings.json
def _is_retired(name):
    name = (name or "").strip().lower()
    return (name in ("gemini-2.5-flash", "gemini-pro", "gemini-pro-vision")
            or name.startswith(("gemini-1.5", "gemini-1.0")))


def _coerce(key, value):
    """Converts a value to the right type and range. Falls back to the default."""
    default = DEFAULTS[key]
    try:
        if key == "gemini_model":
            name = str(value).strip().replace("models/", "")
            return name or DEFAULT_GEMINI_MODEL
        if key in ("ollama_model", "whisper_model"):
            return str(value).strip() or default
        if key == "mode":
            mode = str(value).strip().lower()
            return mode if mode in MODES else default
        if key in ("voice_seconds", "gemini_timeout"):
            return max(5, min(120, int(float(value))))
        if key == "speak_replies":
            if isinstance(value, str):
                return value.strip().lower() in ("1", "true", "yes", "on")
            return bool(value)
        if key == "settings_version":
            return SETTINGS_VERSION
    except (TypeError, ValueError):
        pass
    return default


def _save_locked():
    try:
        tmp = SETTINGS_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(_data, indent=2), encoding="utf-8")
        os.replace(tmp, SETTINGS_FILE)
        return True
    except OSError as e:
        log.warning("Could not save settings: %s", e)
        return False


def _load():
    global _data
    with _lock:
        if _data is not None:
            return _data
        data = dict(DEFAULTS)
        needs_save = False
        try:
            if SETTINGS_FILE.exists():
                saved = json.loads(SETTINGS_FILE.read_text(encoding="utf-8-sig"))
                if not isinstance(saved, dict):
                    raise ValueError("settings.json is not an object")
                for k in DEFAULTS:
                    if k in saved:
                        data[k] = _coerce(k, saved[k])
                if int(saved.get("settings_version", 0) or 0) < SETTINGS_VERSION:
                    # one-time upgrade: replace a retired model, then never touch it again
                    if _is_retired(data["gemini_model"]):
                        data["gemini_model"] = DEFAULT_GEMINI_MODEL
                    data["settings_version"] = SETTINGS_VERSION
                    needs_save = True
        except (ValueError, TypeError) as e:
            log.warning("settings.json is damaged, using defaults: %s", e)
            try:
                os.replace(SETTINGS_FILE, SETTINGS_FILE.with_suffix(".bad"))
            except OSError:
                pass
        except OSError as e:
            log.warning("Could not read settings: %s", e)
        _data = data
        if needs_save:
            _save_locked()
        return _data


# ---------------------------------------------------------------- public API
def get(key):
    with _lock:
        return _load().get(key, DEFAULTS.get(key))


def update(values):
    """Saves several settings. Returns True if the file was written."""
    with _lock:
        data = _load()
        for k, v in values.items():
            if k in DEFAULTS and k != "settings_version":
                data[k] = _coerce(k, v)
        return _save_locked()


def set_value(key, value):
    return update({key: value})


def reload():
    """Forgets the cached values, so the next get() reads the file again."""
    global _data
    with _lock:
        _data = None


def api_key():
    return os.environ.get("GEMINI_API_KEY", "").strip()


def save_api_key(key):
    """Saves the Gemini key to .env and to this running app. Returns True if saved."""
    key = "".join(str(key or "").split()).strip("\"'")
    with _lock:
        lines = []
        try:
            if ENV_FILE.exists():
                lines = ENV_FILE.read_text(encoding="utf-8-sig").splitlines()
        except (OSError, ValueError) as e:
            log.warning("Could not read .env, key not saved: %s", e)
            return False            # never overwrite a file that could not be read

        out, done = [], False
        for line in lines:
            if _KEY_LINE.match(line):
                if key and not done:
                    out.append(f"GEMINI_API_KEY={key}")
                    done = True
            else:
                out.append(line)
        if key and not done:
            out.append(f"GEMINI_API_KEY={key}")

        if key:
            os.environ["GEMINI_API_KEY"] = key
        else:
            os.environ.pop("GEMINI_API_KEY", None)

        try:
            tmp = ENV_FILE.with_name(".env.tmp")
            tmp.write_text(("\n".join(out) + "\n") if out else "", encoding="utf-8")
            os.replace(tmp, ENV_FILE)
            return True
        except OSError as e:
            log.warning("Could not write .env: %s", e)
            return False


_load_env()


if __name__ == "__main__":
    print("Settings file:", SETTINGS_FILE, "| exists:", SETTINGS_FILE.exists())
    print(".env file:", ENV_FILE, "| exists:", ENV_FILE.exists())
    print("Gemini model:", get("gemini_model"))
    print("Ollama model:", get("ollama_model"))
    print("Mode:", get("mode"))
    k = api_key()
    print("Gemini key loaded:", "yes, length " + str(len(k)) if k else "NO")