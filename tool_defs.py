import threading
from datetime import datetime

import tools
from tools import BASE

LOG_FILE = BASE / "actions.log"

ACTIONS = []                 # short results shown under each reply
LAST_SEARCH = []             # file paths shown as clickable buttons
STOP_EVENT = threading.Event()

_confirm_handler = None


def set_confirm_handler(fn):
    """fn(text: str) -> bool. The GUI shows the permission popup."""
    global _confirm_handler
    _confirm_handler = fn


def _ask_permission(text):
    if _confirm_handler is None:
        return False
    try:
        return bool(_confirm_handler(text))
    except Exception:
        return False


def _short(text, n=140):
    first = str(text).strip().splitlines()[0] if str(text).strip() else ""
    return first if len(first) <= n else first[: n - 3] + "..."


def _log(tool, status, detail):
    try:
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} | {tool} | {status} | "
                    f"{_short(detail, 300)}\n")
    except OSError:
        pass


def _collect_paths(result):
    if not str(result).startswith("Found:"):
        return
    for line in str(result).splitlines()[1:]:
        if line.startswith("Note:"):
            break
        path = line.rsplit(" (", 1)[0].strip()
        if path and path not in LAST_SEARCH:
            LAST_SEARCH.append(path)


def _run(tool, permission_text, fn, *args, **kwargs):
    """Ask permission (if needed), run the tool, log it, record it."""
    if permission_text is not None and not _ask_permission(permission_text):
        _log(tool, "DENIED", permission_text)
        ACTIONS.append(f"{tool}: denied by user")
        return "Cancelled: user denied permission."
    result = str(fn(*args, **kwargs))
    _log(tool, "OK" if not result.startswith("Error") else "ERROR", result)
    ACTIONS.append(f"{tool}: {_short(result)}")
    _collect_paths(result)
    return result


# ----------------------------------------------------------------------
# Tools (type hints + docstrings are sent to the AI)
# ----------------------------------------------------------------------
def search_files(query: str) -> str:
    """Search the whole PC for files whose name contains the given words. Use this whenever the user gives a file name or part of a name."""
    return _run("search_files", None, tools.search_files, query, STOP_EVENT.is_set)


def search_by_type(file_type: str, days: int = 0, name: str = "") -> str:
    """Find files by type: pdf, image, video, audio, word, excel, powerpoint, text, archive, code. Set days to only get files changed in the last N days (last week = 7, last month = 30). Optional name filters by part of the file name."""
    return _run("search_by_type", None, tools.search_by_type,
                file_type, days, name, STOP_EVENT.is_set)


def open_file(path: str) -> str:
    """Open a file with its default program. The path must come from an earlier search result."""
    return _run("open_file", f"Open file:\n{path}", tools.open_file, path)


def read_file(path: str) -> str:
    """Read the text of a text file (txt, md, py, json, csv, log). Use to summarize or answer questions about a file."""
    return _run("read_file",
                f"Read this file and send its text to the AI:\n{path}",
                tools.read_file, path)


def list_folder(path: str = "") -> str:
    """List the files and folders inside a folder. Empty path means the workspace folder."""
    return _run("list_folder", None, tools.list_folder, path)


def create_file(filename: str, content: str) -> str:
    """Create a new text file in the workspace folder with the given content."""
    preview = content if len(content) <= 200 else content[:200] + "..."
    return _run("create_file",
                f"Create file: {filename}\nFolder: {tools.WORKSPACE}\n\nContent:\n{preview}",
                tools.create_file, filename, content)


def download_file(url: str, filename: str = "") -> str:
    """Download a file from an http/https link into the downloads folder."""
    return _run("download_file",
                f"Download:\n{url}\n\nSave as: {filename or '(automatic name)'}\n"
                f"Folder: {tools.DOWNLOADS}",
                tools.download_file, url, filename)


def open_app(name: str) -> str:
    """Open an app: notepad, calculator, paint, explorer, task manager, chrome, edge, snipping tool, settings."""
    return _run("open_app", f"Open app: {name}", tools.open_app, name)


def open_url(url: str) -> str:
    """Open a web page in the default browser."""
    return _run("open_url", f"Open in browser:\n{url}", tools.open_url, url)


def delete_file(path: str) -> str:
    """Move a file from the workspace or downloads folder to the Recycle Bin."""
    return _run("delete_file", f"Move to Recycle Bin:\n{path}", tools.delete_file, path)


def get_system_info() -> str:
    """Get the current date and time, RAM, and free disk space."""
    return _run("get_system_info", None, tools.get_system_info)


TOOLS = [
    search_files, search_by_type, open_file, read_file, list_folder,
    create_file, download_file, open_app, open_url, delete_file, get_system_info,
]