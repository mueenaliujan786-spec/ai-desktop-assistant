import datetime
import os
import re
import socket
import subprocess
import urllib.parse
import webbrowser

try:
    import weather                # weather questions live in weather.py
except Exception:
    weather = None

_NO_WINDOW = 0x08000000

# spoken name -> program (fixed list, nothing from your sentence is ever run)
APPS = {
    "calculator": "calc.exe", "calc": "calc.exe",
    "notepad": "notepad.exe",
    "paint": "mspaint.exe",
    "explorer": "explorer.exe", "file explorer": "explorer.exe",
    "task manager": "taskmgr.exe",
    "command prompt": "cmd.exe", "cmd": "cmd.exe",
    "powershell": "powershell.exe",
    "settings": "ms-settings:",
    "control panel": "control.exe",
    "word": "winword", "ms word": "winword", "microsoft word": "winword",
    "excel": "excel", "ms excel": "excel", "microsoft excel": "excel",
    "powerpoint": "powerpnt", "ms powerpoint": "powerpnt",
    "vs code": "code", "vscode": "code", "visual studio code": "code",
    "camera": "microsoft.windows.camera:",
    "snipping tool": "snippingtool.exe",
    "wordpad": "write.exe",
    "clock": "ms-clock:",
    "store": "ms-windows-store:",
}

FOLDERS = {
    "downloads": "shell:Downloads", "download folder": "shell:Downloads",
    "documents": "shell:Personal", "desktop": "shell:Desktop",
    "pictures": "shell:My Pictures", "videos": "shell:My Video",
    "music": "shell:My Music",
}

SITES = {
    "youtube": "https://www.youtube.com",
    "google": "https://www.google.com",
    "gmail": "https://mail.google.com",
    "google drive": "https://drive.google.com", "drive": "https://drive.google.com",
    "google maps": "https://maps.google.com", "maps": "https://maps.google.com",
    "google translate": "https://translate.google.com",
    "github": "https://github.com",
    "chatgpt": "https://chatgpt.com",
    "gemini": "https://gemini.google.com",
    "facebook": "https://www.facebook.com",
    "instagram": "https://www.instagram.com",
    "twitter": "https://x.com",
    "linkedin": "https://www.linkedin.com",
    "whatsapp": "https://web.whatsapp.com", "whatsapp web": "https://web.whatsapp.com",
    "amazon": "https://www.amazon.com",
    "daraz": "https://www.daraz.pk",
    "fiverr": "https://www.fiverr.com",
    "upwork": "https://www.upwork.com",
    "netflix": "https://www.netflix.com",
    "wikipedia": "https://www.wikipedia.org",
    "reddit": "https://www.reddit.com",
    "stackoverflow": "https://stackoverflow.com", "stack overflow": "https://stackoverflow.com",
    "outlook": "https://outlook.live.com",
    "canva": "https://www.canva.com",
    "spotify": "https://open.spotify.com",
}

SEARCH_URLS = {
    "youtube": "https://www.youtube.com/results?search_query=",
    "google": "https://www.google.com/search?q=",
}

TLDS = ("com", "org", "net", "edu", "gov", "pk", "io", "co", "in", "uk", "us", "ai",
        "app", "dev", "info", "biz", "tv", "me", "ly", "xyz", "online", "store", "site",
        "tech", "shop", "blog", "news", "live", "cloud", "ca", "au", "de", "fr", "ae", "sa")
DOMAIN_RE = re.compile(r"^[a-z0-9-]+(?:\.[a-z0-9-]+)*\.(?:" + "|".join(TLDS) + r")(?:/\S*)?$")


# ---------------------------------------------------------------- launching
def _launch(target):
    try:
        os.startfile(target)
        return True
    except OSError:
        try:
            subprocess.Popen(["cmd", "/c", "start", "", target], creationflags=_NO_WINDOW)
            return True
        except Exception:
            return False


def _chrome_path():
    for base in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)"),
                 os.environ.get("LOCALAPPDATA")):
        if base:
            path = os.path.join(base, "Google", "Chrome", "Application", "chrome.exe")
            if os.path.isfile(path):
                return path
    return None


def _open_chrome():
    chrome = _chrome_path()
    if chrome:
        try:
            subprocess.Popen([chrome])
            return True
        except OSError:
            pass
    return _launch("chrome")


def _open_url(url):
    """Opens the page in its own new window (the small voice window closes by itself)."""
    chrome = _chrome_path()
    if chrome:
        try:
            subprocess.Popen([chrome, "--new-window", url])
            return
        except OSError:
            pass
    webbrowser.open(url)


def _search(site, query):
    query = query.strip()
    _open_url(SEARCH_URLS[site] + urllib.parse.quote_plus(query))
    return f"Searching {site.capitalize() if site == 'google' else 'YouTube'} for: {query}"


# ---------------------------------------------------------------- websites
def _guess_host(name):
    for tld in ("com", "pk", "org", "net"):
        host = f"{name}.{tld}"
        try:
            socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP)
            return host
        except OSError:
            continue
    return None


def _site_url(target, explicit):
    """Returns (url, label, kind). kind is 'site', 'search' or None."""
    t = target.strip().lower().rstrip(".,!?")
    t = re.sub(r"\s*\bdot\b\s*", ".", t)          # "daraz dot pk" -> "daraz.pk"
    t = re.sub(r"\s*\.\s*", ".", t)               # "github . com" -> "github.com"
    t = re.sub(r"^(?:https?://)?(?:www\.)?", "", t).strip("/ ")
    if not t:
        return None, None, None
    if t in SITES:
        return SITES[t], t, "site"
    if DOMAIN_RE.match(t):
        return "https://" + t, t.split("/")[0], "site"
    if re.fullmatch(r"[a-z0-9-]{3,30}", t):
        host = _guess_host(t)
        if host:
            return "https://" + host, host, "site"
    if explicit:
        return SEARCH_URLS["google"] + urllib.parse.quote_plus(t), t, "search"
    return None, None, None


def _go(target, explicit):
    url, label, kind = _site_url(target, explicit)
    if kind is None:
        return None
    _open_url(url)
    if kind == "search":
        return f"I could not find a website called '{label}', so I searched Google for it."
    return f"Opened {label}."


# ---------------------------------------------------------------- date and time
def _datetime_reply(t):
    if len(t.split()) > 8 or re.match(r"^(?:open|play|search|find|start|launch|go|visit)\b", t):
        return None
    if not re.match(r"^(?:what|whats|what's|tell|show|give|current|today|todays|today's|now|"
                    r"time|date|day|which|do you know)\b", t):
        return None
    want_time = re.search(r"\b(?:time|clock)\b", t)
    want_date = re.search(r"\b(?:date|day)\b", t)
    if not (want_time or want_date):
        return None
    now = datetime.datetime.now()
    clock = now.strftime("%I:%M %p").lstrip("0")
    day = now.strftime("%A, %d %B %Y")
    if want_time and want_date:
        return f"It is {clock} on {day}."
    if want_time:
        return f"The time is {clock}."
    return f"Today is {day}."


# ---------------------------------------------------------------- main entry
def run(text):
    """Returns a reply text if this was a known command, otherwise None (the AI answers)."""
    t = " ".join(str(text).lower().strip().rstrip(".!?").split())
    t = re.sub(r"^(?:please|can you|could you|hey nexus)\s+", "", t)
    t = re.sub(r"\s+please$", "", t)
    t = re.sub(r"\byou\s+tube\b", "youtube", t)       # speech sometimes writes "you tube"
    if not t:
        return None

    reply = _datetime_reply(t)
    if not reply and weather is not None:
        reply = weather.reply(t)
    if reply:
        return reply

    # "open chrome and go to youtube"  ->  "go to youtube"
    m = re.match(r"^(?:open|start|launch)\s+(?:google\s+)?chrome(?:\s+(?:and|then)\s+(.+))?$", t)
    if m:
        if not m.group(1):
            return "Opened Chrome." if _open_chrome() else "Could not open Chrome."
        t = m.group(1).strip()
    t = re.sub(r"\s+(?:in|on|using|with)\s+(?:google\s+)?chrome$", "", t)

    # YouTube and Google searches
    m = re.match(r"^(?:open|start|launch|go to)\s+(youtube|google)\s+(?:(?:and|then|&)\s+)?"
                 r"(?:play|search for|search|find|look for)\s+(?:for\s+)?(.+)$", t)
    if m:
        return _search(m.group(1), m.group(2))
    m = re.match(r"^(?:play|search for|find)\s+(.+?)\s+(?:on|in)\s+(youtube|google)$", t)
    if m:
        return _search(m.group(2), m.group(1))
    m = re.match(r"^(?:search|find|look up)\s+(youtube|google)\s+(?:for\s+)?(.+)$", t)
    if m:
        return _search(m.group(1), m.group(2))
    m = re.match(r"^(?:search google for|google)\s+(.+)$", t)
    if m:
        return _search("google", m.group(1))

    # websites
    if re.match(r"^(?:open|launch|start|go to)\s+(?:a\s+|the\s+)?(?:web\s*browser|browser)$", t):
        return "Opened Chrome." if _open_chrome() else "Could not open Chrome."
    if re.match(r"^(?:open|visit|go to)\s+(?:a\s+|the\s+|any\s+)?"
                r"(?:website|web site|site|web page|webpage)$", t):
        return "Which website? Say or type, for example: open website daraz.pk"
    m = re.match(r"^(?:open|visit|launch)\s+(?:the\s+)?(?:website|web site|site|web page|webpage)"
                 r"\s+(?:of\s+|called\s+|named\s+)?(.+)$", t)
    if m:
        return _go(m.group(1), explicit=True)
    m = re.match(r"^(?:open|visit)\s+(?:the\s+)?(.+?)\s+(?:website|web site|site|web page|webpage)$", t)
    if m:
        return _go(m.group(1), explicit=True)
    m = re.match(r"^(?:go to|goto|visit|browse|navigate to|take me to)\s+(?:the\s+)?"
                 r"(?:website\s+)?(.+)$", t)
    if m:
        return _go(m.group(1), explicit=True)

    # open <something>
    m = re.match(r"^(?:open|start|launch)\s+(?:the\s+|my\s+)?(.+)$", t)
    if m:
        name = m.group(1).strip()
        if name in FOLDERS:
            try:
                subprocess.Popen(["explorer", FOLDERS[name]])
                return f"Opened {name}."
            except Exception as e:
                return f"Could not open {name}: {e}"
        if name in APPS:
            if _launch(APPS[name]):
                return f"Opened {name}."
            return f"Could not open {name}."
        return _go(name, explicit=False)       # a website, or None for the AI

    m = re.match(r"^play\s+(.+)$", t)
    if m:
        return _search("youtube", m.group(1))

    return None