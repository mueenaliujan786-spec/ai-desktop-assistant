import datetime
import json
import os
import re
import socket
import ssl
import urllib.error
import subprocess
import urllib.parse
import urllib.request
import webbrowser

DEFAULT_CITY = "Karachi"          # used when you do not say a city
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

WEATHER_TEXT = {
    0: "clear sky", 1: "mainly clear", 2: "partly cloudy", 3: "overcast",
    45: "fog", 48: "fog", 51: "light drizzle", 53: "drizzle", 55: "heavy drizzle",
    56: "freezing drizzle", 57: "freezing drizzle",
    61: "light rain", 63: "rain", 65: "heavy rain", 66: "freezing rain", 67: "freezing rain",
    71: "light snow", 73: "snow", 75: "heavy snow", 77: "snow grains",
    80: "light rain showers", 81: "rain showers", 82: "heavy rain showers",
    85: "snow showers", 86: "heavy snow showers",
    95: "thunderstorm", 96: "thunderstorm with hail", 99: "thunderstorm with hail",
}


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
    chrome = _chrome_path()
    if chrome:
        try:
            subprocess.Popen([chrome, url])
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


# ---------------------------------------------------------------- date, time, weather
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


def _ssl_contexts():
    contexts = [ssl.create_default_context()]
    try:
        import certifi
        contexts.append(ssl.create_default_context(cafile=certifi.where()))
    except Exception:
        pass
    return contexts


def _get_json(url, timeout=10):
    req = urllib.request.Request(url, headers={"User-Agent": "NEXUS-AI-Assistant"})
    last = None
    for ctx in _ssl_contexts():
        try:
            with urllib.request.urlopen(req, timeout=timeout, context=ctx) as r:
                return json.loads(r.read().decode("utf-8"))
        except ssl.SSLError as e:
            last = e
        except urllib.error.URLError as e:
            if isinstance(e.reason, ssl.SSLError):
                last = e
            else:
                raise
    raise last


_NOT_A_CITY = {"today", "tomorrow", "tonight", "now", "me", "here", "right now", "outside",
               "my city", "my area", "this week", "please"}


def _city_from(t):
    m = re.search(r"^.*\b(?:in|at|of|for|near)\s+([a-z][a-z .'-]{1,40}?)"
                  r"(?:\s+(?:today|now|right now|tonight|tomorrow|please))?$", t)
    if m:
        city = m.group(1).strip()
        if city and city not in _NOT_A_CITY:
            return city.title()
    return DEFAULT_CITY


def _weather_reply(t):
    if len(t.split()) > 10 or re.match(r"^(?:open|play|search|find|start|launch|go|visit)\b", t):
        return None
    if not re.search(r"\b(?:weather|temperature|forecast)\b|will it rain|is it raining|"
                     r"how hot|how cold", t):
        return None
    tomorrow = "tomorrow" in t
    city = _city_from(t)
    deg = "\u00b0C"
    try:
        geo = _get_json("https://geocoding-api.open-meteo.com/v1/search?" + urllib.parse.urlencode(
            {"name": city, "count": 1, "language": "en", "format": "json"}))
        results = geo.get("results") or []
        if not results:
            return f"I could not find a place called '{city}'."
        place = results[0]
        label = place.get("name", city)
        if place.get("country"):
            label += ", " + place["country"]
        data = _get_json("https://api.open-meteo.com/v1/forecast?" + urllib.parse.urlencode({
            "latitude": place["latitude"], "longitude": place["longitude"],
            "current": "temperature_2m,apparent_temperature,relative_humidity_2m,"
                       "weather_code,wind_speed_10m",
            "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max,"
                     "weather_code",
            "timezone": "auto", "forecast_days": 2}))
        cur, daily = data["current"], data["daily"]
        i = 1 if tomorrow else 0
        lo, hi = daily["temperature_2m_min"][i], daily["temperature_2m_max"][i]
        rain = daily["precipitation_probability_max"][i]
        rain_text = f", rain chance {rain:.0f}%" if rain is not None else ""
        if tomorrow:
            desc = WEATHER_TEXT.get(daily["weather_code"][i], "mixed weather")
            return f"{label} tomorrow: {desc}, {lo:.0f} to {hi:.0f}{deg}{rain_text}."
        desc = WEATHER_TEXT.get(cur["weather_code"], "mixed weather")
        return (f"{label} right now: {cur['temperature_2m']:.0f}{deg} "
                f"(feels like {cur['apparent_temperature']:.0f}{deg}), {desc}. "
                f"Humidity {cur['relative_humidity_2m']:.0f}%, "
                f"wind {cur['wind_speed_10m']:.0f} km/h. "
                f"Today: {lo:.0f} to {hi:.0f}{deg}{rain_text}.")
    except Exception as e:
        return f"I could not get the weather. Check your internet. ({str(e)[:80]})"


# ---------------------------------------------------------------- main entry
def run(text):
    """Returns a reply text if this was a known command, otherwise None (the AI answers)."""
    t = " ".join(str(text).lower().strip().rstrip(".!?").split())
    t = re.sub(r"^(?:(?:please|can you|could you|hey nexus|nexus)[,\s]+)+", "", t)
    t = re.sub(r"\s+please$", "", t)
    t = re.sub(r"\byou\s+tube\b", "youtube", t)       # speech sometimes writes "you tube"
    if not t:
        return None

    # weather first, so "what day will it rain" is not answered as a date question
    reply = _weather_reply(t) or _datetime_reply(t)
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