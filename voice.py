import atexit
import json
import os
import queue
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
WORKER = os.path.join(HERE, "stt_worker.py")
LOG = os.path.join(HERE, "voice_worker.log")

BIG_MODEL = os.path.join(HERE, "models", "vosk-model-en-us-0.22-lgraph")
SMALL_MODEL = os.path.join(HERE, "models", "vosk-model-small-en-us-0.15")

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
MAX_LOG_BYTES = 500_000
MAX_HINTS = 50
LOAD_TIMEOUT = 180            # the big model loads slowly when RAM is nearly full
CANCELLED = "Cancelled"


def _valid(path):
    return bool(path) and os.path.isdir(os.path.join(path, "am"))


def _pick_model():
    """VOSK_MODEL (if set and valid) > big lgraph model > small model."""
    env = os.environ.get("VOSK_MODEL")
    for path in (env, BIG_MODEL, SMALL_MODEL):
        if _valid(path):
            return path
    return env or BIG_MODEL      # nothing valid: this path is shown in the error


MODEL_DIR = _pick_model()


def _kill_tree(proc):
    """Stops the worker AND its child (a venv launcher starts a second python)."""
    if proc.poll() is None:
        try:
            if os.name == "nt":
                subprocess.run(
                    ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    creationflags=_NO_WINDOW, timeout=5)
            else:
                proc.kill()
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
    try:
        proc.wait(timeout=2)
    except Exception:
        pass


class Listener:
    """Speech-to-text in a SEPARATE process (Vosk). A crash there can never close the GUI.

    listen() returns (text, error). Exactly one of them is None.
    After a result: last_confidence, last_source ("cmd" = exact known command,
    "free" = free text) and heard_hints are updated.
    If the big model cannot start, the small one is used and fallback_note is set.
    """

    def __init__(self):
        self.model_dir = MODEL_DIR
        self._proc = None
        self._q = queue.Queue()
        self._loaded = False
        self._lock = threading.RLock()       # protects the process
        self._busy = threading.Lock()        # one listen / warm-up at a time
        self._flag_lock = threading.Lock()   # protects _listening
        self._cancelled = False
        self._listening = False              # a listen() call is running
        self._recording = False              # the worker is actually recording
        self.last_confidence = 0.0
        self.last_source = "free"
        self.last_note = ""
        self.fallback_note = ""
        self.heard_hints = []

    # ---------------- helpers ----------------
    def model_name(self):
        return os.path.basename(self.model_dir.rstrip("\\/"))

    def is_ready(self):
        return self._loaded and self._alive()

    def check_setup(self):
        """Returns an error text if something is missing, else None."""
        if not os.path.isfile(WORKER):
            return f"Missing file stt_worker.py (expected in {HERE})"
        if not _valid(self.model_dir):
            return f"Speech model not found. Expected the folder: {self.model_dir}"
        return None

    @staticmethod
    def _log_tail(limit=300):
        try:
            with open(LOG, "rb") as f:
                f.seek(0, os.SEEK_END)
                size = f.tell()
                f.seek(max(0, size - 2000))
                lines = f.read().decode("utf-8", "replace").strip().splitlines()
            return " | ".join(l.strip() for l in lines[-3:] if l.strip())[-limit:]
        except OSError:
            return ""

    def _alive(self):
        return self._proc is not None and self._proc.poll() is None

    def _send(self, text):
        try:
            self._proc.stdin.write(text + "\n")
            self._proc.stdin.flush()
            return True
        except Exception:
            return False

    def _start(self):
        with self._lock:
            if self._alive():
                return
            self._loaded = False
            self._q = queue.Queue()
            try:
                if os.path.getsize(LOG) > MAX_LOG_BYTES:
                    os.remove(LOG)
            except OSError:
                pass
            env = dict(os.environ)
            env["VOSK_MODEL"] = self.model_dir   # tell the worker which model to load
            with open(LOG, "a", encoding="utf-8", errors="replace") as logf:
                proc = subprocess.Popen(
                    [sys.executable, WORKER],
                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=logf,
                    text=True, encoding="utf-8", errors="replace", bufsize=1,
                    cwd=HERE, creationflags=_NO_WINDOW, env=env,
                )
            self._proc = proc
            q = self._q

            def read():
                try:
                    for line in proc.stdout:
                        try:
                            q.put(json.loads(line))
                        except ValueError:
                            pass
                except Exception:
                    pass
                q.put({"event": "dead"})

            threading.Thread(target=read, daemon=True).start()

    def _wait_loaded(self, timeout=LOAD_TIMEOUT, cancellable=True):
        """Returns None when the model is loaded, otherwise an error text."""
        if self._loaded:
            return None
        deadline = time.monotonic() + timeout
        while True:
            if cancellable and self._cancelled:
                return CANCELLED
            left = deadline - time.monotonic()
            if left <= 0:
                return "Speech engine took too long to start"
            try:
                ev = self._q.get(timeout=min(0.25, left))
            except queue.Empty:
                continue
            kind = ev.get("event")
            if kind == "loaded":
                self._loaded = True
                return None
            if kind == "note":
                self.last_note = str(ev.get("msg", ""))
            if kind in ("dead", "error"):
                detail = ev.get("msg") or self._log_tail() or "see voice_worker.log"
                return "Speech engine could not start: " + detail

    def _kill(self):
        with self._lock:
            proc = self._proc
            self._proc = None
            self._loaded = False
            self._recording = False
        if proc is not None:
            try:
                proc.stdin.close()
            except Exception:
                pass
            _kill_tree(proc)

    def _load_engine(self, cancellable=True):
        """Starts the worker and waits for the model. If the big model fails
        (for example not enough RAM), the small model is tried once."""
        self._start()
        err = self._wait_loaded(LOAD_TIMEOUT, cancellable)
        if err is None or err == CANCELLED:
            return err
        if self.model_dir == BIG_MODEL and _valid(SMALL_MODEL):
            self._kill()
            self.model_dir = SMALL_MODEL
            self.fallback_note = ("The big speech model could not start, "
                                  "so the small model is used.")
            self._start()
            return self._wait_loaded(LOAD_TIMEOUT, cancellable)
        return err

    # ---------------- public API ----------------
    def warm_up(self):
        """Optional: call once at app start so the first mic click is fast."""
        def run():
            if self.check_setup():
                return
            with self._busy:
                try:
                    err = self._load_engine(cancellable=False)
                    if err:
                        self._kill()
                except Exception:
                    self._kill()
        threading.Thread(target=run, daemon=True).start()

    def listen(self, wait_seconds=8, min_confidence=0.0, on_ready=None, on_partial=None):
        """Listen once. Returns (text, error)."""
        with self._flag_lock:
            if self._listening:
                return None, "Already listening"
            self._listening = True
            self._cancelled = False
        try:
            # wait for a warm-up in progress, but let Stop/Cancel interrupt the wait
            while not self._busy.acquire(timeout=0.25):
                if self._cancelled:
                    return None, CANCELLED
            try:
                self.heard_hints = []
                return self._listen(wait_seconds, min_confidence, on_ready, on_partial)
            except Exception as e:
                self._kill()
                return None, f"Speech error: {e}"
            finally:
                self._busy.release()
        finally:
            self._recording = False
            self._cancelled = False
            with self._flag_lock:
                self._listening = False

    def _listen(self, wait_seconds, min_confidence, on_ready, on_partial):
        wait = int(max(2, min(float(wait_seconds), 120)))

        err = self.check_setup()
        if err:
            return None, err

        err = self._load_engine()
        if err == CANCELLED:
            return None, CANCELLED
        if err:
            self._kill()
            return None, err
        if self._cancelled:
            return None, CANCELLED

        try:                                        # drop stale events
            while True:
                self._q.get_nowait()
        except queue.Empty:
            pass

        if not self._send(f"LISTEN {wait}"):
            self._kill()
            return None, "Could not talk to the speech engine"
        self._recording = True
        deadline = time.monotonic() + wait + 45

        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                self._kill()
                return None, "Speech recognition timed out"
            try:
                ev = self._q.get(timeout=min(left, 0.5))
            except queue.Empty:
                continue
            kind = ev.get("event")

            if kind == "ready":
                if on_ready:
                    try:
                        on_ready()
                    except Exception:
                        pass
            elif kind == "partial":
                self.heard_hints.append(ev.get("text", ""))
                del self.heard_hints[:-MAX_HINTS]
                if on_partial:
                    try:
                        on_partial(ev.get("text", ""))
                    except Exception:
                        pass
            elif kind == "note":
                self.last_note = str(ev.get("msg", ""))
            elif kind == "cancelled":
                return None, CANCELLED
            elif kind == "result":
                if self._cancelled:
                    return None, CANCELLED
                text = (ev.get("text") or "").strip()
                self.last_confidence = float(ev.get("conf", 0.0))
                self.last_source = ev.get("source", "free")
                if not text:
                    return None, "I didn't hear anything"
                if self.last_source == "free" and self.last_confidence < min_confidence:
                    return None, f"Not sure what you said (heard: '{text}'). Please try again."
                return text, None
            elif kind == "error":
                return None, "Speech error: " + str(ev.get("msg", "unknown"))
            elif kind == "dead":
                tail = self._log_tail()
                self._kill()
                return None, "Speech engine stopped unexpectedly" + (f": {tail}" if tail else "")

    def stop(self):
        """Finish now and return what was heard so far (the Stop button)."""
        if self._recording and self._alive():
            self._send("STOP")

    def cancel(self):
        """Throw the recording away."""
        if not self._listening:
            return
        self._cancelled = True
        if self._recording and self._alive():
            self._send("CANCEL")

    def shutdown(self):
        """Call from the window's on_close."""
        self._cancelled = True
        proc = self._proc
        if proc is not None and proc.poll() is None:
            self._send("QUIT")
            try:
                proc.wait(timeout=1.0)
            except Exception:
                pass
        self._kill()


listener = Listener()
atexit.register(listener.shutdown)

if __name__ == "__main__":
    print("Model:", listener.model_name())
    print("Loading the speech engine (the big model takes 20 to 40 seconds)...")
    t0 = time.monotonic()
    result = listener.listen(on_ready=lambda: print(
        f">>> SPEAK NOW <<<  (started in {time.monotonic() - t0:.0f}s)"),
        on_partial=lambda t: print("   hearing:", t))
    print(result, "| confidence:", round(listener.last_confidence, 2),
          "| source:", listener.last_source)
    if listener.fallback_note:
        print("NOTE:", listener.fallback_note)
    print("Model used:", listener.model_name())
    listener.shutdown()