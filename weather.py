import json
import re
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
PLACES_FILE = HERE / "places.json"     # your own list of towns (easy to edit)

DEFAULT_CITY = "Karachi"               # used when you do not say a city
HOME_COUNTRY = "PK"                    # if several places share a name, this country wins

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

_WEATHER_WORDS = re.compile(
    r"\b(?:weather|temperature|forecast|mausam)\b|will it rain|is it raining|how hot|how cold")

# words that are not part of a city name
_FILLER = set("""
a an the what whats what's is are was will it its it's how hows how's
today todays today's tomorrow tonight now right currently current
like tell me show give please weather temperature forecast report update
condition conditions in at of for near around outside here my
rain raining snow hot cold check can you could do know about ka ki ke mausam
""".split())

_MY_PLACE = re.compile(r"\b(?:my|this|our)\s+(?:city|area|place|town|location)\b")


# ---------------------------------------------------------------- network
def _contexts():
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
    for ctx in _contexts():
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


# ---------------------------------------------------------------- places
def _load_places():
    """places.json: {"gambat": {"name": "Gambat, Sindh, Pakistan", "lat": 27.35, "lon": 68.52}}"""
    try:
        data = json.loads(PLACES_FILE.read_text(encoding="utf-8-sig"))
        return {str(k).strip().lower(): v for k, v in data.items() if isinstance(v, dict)}
    except (OSError, ValueError, AttributeError):
        return {}


def _lookup(city):
    """Returns {'label', 'lat', 'lon'} or None."""
    places = _load_places()
    entry = places.get(city.strip().lower())
    if entry:
        try:
            return {"label": str(entry.get("name") or city.title()),
                    "lat": float(entry["lat"]), "lon": float(entry["lon"])}
        except (KeyError, TypeError, ValueError):
            pass
    geo = _get_json("https://geocoding-api.open-meteo.com/v1/search?" + urllib.parse.urlencode(
        {"name": city, "count": 5, "language": "en", "format": "json"}))
    results = geo.get("results") or []
    if not results:
        return None
    chosen = next((r for r in results if r.get("country_code") == HOME_COUNTRY), results[0])
    label = chosen.get("name", city)
    if chosen.get("admin1") and chosen["admin1"] != label:
        label += ", " + chosen["admin1"]
    if chosen.get("country"):
        label += ", " + chosen["country"]
    return {"label": label, "lat": chosen["latitude"], "lon": chosen["longitude"]}


# ---------------------------------------------------------------- understanding the question
def is_weather_question(t):
    if len(t.split()) > 12 or re.match(r"^(?:open|play|search|find|start|launch|go|visit)\b", t):
        return False
    return bool(_WEATHER_WORDS.search(t))


def city_from(t):
    """Removes the filler words; whatever is left is the city. No city -> DEFAULT_CITY."""
    t = _MY_PLACE.sub(" ", t)
    words = [w for w in re.findall(r"[a-z][a-z'.-]*", t) if w not in _FILLER]
    city = " ".join(words).strip()
    return city.title() if city else DEFAULT_CITY


# ---------------------------------------------------------------- the answer
def reply(t):
    """t is the lower-case question. Returns the reply text, or None if not a weather question."""
    if not is_weather_question(t):
        return None
    tomorrow = "tomorrow" in t
    city = city_from(t)
    deg = "\u00b0C"
    try:
        place = None
        words = city.split()
        for n in range(len(words), 0, -1):          # "lahore pakistan" -> try "lahore"
            place = _lookup(" ".join(words[:n]))
            if place:
                break
        if not place:
            return (f"I could not find a place called '{city}'. "
                    "You can add it to places.json (name, lat, lon).")
        data = _get_json("https://api.open-meteo.com/v1/forecast?" + urllib.parse.urlencode({
            "latitude": place["lat"], "longitude": place["lon"],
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
        label = place["label"]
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


if __name__ == "__main__":
    question = " ".join(sys.argv[1:]).lower() or "weather today"
    print("City understood:", city_from(question))
    print(reply(question) or "That is not a weather question.")