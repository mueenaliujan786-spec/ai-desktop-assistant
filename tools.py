import socket
import subprocess
from pathlib import Path
from urllib.parse import urlparse

import requests

BASE = Path(r"E:\ai-assistant")
WORKSPACE = BASE / "workspace"
DOWNLOADS = BASE / "downloads"
WORKSPACE.mkdir(exist_ok=True)
DOWNLOADS.mkdir(exist_ok=True)

MAX_DOWNLOAD_MB = 50

# Only these apps can be opened
ALLOWED_APPS = {
    "notepad": ["notepad.exe"],
    "calculator": ["calc.exe"],
    "paint": ["mspaint.exe"],
    "explorer": ["explorer.exe"],
    "chrome": ["cmd", "/c", "start", "", "chrome"],
}


def is_online():
    try:
        socket.create_connection(("8.8.8.8", 53), timeout=2).close()
        return True
    except OSError:
        return False


def _safe_path(filename, folder):
    root = folder.resolve()
    path = (root / filename).resolve()
    if root not in path.parents:
        raise ValueError("Path is outside the allowed folder")
    return path


def create_file(filename, content):
    try:
        path = _safe_path(filename, WORKSPACE)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return f"File created: {path}"
    except Exception as e:
        return f"Error: {e}"


def open_app(name):
    key = name.lower().strip()
    if key not in ALLOWED_APPS:
        return f"Error: '{name}' is not allowed. Allowed: {', '.join(ALLOWED_APPS)}"
    try:
        subprocess.Popen(ALLOWED_APPS[key])
        return f"Opened {key}"
    except Exception as e:
        return f"Error: {e}"


def download_file(url, filename):
    if urlparse(url).scheme not in ("http", "https"):
        return "Error: only http/https links are allowed"
    if not is_online():
        return "Error: no internet connection, cannot download"
    try:
        path = _safe_path(filename, DOWNLOADS)
        limit = MAX_DOWNLOAD_MB * 1024 * 1024
        size = 0
        with requests.get(url, stream=True, timeout=15) as r:
            r.raise_for_status()
            with open(path, "wb") as f:
                for chunk in r.iter_content(8192):
                    size += len(chunk)
                    if size > limit:
                        f.close()
                        path.unlink(missing_ok=True)
                        return f"Error: file is larger than {MAX_DOWNLOAD_MB} MB"
                    f.write(chunk)
        return f"Downloaded to {path}"
    except Exception as e:
        return f"Error: {e}"


if __name__ == "__main__":
    print(create_file("test.txt", "Hello from my assistant"))
    print(open_app("notepad"))
    print(open_app("cmd"))
    print(download_file("https://www.python.org/static/img/python-logo.png", "logo.png"))
    print(create_file("..\\hack.txt", "should fail"))