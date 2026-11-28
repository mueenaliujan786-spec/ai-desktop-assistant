import os
import socket
import subprocess
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

import requests

BASE = Path(r"E:\ai-assistant")
WORKSPACE = BASE / "workspace"
DOWNLOADS = BASE / "downloads"
WORKSPACE.mkdir(exist_ok=True)
DOWNLOADS.mkdir(exist_ok=True)

MAX_DOWNLOAD_MB = 50
MAX_SEARCH_RESULTS = 20

ALLOWED_APPS = {
    "notepad": ["notepad.exe"],
    "calculator": ["calc.exe"],
    "paint": ["mspaint.exe"],
    "explorer": ["explorer.exe"],
    "chrome": ["cmd", "/c", "start", "", "chrome"],
}

BLOCKED_EXTENSIONS = {
    ".exe", ".bat", ".cmd", ".ps1", ".vbs", ".js",
    ".msi", ".scr", ".com", ".lnk", ".reg",
}
SKIP_DIRS = {"venv", "__pycache__", "node_modules", "appdata", ".git"}


def _build_search_roots():
    home = Path.home()
    bases = [home] + list(home.glob("OneDrive*"))
    roots = [WORKSPACE, DOWNLOADS]
    for base in bases:
        for name in ("Desktop", "Documents", "Downloads"):
            folder = base / name
            if folder.is_dir():
                roots.append(folder)
    unique = []
    for root in roots:
        root = root.resolve()
        if root not in unique:
            unique.append(root)
    return unique


SEARCH_ROOTS = _build_search_roots()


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


def _iter_matches(words):
    for root in SEARCH_ROOTS:
        for folder, dirs, files in os.walk(root):
            dirs[:] = [
                d for d in dirs
                if d.lower() not in SKIP_DIRS and not d.startswith(".")
            ]
            for name in files:
                low = name.lower()
                if all(w in low for w in words):
                    yield Path(folder) / name


def search_files(query):
    words = [w for w in query.lower().split() if w]
    if not words:
        return "Error: please give a file name or part of a name"
    found = []
    for path in _iter_matches(words):
        if path not in found:
            found.append(path)
        if len(found) >= MAX_SEARCH_RESULTS:
            break
    if not found:
        return f"No files found matching '{query}'"
    lines = []
    for p in found:
        try:
            info = p.stat()
            date = datetime.fromtimestamp(info.st_mtime)
            lines.append(f"{p} ({info.st_size // 1024} KB, {date:%Y-%m-%d})")
        except OSError:
            lines.append(str(p))
    return "Found:\n" + "\n".join(lines)


def _inside_search_roots(path):
    return any(root == path or root in path.parents for root in SEARCH_ROOTS)


def open_file(path):
    try:
        p = Path(path).resolve()
        if not _inside_search_roots(p):
            return "Error: this file is outside the allowed folders"
        if not p.is_file():
            return "Error: file not found"
        if p.suffix.lower() in BLOCKED_EXTENSIONS:
            return f"Error: files of type {p.suffix} cannot be opened"
        os.startfile(str(p))
        return f"Opened {p}"
    except Exception as e:
        return f"Error: {e}"


# ---------- NEW in Phase 4 ----------
TEXT_EXTENSIONS = {".txt", ".md", ".py", ".json", ".csv", ".log", ".ini", ".cfg"}
MAX_READ_BYTES = 200_000


def read_file(path):
    """Return the first ~200 KB of a text file inside a safe folder."""
    try:
        p = Path(path).resolve()
        if not _inside_search_roots(p):
            return "Error: this file is outside the allowed folders"
        if not p.is_file():
            return "Error: file not found"
        if p.suffix.lower() not in TEXT_EXTENSIONS:
            return f"Error: reading {p.suffix} files is not supported"
        data = p.read_bytes()[:MAX_READ_BYTES]
        text = data.decode("utf-8", errors="replace")
        return f"Contents of {p}:\n{text}"
    except Exception as e:
        return f"Error: {e}"


if __name__ == "__main__":
    print(create_file("test.txt", "Hello from my assistant"))
    print(open_app("notepad"))
    print(search_files("logo"))