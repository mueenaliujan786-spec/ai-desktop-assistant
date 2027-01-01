import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

HERE = Path(__file__).resolve().parent
BASE = "https://generativelanguage.googleapis.com/v1beta"


def find_key():
    key = os.getenv("GEMINI_API_KEY", "").strip()
    if key:
        return key, "environment variable"
    env = HERE / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if line.startswith("GEMINI_API_KEY"):
                value = line.partition("=")[2].strip().strip('"').strip("'")
                if value:
                    return value, ".env file"
    try:
        import settings          # may load the key into the environment
        key = os.getenv("GEMINI_API_KEY", "").strip()
        if key:
            return key, "settings.py"
    except Exception:
        pass
    return "", ""


def find_model():
    try:
        import settings
        return str(settings.get("gemini_model")).replace("models/", "")
    except Exception:
        return ""


def call(url, key, body=None):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(
        url, data=data,
        headers={"Content-Type": "application/json", "x-goog-api-key": key})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")
    except Exception as e:
        return 0, f"{type(e).__name__}: {e}"


key, where = find_key()
if not key:
    print("NO KEY FOUND. Open Settings in the app, paste your Gemini key, click Save.")
    raise SystemExit

print("Key found in:", where, "| length:", len(key))
model = find_model()
print("Model in your settings:", model or "(not found)")

print("\n--- Step A: which models can this key use? ---")
status, text = call(f"{BASE}/models?pageSize=200", key)
print("HTTP", status)
if status == 200:
    names = []
    for m in json.loads(text).get("models", []):
        if "generateContent" in m.get("supportedGenerationMethods", []):
            names.append(m["name"].replace("models/", ""))
    for n in [n for n in names if "flash" in n][:15]:
        print("  ", n)
else:
    print(text[:400])

print("\n--- Step B: test the model from your settings ---")
if model:
    status, text = call(
        f"{BASE}/models/{model}:generateContent", key,
        {"contents": [{"parts": [{"text": "Reply with the single word: OK"}]}]})
    print("HTTP", status)
    print(text[:500])
else:
    print("Skipped (no model name found).")