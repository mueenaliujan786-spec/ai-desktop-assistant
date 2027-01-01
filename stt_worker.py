import difflib
import json
import os
import queue
import sys
import threading
import time

import numpy as np
import sounddevice as sd
from vosk import KaldiRecognizer, Model, SetLogLevel

SetLogLevel(-1)
sys.stdout.reconfigure(encoding="utf-8")
try:
    sys.stdin.reconfigure(encoding="utf-8")
except Exception:
    pass

RATE = 16000
HERE = os.path.dirname(os.path.abspath(__file__))
BIG_MODEL = os.path.join(HERE, "models", "vosk-model-en-us-0.22-lgraph")
SMALL_MODEL = os.path.join(HERE, "models", "vosk-model-small-en-us-0.15")
DEFAULT_MODEL = BIG_MODEL if os.path.isdir(os.path.join(BIG_MODEL, "am")) else SMALL_MODEL
MODEL_DIR = os.environ.get("VOSK_MODEL", DEFAULT_MODEL)
MIC = os.environ.get("MIC_DEVICE")
MIC = int(MIC) if MIC and MIC.isdigit() else None

# Add or remove phrases here. These are matched very accurately.
# Every "open ..." phrase should also exist in quick_commands.py.
PHRASES = [
    "open calculator", "open notepad", "open paint", "open explorer",
    "open file explorer", "open chrome", "open youtube",
    "open google", "open gmail", "open github", "open chatgpt",
    "open task manager", "open command prompt", "open settings",
    "new chat", "stop", "cancel",
]
MULTI_WORD = [p for p in PHRASES if " " in p]
SINGLE_WORD_MIN_CONF = 0.8       # one-word commands are easy to trigger by accident
FUZZY_CUTOFF = 0.85              # "open calculated" -> "open calculator"

FILLERS = {"the", "a", "an", "uh", "um", "hmm", "oh", "ah", "and", "i", "it",
           "huh", "mm", "so", "but", "or", "of", "to", "in", "is", "he"}

# automatic volume (quiet voices are boosted, loud ones are never clipped)
LEVEL_FLOOR = 2000.0
TARGET_PEAK = 12000.0
MAX_GAIN = 6.0
LEVEL_DECAY = 0.99

PARTIAL_EVERY = 0.25             # seconds between live "hearing:" updates
DRAIN_SECONDS = 6.0              # max time to process leftover audio after Stop


def send(**kw):
    try:
        sys.stdout.write(json.dumps(kw) + "\n")
        sys.stdout.flush()
    except (OSError, ValueError):
        os._exit(0)              # the app closed: stop quietly, leave no hidden process


def avg_conf(res):
    confs = [w.get("conf", 1.0) for w in res.get("result", [])]
    return sum(confs) / len(confs) if confs else 1.0


def match_phrase(text, conf):
    """Returns (phrase, conf) if text is (nearly) one of PHRASES, else None."""
    t = " ".join(text.lower().split())
    if not t:
        return None
    if t in PHRASES:
        if " " not in t and conf < SINGLE_WORD_MIN_CONF:
            return None
        return t, conf
    if " " in t:
        best = difflib.get_close_matches(t, MULTI_WORD, n=1, cutoff=FUZZY_CUTOFF)
        if best:
            ratio = difflib.SequenceMatcher(None, t, best[0]).ratio()
            return best[0], min(conf, ratio) if conf else ratio
    return None


def cmd_hit(res):
    return match_phrase((res.get("text") or "").strip(), avg_conf(res))


def is_filler(text):
    words = [w for w in text.lower().split() if w]
    return not words or all(w in FILLERS for w in words) or len(text.strip()) < 3


def candidate_devices():
    first = [MIC] if MIC is not None else [None]
    others = []
    try:
        for i, d in enumerate(sd.query_devices()):
            name = d["name"].lower()
            if d["max_input_channels"] > 0 and "stereo mix" not in name and i != MIC:
                others.append(i)
    except Exception:
        pass
    return first + others[:4]


def open_stream(callback):
    errors = []
    for dev in candidate_devices():
        try:
            stream = sd.RawInputStream(samplerate=RATE, blocksize=2000, dtype="int16",
                                       channels=1, device=dev, callback=callback)
            stream.start()
            return stream
        except Exception as e:
            errors.append(f"device {dev}: {str(e)[:60]}")
    raise RuntimeError("Cannot open the microphone. " + " | ".join(errors))


def listen(model, seconds, cancel, stop, free_only=False):
    """free_only=True: no command list, just free text (for short answers like a song name)."""
    free = KaldiRecognizer(model, RATE)
    free.SetWords(True)
    cmd = None
    if not free_only:
        try:
            cmd = KaldiRecognizer(model, RATE, json.dumps(PHRASES + ["[unk]"]))
            cmd.SetWords(True)
        except Exception as e:                # model without grammar support: free mode only
            cmd = None
            send(event="note", msg=f"command grammar unavailable: {e}"[:150])

    q = queue.Queue(maxsize=200)

    def cb(indata, frames, t, status):
        try:
            q.put_nowait(bytes(indata))
        except queue.Full:
            pass                              # drop audio rather than grow forever

    def result(text, conf, source):
        send(event="result", text=text, conf=conf, source=source)

    run_peak = LEVEL_FLOOR
    last_part = ""
    last_part_time = 0.0

    def prepare(data):
        """Automatic volume. Returns audio bytes, or None if the chunk is empty."""
        nonlocal run_peak
        a = np.frombuffer(data, dtype=np.int16).astype(np.float32)
        if a.size == 0:
            return None
        run_peak = max(run_peak * LEVEL_DECAY, float(np.abs(a).max()), LEVEL_FLOOR)
        gain = max(1.0, min(MAX_GAIN, TARGET_PEAK / run_peak))
        return np.clip(a * gain, -32768, 32767).astype(np.int16).tobytes()

    def accept_free(text, conf):
        """Returns (text, conf, source) for usable free text, else None."""
        if not text:
            return None
        if not free_only:
            m = match_phrase(text, conf)
            if m:
                return m[0], m[1], "cmd"
        if not is_filler(text):
            return text, conf, "free"
        return None

    def feed(chunk, want_partial):
        """Feeds audio to the recognizers.
        Returns (text, conf, source) when a final answer is ready, else None."""
        nonlocal last_part, last_part_time
        if cmd is not None and cmd.AcceptWaveform(chunk):
            hit = cmd_hit(json.loads(cmd.Result()))
            if hit:
                return hit[0], hit[1], "cmd"

        if free.AcceptWaveform(chunk):
            if cmd is not None:
                hit = cmd_hit(json.loads(cmd.FinalResult()))
                cmd.Reset()
                if hit:
                    return hit[0], hit[1], "cmd"
            res = json.loads(free.Result())
            last_part = ""
            out = accept_free((res.get("text") or "").strip(), avg_conf(res))
            if out:
                return out
            # only filler / noise: ignore it and keep listening
        elif want_partial:
            now = time.monotonic()
            if now - last_part_time >= PARTIAL_EVERY:
                last_part_time = now
                part = json.loads(free.PartialResult()).get("partial", "")
                if part and part != last_part:
                    last_part = part
                    send(event="partial", text=part)
        return None

    def final_from_both():
        """Use whatever was heard so far (time is up or Stop was pressed)."""
        if cmd is not None:
            hit = cmd_hit(json.loads(cmd.FinalResult()))
            if hit:
                return hit[0], hit[1], "cmd"
        res = json.loads(free.FinalResult())
        out = accept_free((res.get("text") or "").strip(), avg_conf(res))
        return out if out else ("", 0.0, "free")

    deadline = time.monotonic() + seconds

    stream = open_stream(cb)
    try:
        send(event="ready")
        while time.monotonic() < deadline:
            if cancel.is_set():
                send(event="cancelled")
                return
            if stop.is_set():
                break
            try:
                data = q.get(timeout=0.05)
            except queue.Empty:
                continue
            chunk = prepare(data)
            if chunk is None:
                continue
            out = feed(chunk, want_partial=q.qsize() < 3)
            if out:
                result(*out)
                return

        # Stop or time is up: use the audio that is still waiting in the queue,
        # so the last words you said are not lost. Limited in time, so a slow
        # PC can never make the app wait too long.
        drain_until = time.monotonic() + DRAIN_SECONDS
        while time.monotonic() < drain_until:
            if cancel.is_set():
                send(event="cancelled")
                return
            try:
                data = q.get_nowait()
            except queue.Empty:
                break
            chunk = prepare(data)
            if chunk is None:
                continue
            out = feed(chunk, want_partial=False)
            if out:
                result(*out)
                return
    finally:
        try:
            stream.stop()
            stream.close()
        except Exception:
            pass

    text, conf, source = final_from_both()
    result(text, conf, source)


def main():
    model = Model(MODEL_DIR)
    send(event="loaded")
    cancel = threading.Event()
    stop = threading.Event()
    cmds = queue.Queue()

    def reader():
        # Line format:  LISTEN <seconds> [FREE]   |   STOP   |   CANCEL   |   QUIT
        for line in sys.stdin:
            parts = line.strip().split()
            if not parts:
                continue
            word = parts[0]
            if word == "CANCEL":
                cancel.set()
            elif word == "STOP":
                stop.set()
            elif word == "QUIT":
                cancel.set()
                cmds.put(("QUIT", None))
            elif word == "LISTEN":
                try:
                    secs = max(2.0, min(float(parts[1]), 120.0))
                except (IndexError, ValueError):
                    secs = 8.0
                free_only = "FREE" in parts[2:]
                cancel.clear()                # cleared HERE, in order, so a Cancel that
                stop.clear()                  # arrives after Listen can never be lost
                cmds.put(("LISTEN", (secs, free_only)))
        cancel.set()                          # parent closed: exit, no orphan process
        cmds.put(("QUIT", None))

    threading.Thread(target=reader, daemon=True).start()
    while True:
        cmd, arg = cmds.get()
        # if several requests are waiting, only the newest one is run
        while True:
            try:
                nxt = cmds.get_nowait()
            except queue.Empty:
                break
            if nxt[0] == "QUIT":
                return
            cmd, arg = nxt
        if cmd == "QUIT":
            return
        secs, free_only = arg
        try:
            listen(model, secs, cancel, stop, free_only)
        except Exception as e:
            send(event="error", msg=str(e)[:200])


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        send(event="error", msg=f"worker failed: {e}"[:200])
        raise