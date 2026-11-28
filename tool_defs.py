from datetime import datetime

import tools

LOG_FILE = tools.BASE / "actions.log"

# The window sets this so permission questions appear as a popup.
# If it is None, the terminal question (y/n) is used instead.
confirm_handler = None

# Real results of the tools that ran during the current request
ACTIONS = []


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
    """Create a text file inside the workspace folder.

    Args:
        filename: Name of the file, for example notes.txt
        content: The text to write inside the file
    """
    if not _confirm(f"Create file '{filename}'"):
        return _record("create_file", "User denied this action")
    return _record("create_file", tools.create_file(filename, content))


def open_app(name: str) -> str:
    """Open an allowed desktop application.
    Only call this when the user asked for exactly one of the allowed apps.
    If the user asks for any other app, do not call this tool.

    Args:
        name: One of notepad, calculator, paint, explorer, chrome
    """
    if not _confirm(f"Open app '{name}'"):
        return _record("open_app", "User denied this action")
    return _record("open_app", tools.open_app(name))


def download_file(url: str, filename: str) -> str:
    """Download a file from the internet into the downloads folder.

    Args:
        url: The full http or https link of the file
        filename: The name to save the file as, for example logo.png
    """
    if not _confirm(f"Download {url} as '{filename}'"):
        return _record("download_file", "User denied this action")
    return _record("download_file", tools.download_file(url, filename))


def search_files(query: str) -> str:
    """Search for files by name in the safe folders (workspace, downloads,
    Desktop, Documents). Use this when the user wants to find a file.

    Args:
        query: Part of the file name, for example report or logo png
    """
    _log(f"Search files '{query}'")
    return _record("search_files", tools.search_files(query))


def open_file(path: str) -> str:
    """Open a file with its normal program. Use the full path returned by
    search_files. Program files such as .exe or .bat cannot be opened.

    Args:
        path: The full path of the file
    """
    if not _confirm(f"Open file '{path}'"):
        return _record("open_file", "User denied this action")
    return _record("open_file", tools.open_file(path))


TOOLS = [create_file, open_app, download_file, search_files, open_file]
TOOL_MAP = {fn.__name__: fn for fn in TOOLS}