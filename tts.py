import os
import re
import subprocess
import threading

_proc = None
_lock = threading.Lock()
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

_SCRIPT = (
    "Add-Type -AssemblyName System.Speech; "
    "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
    "$s.Speak($env:TTS_TEXT)"
)


def _clean(text):
    text = re.sub(r"```.*?```", " code block ", text, flags=re.S)
    text = re.sub(r"[A-Za-z]:\\[^\s]+", "a file", text)
    text = re.sub(r"https?://\S+", "a link", text)
    text = re.sub(r"[*_#`>|]", "", text)
    return re.sub(r"\s+", " ", text).strip()


def stop():
    global _proc
    with _lock:
        if _proc is not None and _proc.poll() is None:
            try:
                _proc.terminate()
            except OSError:
                pass
        _proc = None


def speak(text):
    global _proc
    stop()
    text = _clean(text or "")[:1500]
    if not text:
        return
    env = os.environ.copy()
    env["TTS_TEXT"] = text
    try:
        with _lock:
            _proc = subprocess.Popen(
                ["powershell", "-NoProfile", "-Command", _SCRIPT],
                env=env, creationflags=NO_WINDOW,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        pass