import ipaddress
import os
import re
import socket
import subprocess
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urljoin, urlparse

import requests

try:
    import psutil
except ImportError:          # drive list falls back to letters
    psutil = None


# ====================== folders ======================
def _make_dirs():
    candidates = [Path(os.environ.get("NEXUS_BASE", r"E:\ai-assistant")),
                  Path.home() / "ai-assistant"]
    for base in candidates:
        try:
            (base / "workspace").mkdir(parents=True, exist_ok=True)
            (base / "downloads").mkdir(parents=True, exist_ok=True)
            return base
        except OSError:
            continue
    raise RuntimeError("Could not create the workspace/downloads folders")

BASE = _make_dirs()
WORKSPACE = BASE / "workspace"
DOWNLOADS = BASE / "downloads"

MAX_DOWNLOAD_MB = 50
MAX_SEARCH_RESULTS = 30
SEARCH_TIMEOUT_SEC = 25
DOWNLOAD_TIMEOUT_SEC = 120
MAX_CREATE_CHARS = 1_000_000

ALLOWED_APPS = {
    "notepad": ["notepad.exe"],
    "calculator": ["calc.exe"],
    "paint": ["mspaint.exe"],
    "explorer": ["explorer.exe"],
    "chrome": ["cmd", "/c", "start", "", "chrome"],
}
APP_ALIASES = {
    "calc": "calculator", "calculater": "calculator",
    "note pad": "notepad", "ms paint": "paint", "mspaint": "paint",
    "file explorer": "explorer", "files": "explorer",
    "google chrome": "chrome", "browser": "chrome",
}

# never opened (opening some of these RUNS them, e.g. .py, .jar, .hta)
BLOCKED_EXTENSIONS = {
    ".exe", ".bat", ".cmd", ".ps1", ".vbs", ".js", ".msi", ".scr", ".com",
    ".lnk", ".reg", ".dll", ".sys", ".py", ".pyw", ".pyc", ".jar", ".hta",
    ".wsf", ".wsh", ".vbe", ".jse", ".pif", ".cpl", ".msc", ".url", ".inf",
    ".scf", ".application", ".gadget", ".msp",
}
# not created/downloaded (code files like .py/.js are fine to create as text)
CREATE_BLOCKED = BLOCKED_EXTENSIONS - {".js", ".py", ".pyw", ".pyc", ".jar"}

SKIP_DIRS = {
    "venv", "__pycache__", "node_modules", ".git", ".svn",
    "windows", "program files", "program files (x86)",
    "programdata", "$recycle.bin", "system volume information",
    "appdata", "recovery", "perflogs", "msocache",
    "windows.old", "intel", "amd", "nvidia", "drivers",
    # old Windows junction names (cause loops / access denied)
    "application data", "local settings", "documents and settings",
    "my documents", "cookies", "nethood", "printhood", "recent",
    "sendto", "start menu", "templates",
}

# folders / name hints that read_file and open_file refuse
PROTECTED_PARTS = {
    "windows", "program files", "program files (x86)", "programdata",
    "appdata", "$recycle.bin", "system volume information",
    ".ssh", ".aws", ".gnupg",
}
SENSITIVE_NAME_HINTS = ("password", "passwd", "secret", "token",
                        "credential", "id_rsa", ".env")

STOPWORDS = {
    "find", "search", "for", "the", "a", "an", "file", "files",
    "named", "called", "my", "please", "me", "show", "locate",
    "look", "up", "open", "and",
}

TEXT_EXTENSIONS = {".txt", ".md", ".py", ".json", ".csv", ".log", ".ini", ".cfg"}
MAX_READ_BYTES = 200_000

_RESERVED = {"con", "prn", "aux", "nul",
             *(f"com{i}" for i in range(1, 10)),
             *(f"lpt{i}" for i in range(1, 10))}
_STRIP = str.maketrans("", "", " _-.")
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
_DETACHED = (getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
             | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200))
_isjunction = getattr(os.path, "isjunction", None)   # Python 3.12+


# ====================== search roots (lazy, cached) ======================
_roots_cache = {"data": [], "time": 0.0}

def _list_drives():
    drives = []
    if psutil:
        try:
            for p in psutil.disk_partitions(all=False):
                opts = p.opts.lower()
                if "cdrom" in opts or "remote" in opts or not p.fstype:
                    continue
                drives.append(Path(p.mountpoint))
        except Exception:
            pass
    if not drives:
        drives = [Path(f"{l}:\\") for l in "CDEFGH" if os.path.exists(f"{l}:\\")]
    return drives

def _build_search_roots():
    roots = [WORKSPACE, DOWNLOADS]
    home = Path.home()
    try:
        bases = [home] + list(home.glob("OneDrive*"))
    except OSError:
        bases = [home]
    for base in bases:
        for name in ("Desktop", "Documents", "Downloads", "Pictures", "Videos", "Music"):
            folder = base / name
            if folder.is_dir():
                roots.append(folder)
    roots += _list_drives()

    unique = []
    for root in roots:
        try:
            root = root.resolve()
        except OSError:
            continue
        if root not in unique and root.is_dir():
            unique.append(root)
    return unique

def _get_roots():
    now = time.time()
    if now - _roots_cache["time"] > 120 or not _roots_cache["data"]:
        _roots_cache["data"] = _build_search_roots()
        _roots_cache["time"] = now
    return _roots_cache["data"]

def __getattr__(name):                      # keeps `from tools import SEARCH_ROOTS` working
    if name == "SEARCH_ROOTS":
        return _get_roots()
    raise AttributeError(name)


# ====================== helpers ======================
_online_cache = {"value": False, "time": 0.0}

def is_online():
    now = time.time()
    if now - _online_cache["time"] < 10:
        return _online_cache["value"]
    result = False
    for host, port in (("1.1.1.1", 443), ("8.8.8.8", 53)):
        try:
            socket.create_connection((host, port), timeout=1.5).close()
            result = True
            break
        except OSError:
            continue
    _online_cache.update(value=result, time=now)
    return result

def _safe_path(filename, folder):
    filename = str(filename).strip()
    if not filename or ":" in filename or "\0" in filename:
        raise ValueError("Invalid file name")
    root = folder.resolve()
    path = (root / filename).resolve()
    if root not in path.parents:
        raise ValueError("Path is outside the allowed folder")
    for part in path.relative_to(root).parts:
        if part.split(".")[0].lower() in _RESERVED:
            raise ValueError("Reserved Windows file name")
    return path

def _norm(text):
    return str(text).lower().translate(_STRIP)

def _clean_words(query):
    words = []
    for w in str(query).lower().split():
        w = w.strip(".,;:!?\"'()[]")
        if w and w not in STOPWORDS:
            words.append(w)
    if not words:                            # query was only filler words
        words = [w.strip(".,;:!?\"'()[]") for w in str(query).lower().split()]
        words = [w for w in words if w]
    return words

def _skip_folder(name):
    low = name.lower()
    return low.startswith((".", "$")) or low in SKIP_DIRS

def _is_sensitive(p):
    if {part.lower() for part in p.parts} & PROTECTED_PARTS:
        return True
    name = p.name.lower()
    return any(h in name for h in SENSITIVE_NAME_HINTS)


# ====================== file / app actions ======================
def create_file(filename, content):
    try:
        path = _safe_path(filename, WORKSPACE)
        if path.suffix.lower() in CREATE_BLOCKED:
            return f"Error: files of type {path.suffix} cannot be created"
        content = "" if content is None else str(content)
        if len(content) > MAX_CREATE_CHARS:
            return "Error: content is too large"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return f"File created: {path}"
    except Exception as e:
        return f"Error: {e}"

def open_app(name):
    key = re.sub(r"[^a-z0-9 ]", "", str(name).lower()).strip()
    key = re.sub(r"^(open|launch|start|run)\s+", "", key)
    key = re.sub(r"\s+(app|application)$", "", key)
    key = APP_ALIASES.get(key, key)
    if key not in ALLOWED_APPS:
        return f"Error: '{name}' is not allowed. Allowed: {', '.join(ALLOWED_APPS)}"
    try:
        subprocess.Popen(
            ALLOWED_APPS[key],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, close_fds=True,
            creationflags=_NO_WINDOW if key == "chrome" else _DETACHED,
        )
        return f"Opened {key}"
    except Exception as e:
        return f"Error: {e}"


# ====================== download ======================
def _is_public_host(host):
    try:
        infos = socket.getaddrinfo(host, None)
    except OSError:
        return False
    for info in infos:
        ip = ipaddress.ip_address(info[4][0].split("%")[0])
        if (ip.is_private or ip.is_loopback or ip.is_link_local or
                ip.is_reserved or ip.is_multicast or ip.is_unspecified):
            return False
    return True

def download_file(url, filename=""):
    url = str(url).strip()
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return "Error: only http/https links are allowed"

    name = (Path(str(filename or "").replace("\\", "/")).name
            or Path(parsed.path).name or "download.bin")
    if Path(name).suffix.lower() in CREATE_BLOCKED:
        return f"Error: files of type {Path(name).suffix} cannot be downloaded"
    try:
        path = _safe_path(name, DOWNLOADS)
    except ValueError as e:
        return f"Error: {e}"

    part = path.with_name(path.name + ".part")
    limit = MAX_DOWNLOAD_MB * 1024 * 1024
    try:
        with requests.Session() as session:
            current = url
            for _ in range(6):                       # follow redirects safely
                host = urlparse(current).hostname
                if not host or not _is_public_host(host):
                    return "Error: this address is not allowed"
                r = session.get(current, stream=True, timeout=(5, 15),
                                allow_redirects=False)
                if r.is_redirect:
                    current = urljoin(current, r.headers.get("Location", ""))
                    r.close()
                    if urlparse(current).scheme not in ("http", "https"):
                        return "Error: redirect to an unsupported address"
                    continue
                break
            else:
                return "Error: too many redirects"

            with r:
                r.raise_for_status()
                length = r.headers.get("Content-Length", "")
                if length.isdigit() and int(length) > limit:
                    return f"Error: file is larger than {MAX_DOWNLOAD_MB} MB"
                size, start = 0, time.monotonic()
                with open(part, "wb") as f:
                    for chunk in r.iter_content(65536):
                        size += len(chunk)
                        if size > limit:
                            raise ValueError(f"file is larger than {MAX_DOWNLOAD_MB} MB")
                        if time.monotonic() - start > DOWNLOAD_TIMEOUT_SEC:
                            raise TimeoutError("download took too long")
                        f.write(chunk)
        part.replace(path)
        return f"Downloaded to {path}"
    except Exception as e:
        return f"Error: {e}"
    finally:
        try:
            part.unlink(missing_ok=True)             # no half-finished files left
        except OSError:
            pass


# ====================== search ======================
def _iter_matches(needles, stop_flag, deadline):
    seen = set()
    for root in _get_roots():
        stack = [str(root)]
        while stack:
            if (stop_flag and stop_flag()) or time.time() > deadline:
                return
            folder = stack.pop()
            key = os.path.normcase(folder)
            if key in seen:
                continue
            seen.add(key)
            try:
                with os.scandir(folder) as it:
                    entries = list(it)
            except OSError:
                continue
            subdirs = []
            for e in entries:
                try:
                    if e.is_dir(follow_symlinks=False):
                        if e.is_symlink() or _skip_folder(e.name):
                            continue
                        if _isjunction and _isjunction(e.path):
                            continue
                        subdirs.append(e.path)
                    else:
                        norm = e.name.lower().translate(_STRIP)
                        if all(n in norm for n in needles):
                            yield Path(e.path)
                except OSError:
                    continue
            stack.extend(reversed(subdirs))

def search_files(query, stop_flag=None):
    words = _clean_words(query)
    needles = [n for n in (_norm(w) for w in words) if n]
    if not needles:
        return "Error: please give a file name or part of a name"

    deadline = time.time() + SEARCH_TIMEOUT_SEC
    found, seen_paths = [], set()
    for path in _iter_matches(needles, stop_flag, deadline):
        k = os.path.normcase(str(path))
        if k in seen_paths:
            continue
        seen_paths.add(k)
        found.append(path)
        if len(found) >= MAX_SEARCH_RESULTS:
            break

    stopped_early = time.time() > deadline or bool(stop_flag and stop_flag())
    note = ""
    if stopped_early and len(found) < MAX_SEARCH_RESULTS:
        note = "\n(Search stopped early, results may be incomplete.)"
    elif len(found) >= MAX_SEARCH_RESULTS:
        note = f"\n(Showing the first {MAX_SEARCH_RESULTS} matches.)"

    if not found:
        return f"No files found matching '{query}'." + note

    lines = []
    for p in found:
        try:
            info = p.stat()
            date = datetime.fromtimestamp(info.st_mtime)
            lines.append(f"{p} ({info.st_size // 1024} KB, {date:%Y-%m-%d})")
        except OSError:
            lines.append(str(p))
    return "Found:\n" + "\n".join(lines) + note


# ====================== open / read ======================
def _inside_search_roots(path):
    return any(root == path or root in path.parents for root in _get_roots())

def _check_allowed(path):
    p = Path(str(path).strip().strip('"')).resolve()
    if not _inside_search_roots(p) or _is_sensitive(p):
        return None, "Error: this file is outside the allowed folders"
    if not p.is_file():
        return None, "Error: file not found"
    return p, None

def open_file(path):
    try:
        p, err = _check_allowed(path)
        if err:
            return err
        if p.suffix.lower() in BLOCKED_EXTENSIONS:
            return f"Error: files of type {p.suffix} cannot be opened"
        os.startfile(str(p))
        return f"Opened {p}"
    except Exception as e:
        return f"Error: {e}"

def read_file(path):
    try:
        p, err = _check_allowed(path)
        if err:
            return err
        if p.suffix.lower() not in TEXT_EXTENSIONS:
            return f"Error: reading {p.suffix} files is not supported"
        with open(p, "rb") as f:
            data = f.read(MAX_READ_BYTES + 1)         # never loads the whole file
        truncated = len(data) > MAX_READ_BYTES
        data = data[:MAX_READ_BYTES]
        if data.startswith((b"\xff\xfe", b"\xfe\xff")):
            text = data.decode("utf-16", errors="replace")
        else:
            text = data.decode("utf-8-sig", errors="replace")
        tail = "\n...[file cut: too long]" if truncated else ""
        return f"Contents of {p}:\n{text}{tail}"
    except Exception as e:
        return f"Error: {e}"