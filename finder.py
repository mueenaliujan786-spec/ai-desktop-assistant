import os
import re
import string
import threading
import time
from datetime import datetime

SEARCH_TIMEOUT = 300     # seconds, for the Search page
MAX_HITS = 1500
AI_TIMEOUT = 120         # seconds, when the AI searches
AI_MAX_HITS = 200
AI_RESULTS = 30

NO_SEP = str.maketrans("", "", " _-.")      # "FB_IMG-12.jpg" matches "fb img"
REPARSE_POINT = 0x400                        # Windows junctions / links

SKIP_DIRS = {
    "windows", "program files", "program files (x86)", "programdata",
    "$recycle.bin", "system volume information", "$winreagent", "recovery",
    "appdata", "node_modules", ".git", ".svn", "__pycache__", "site-packages",
    "venv", ".venv", "windows.old", "perflogs", "msocache",
    "$windows.~bt", "$windows.~ws", "config.msi", "documents and settings",
}

STOPWORDS = {
    "find", "search", "for", "the", "a", "an", "file", "files", "named",
    "called", "my", "please", "me", "show", "locate", "look", "up", "open", "and",
}

FILE_TYPES = {
    "pdf": {".pdf"},
    "image": {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".heic", ".tiff", ".svg"},
    "video": {".mp4", ".mkv", ".avi", ".mov", ".wmv", ".flv", ".webm"},
    "audio": {".mp3", ".wav", ".m4a", ".flac", ".aac", ".ogg", ".wma"},
    "word": {".doc", ".docx"},
    "excel": {".xls", ".xlsx", ".csv"},
    "powerpoint": {".ppt", ".pptx"},
    "text": {".txt", ".md", ".log"},
    "archive": {".zip", ".rar", ".7z", ".tar", ".gz"},
    "code": {".py", ".js", ".ts", ".html", ".css", ".java", ".c", ".cpp", ".cs", ".json", ".sql"},
    "document": {".pdf", ".doc", ".docx", ".txt", ".ppt", ".pptx", ".xls", ".xlsx"},
}
TYPE_ALIASES = {
    "picture": "image", "pictures": "image", "photo": "image", "photos": "image",
    "pic": "image", "pics": "image", "images": "image", "jpg": "image", "png": "image",
    "movie": "video", "movies": "video", "videos": "video",
    "music": "audio", "song": "audio", "songs": "audio", "sound": "audio",
    "doc": "word", "docx": "word", "docs": "document", "documents": "document",
    "spreadsheet": "excel", "spreadsheets": "excel", "xlsx": "excel", "xls": "excel",
    "csv": "excel", "presentation": "powerpoint", "presentations": "powerpoint",
    "ppt": "powerpoint", "pptx": "powerpoint", "slides": "powerpoint",
    "zip": "archive", "zips": "archive", "rar": "archive",
    "txt": "text", "script": "code", "scripts": "code", "python": "code",
}


def _norm(text):
    return text.lower().translate(NO_SEP)


# ------------------------------------------------------------------
# Where to look
# ------------------------------------------------------------------
def _fixed_drives():
    drives = []
    try:
        import ctypes
        mask = ctypes.windll.kernel32.GetLogicalDrives()
        for i, letter in enumerate(string.ascii_uppercase):
            if mask & (1 << i):
                root = f"{letter}:\\"
                # 2 = USB/removable, 3 = hard disk (network drives are skipped: they can hang)
                if ctypes.windll.kernel32.GetDriveTypeW(root) in (2, 3):
                    drives.append(root)
    except Exception:
        for letter in "CDEFGH":
            if os.path.isdir(f"{letter}:\\"):
                drives.append(f"{letter}:\\")
    return drives


def _priority_folders():
    """Searched first, so the most likely results appear within seconds."""
    out = []
    home = os.path.expanduser("~")
    bases = [home]
    try:
        bases += [os.path.join(home, d) for d in os.listdir(home) if d.lower().startswith("onedrive")]
    except OSError:
        pass
    for base in bases:
        for name in ("Desktop", "Documents", "Downloads", "Pictures", "Videos", "Music"):
            p = os.path.join(base, name)
            if os.path.isdir(p):
                out.append(p)
    try:
        import tools
        out += [str(tools.WORKSPACE), str(tools.DOWNLOADS)]
    except Exception:
        pass
    unique, seen = [], set()
    for p in out:
        k = os.path.normcase(os.path.normpath(p))
        if k not in seen and os.path.isdir(p):
            seen.add(k)
            unique.append(os.path.normpath(p))
    return unique


def _refresh_tools_roots():
    """So open_file accepts files on a USB drive plugged in after the app started."""
    try:
        import tools
        tools.SEARCH_ROOTS[:] = tools._build_search_roots()
    except Exception:
        pass


# ------------------------------------------------------------------
# Engine
# ------------------------------------------------------------------
class _Search:
    def __init__(self, needles, exts, cutoff, stop_flag, progress, live, timeout, max_hits):
        self.needles = needles
        self.exts = exts
        self.cutoff = cutoff
        self.stop_flag = stop_flag
        self.progress = progress
        self.hits = live if live is not None else []
        self.deadline = time.time() + timeout
        self.max_hits = max_hits
        self.seen = set()
        self.lock = threading.Lock()
        self.scanned = 0
        self.reason = ""

    def should_stop(self):
        if self.reason:
            return True
        if len(self.hits) >= self.max_hits:
            self.reason = "limit"
        elif self.stop_flag is not None and self.stop_flag():
            self.reason = "stopped"
        elif time.time() > self.deadline:
            self.reason = "timeout"
        return bool(self.reason)

    def scan(self, start, skip):
        stack = [start]
        while stack:
            if self.should_stop():
                return
            folder = stack.pop()
            self.progress["where"] = folder
            count = 0
            try:
                with os.scandir(folder) as it:
                    for entry in it:
                        count += 1
                        try:
                            is_dir = entry.is_dir(follow_symlinks=False)
                        except OSError:
                            continue
                        if is_dir:
                            low = entry.name.lower()
                            if low in SKIP_DIRS or low.startswith("."):
                                continue
                            if skip and os.path.normcase(entry.path) in skip:
                                continue
                            try:
                                if entry.stat(follow_symlinks=False).st_file_attributes & REPARSE_POINT:
                                    continue
                            except (OSError, AttributeError):
                                pass
                            stack.append(entry.path)
                        else:
                            self.check(entry)
            except OSError:
                pass                      # no permission: skip this folder
            with self.lock:
                self.scanned += count
            self.progress["scanned"] = self.scanned

    def check(self, entry):
        name = entry.name
        if self.exts is not None and os.path.splitext(name)[1].lower() not in self.exts:
            return
        if self.needles:
            norm = name.lower().translate(NO_SEP)
            for n in self.needles:
                if n not in norm:
                    return
        try:
            st = entry.stat()
        except OSError:
            return
        if self.cutoff and st.st_mtime < self.cutoff:
            return
        key = os.path.normcase(entry.path)
        with self.lock:
            if key in self.seen:
                return
            self.seen.add(key)
            self.hits.append((entry.path, st.st_size, st.st_mtime))
            n = len(self.hits)
        self.progress["found"] = n


def _rank(hits, needles):
    q = "".join(needles)

    def key(h):
        name = os.path.basename(h[0])
        nn = name.lower().translate(NO_SEP)
        stem = os.path.splitext(name)[0].lower().translate(NO_SEP)
        if not q or nn == q or stem == q:
            tier = 0
        elif nn.startswith(q):
            tier = 1
        elif q in nn:
            tier = 2
        else:
            tier = 3
        return (tier, -h[2])

    return sorted(hits, key=key)


def search(query, stop_flag=None, progress=None, exts=None, days=0, live=None,
           timeout=SEARCH_TIMEOUT, max_hits=MAX_HITS):
    """Returns (ranked_hits, reason, scanned).
    hits are (path, size_bytes, mtime). reason: done / stopped / timeout / limit / empty."""
    words = [w for w in re.split(r"\s+", (query or "").strip().strip("\"'")) if w]
    needles = [n for n in (_norm(w) for w in words) if n]
    if not needles and not exts:
        return [], "empty", 0
    try:
        days = int(days)
    except (TypeError, ValueError):
        days = 0
    cutoff = time.time() - days * 86400 if days > 0 else 0
    progress = progress if progress is not None else {}
    progress.update(scanned=0, found=0, where="")

    s = _Search(needles, exts, cutoff, stop_flag, progress, live, timeout, max_hits)
    _refresh_tools_roots()
    priority = _priority_folders()
    skip = {os.path.normcase(p) for p in priority}

    def prio_job():
        for p in priority:
            if s.should_stop():
                return
            s.scan(p, set())

    threads = [threading.Thread(target=prio_job, daemon=True)]
    for drive in _fixed_drives():
        threads.append(threading.Thread(target=s.scan, args=(drive, skip), daemon=True))
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    return _rank(list(s.hits), needles), (s.reason or "done"), s.scanned


# ------------------------------------------------------------------
# Text results for the AI tools
# ------------------------------------------------------------------
def _date(mtime):
    try:
        return f"{datetime.fromtimestamp(mtime):%Y-%m-%d}"
    except (OSError, ValueError, OverflowError):
        return "unknown"


def _format(hits, reason, label):
    if not hits:
        if reason == "stopped":
            return "Search was stopped. No files found yet."
        if reason == "timeout":
            return f"No files found {label} before the time limit."
        return f"No files found {label}."
    lines = [f"{p} ({max(1, size // 1024)} KB, {_date(m)})"
             for p, size, m in hits[:AI_RESULTS]]
    out = "Found:\n" + "\n".join(lines)
    if reason == "stopped":
        out += "\nNote: search was stopped early, so more files may exist."
    elif reason == "timeout":
        out += "\nNote: search hit the time limit, so more files may exist."
    elif len(hits) > AI_RESULTS:
        out += f"\nNote: showing the best {AI_RESULTS} of {len(hits)} matches."
    return out


def search_files(query, stop_flag=None):
    words = [w.strip(".,;:!?\"'()[]") for w in (query or "").lower().split()]
    words = [w for w in words if w]
    kept = [w for w in words if w not in STOPWORDS] or words
    if not kept:
        return "Error: please give a file name or part of a name"
    hits, reason, _ = search(" ".join(kept), stop_flag, timeout=AI_TIMEOUT, max_hits=AI_MAX_HITS)
    return _format(hits, reason, f"matching '{query}'")


def _extensions_for(file_type):
    key = (file_type or "").lower().strip().lstrip(".")
    for cand in (key, key[:-1] if key.endswith("s") else key):
        cand = TYPE_ALIASES.get(cand, cand)
        if cand in FILE_TYPES:
            return FILE_TYPES[cand]
    return {"." + key} if key.isalnum() else set()


def search_by_type(file_type, days=0, name="", stop_flag=None):
    exts = _extensions_for(file_type)
    if not exts:
        return "Error: unknown file type"
    hits, reason, _ = search(name or "", stop_flag, exts=exts, days=days,
                             timeout=AI_TIMEOUT, max_hits=AI_MAX_HITS)
    label = f"for {file_type} files" + (f" from the last {days} days" if days else "")
    return _format(hits, reason, label)


def install():
    """Replace the old search functions in tools.py (they only accept 1 argument)."""
    try:
        import tools
        tools.search_files = search_files
        tools.search_by_type = search_by_type
    except Exception:
        pass