from datetime import datetime

import tools

LOG_FILE = tools.BASE / "actions.log"

confirm_handler = None
ACTIONS = []

# NEW: the GUI reads this to draw clickable search results
LAST_SEARCH = []


def set_confirm_handler(fn):
    global confirm_handler
    confirm_handler = fn


def _log(text):
    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S}  {text}\n")


def _confirm(text):
    if confirm_handler is not None:
        allowed = bool(confirm_handler(text))
    else:
        answer = input(f"\n[ACTION] {text}\nAllow? (y/n): ").strip().lower()
        allowed = answer == "y"
    _log(f"{text} -> {'ALLOWED' if allowed else 'DENIED'}")
    return allowed


def _record(name, result):
    ACTIONS.append(f"{name} -> {result}")
    return result


def create_file(filename: str, content: str) -> str:
    """Create a text file inside the workspace folder."""
    if not _confirm(f"Create file '{filename}'"):
        return _record("create_file", "User denied this action")
    return _record("create_file", tools.create_file(filename, content))


def open_app(name: str) -> str:
    """Open an allowed desktop application."""
    if not _confirm(f"Open app '{name}'"):
        return _record("open_app", "User denied this action")
    return _record("open_app", tools.open_app(name))


def download_file(url: str, filename: str) -> str:
    """Download a file from the internet into the downloads folder."""
    if not _confirm(f"Download {url} as '{filename}'"):
        return _record("download_file", "User denied this action")
    return _record("download_file", tools.download_file(url, filename))


def search_files(query: str) -> str:
    """Search for files by name in the safe folders."""
    _log(f"Search files '{query}'")
    LAST_SEARCH.clear()
    result = tools.search_files(query)
    if result.startswith("Found:"):
        for line in result.split("\n")[1:]:
            line = line.strip()
            if line:
                path = line.split(" (")[0]
                LAST_SEARCH.append(path)
    return _record("search_files", result)


def open_file(path: str) -> str:
    """Open a file with its normal program."""
    if not _confirm(f"Open file '{path}'"):
        return _record("open_file", "User denied this action")
    return _record("open_file", tools.open_file(path))


def read_file(path: str) -> str:
    """Read the text contents of a file."""
    if not _confirm(f"Read file '{path}'"):
        return _record("read_file", "User denied this action")
    return _record("read_file", tools.read_file(path))


TOOLS = [create_file, open_app, download_file, search_files, open_file, read_file]
TOOL_MAP = {fn.__name__: fn for fn in TOOLS}