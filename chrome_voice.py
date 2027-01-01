import json
import os
import subprocess
import threading
import time
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HOST = "127.0.0.1"
PORT = 8765                 # keep the same port: Chrome remembers the mic permission for it
LANG = "en-US"              # try "en-IN" if names are still wrong
CANCELLED = "Cancelled"

PAGE = r"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>NEXUS Voice</title>
<style>
body{background:#0b0f1a;color:#fff;font-family:Segoe UI,Arial,sans-serif;text-align:center;padding-top:28px}
#s{font-size:20px;margin:0 0 14px 0}
#t{font-size:18px;color:#9db7ff;padding:0 16px;min-height:50px}
</style></head>
<body>
<h2 id="s">Starting...</h2>
<div id="t"></div>
<script>
const p = new URLSearchParams(location.search);
const sid = p.get('sid') || '0';
const sec = parseInt(p.get('sec') || '10', 10);
const lang = p.get('lang') || 'en-US';
let sent = false;

function post(path, o) {
  o.sid = sid;
  return fetch(path, {method: 'POST', headers: {'Content-Type': 'application/json'},
                      body: JSON.stringify(o)});
}
function finish(o) {
  if (sent) return;
  sent = true;
  post('/result', o).finally(() => setTimeout(() => window.close(), 300));
}

const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
if (!SR) {
  finish({error: 'no-support'});
} else {
  const r = new SR();
  r.lang = lang;
  r.interimResults = true;
  r.continuous = false;
  r.maxAlternatives = 1;
  let finalText = '', conf = 0;

  r.onstart = () => { document.getElementById('s').textContent = 'Listening... speak now'; };
  r.onresult = (e) => {
    let interim = '';
    for (let i = e.resultIndex; i < e.results.length; i++) {
      const res = e.results[i];
      if (res.isFinal) { finalText += res[0].transcript; conf = res[0].confidence; }
      else { interim += res[0].transcript; }
    }
    const shown = (finalText + ' ' + interim).trim();
    document.getElementById('t').textContent = shown;
    post('/partial', {text: shown}).catch(() => {});
  };
  r.onerror = (e) => finish({error: e.error});
  r.onend = () => finish({text: finalText.trim(), conf: conf});

  try { r.start(); } catch (e) { finish({error: String(e)}); }

  setTimeout(() => { try { r.stop(); } catch (e) {} }, sec * 1000);

  setInterval(async () => {
    if (sent) return;
    try {
      const t = await (await fetch('/poll?sid=' + sid)).text();
      if (t === 'stop') { try { r.stop(); } catch (e) {} }
      else if (t === 'cancel') { sent = true; try { r.abort(); } catch (e) {} window.close(); }
    } catch (e) {}
  }, 300);
}
</script>
</body></html>
"""

_lock = threading.Lock()
_state = {"sid": "", "result": None, "partial": "", "stop": False, "cancel": False}
_server = None
_listening = False
last_confidence = 0.0


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send(self, code, body, ctype="text/plain; charset=utf-8"):
        data = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        q = urllib.parse.parse_qs(u.query)
        if u.path == "/listen":
            self._send(200, PAGE, "text/html; charset=utf-8")
        elif u.path == "/poll":
            sid = q.get("sid", [""])[0]
            cmd = "ok"
            with _lock:
                if sid == _state["sid"]:
                    if _state["cancel"]:
                        cmd = "cancel"
                    elif _state["stop"]:
                        cmd = "stop"
            self._send(200, cmd)
        elif u.path == "/ping":
            self._send(200, "pong")
        else:
            self._send(404, "not found")

    def do_POST(self):
        try:
            n = int(self.headers.get("Content-Length") or 0)
            data = json.loads(self.rfile.read(n).decode("utf-8") or "{}")
        except (ValueError, OSError):
            data = {}
        with _lock:
            if str(data.get("sid")) == _state["sid"]:
                if self.path == "/partial":
                    _state["partial"] = str(data.get("text", ""))
                elif self.path == "/result":
                    _state["result"] = data
        self._send(200, "ok")


def _ensure_server():
    global _server
    if _server is not None:
        return None
    try:
        _server = ThreadingHTTPServer((HOST, PORT), Handler)
    except OSError as e:
        return f"Port {PORT} is busy ({e}). Close other copies of the app and try again."
    threading.Thread(target=_server.serve_forever, daemon=True).start()
    return None


def _chrome_path():
    for base in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)"),
                 os.environ.get("LOCALAPPDATA")):
        if base:
            path = os.path.join(base, "Google", "Chrome", "Application", "chrome.exe")
            if os.path.isfile(path):
                return path
    return None


def _open_page(url):
    chrome = _chrome_path()
    if chrome:
        subprocess.Popen([chrome, f"--app={url}", "--window-size=460,240",
                          "--window-position=40,40"])
    else:
        webbrowser.open(url)


def _explain(err):
    return {
        "not-allowed": "Chrome blocked the microphone. Click the lock icon in the Chrome "
                       "window, set Microphone to Allow, and try again.",
        "service-not-allowed": "Chrome blocked speech recognition.",
        "no-speech": "I didn't hear anything",
        "network": "No internet connection for speech recognition.",
        "audio-capture": "Chrome cannot find a microphone.",
        "aborted": CANCELLED,
        "no-support": "This browser has no speech recognition. Use Chrome.",
    }.get(err, f"Speech error: {err}")


def listen(seconds=10, on_partial=None):
    """Listen once. Returns (text, error). Exactly one of them is None."""
    global _listening, last_confidence
    seconds = int(max(3, min(float(seconds), 60)))
    with _lock:
        if _listening:
            return None, "Already listening"
        _listening = True
    try:
        err = _ensure_server()
        if err:
            return None, err
        sid = str(int(time.time() * 1000))
        with _lock:
            _state.update(sid=sid, result=None, partial="", stop=False, cancel=False)
        _open_page(f"http://{HOST}:{PORT}/listen?sid={sid}&sec={seconds}"
                   f"&lang={urllib.parse.quote(LANG)}")

        deadline = time.monotonic() + seconds + 40   # extra time for the permission popup
        last = ""
        res = None
        while time.monotonic() < deadline:
            with _lock:
                res, part, cancelled = _state["result"], _state["partial"], _state["cancel"]
            if part != last:
                last = part
                if on_partial:
                    try:
                        on_partial(part)
                    except Exception:
                        pass
            if cancelled:
                return None, CANCELLED
            if res is not None:
                break
            time.sleep(0.1)
        if res is None:
            return None, "Chrome did not answer. Did you click Allow for the microphone?"

        if res.get("error"):
            return None, _explain(res["error"])
        text = (res.get("text") or "").strip()
        try:
            last_confidence = float(res.get("conf") or 0.0)
        except (TypeError, ValueError):
            last_confidence = 0.0
        if not text:
            return None, "I didn't hear anything"
        return text, None
    finally:
        with _lock:
            _listening = False


def stop():
    """Finish now and return what was heard so far."""
    with _lock:
        _state["stop"] = True


def cancel():
    """Throw the recording away."""
    with _lock:
        _state["cancel"] = True


if __name__ == "__main__":
    print("A small Chrome window will open.")
    print("First time only: click ALLOW when Chrome asks for the microphone.")
    print("Then say: play atif aslam songs")
    result = listen(10, on_partial=lambda t: print("   hearing:", t))
    print(result, "| confidence:", round(last_confidence, 2))