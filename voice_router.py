import chrome_voice
import voice

CANCELLED = "Cancelled"

# Chrome problems where the offline engine (Vosk) should take over
_FALLBACK_STARTS = (
    "No internet",
    "This browser has no speech",
    "Chrome did not answer",
    "Chrome blocked",
    "Chrome cannot find",
    "Port ",
)


class Router:
    """Same interface as voice.listener, so gui.py does not need other changes.
    Chrome speech first, Vosk (offline) as the fallback."""

    def __init__(self):
        self.last_confidence = 0.0
        self.last_source = "free"
        self.last_engine = ""
        self.fallback_note = ""
        self._active = "chrome"
        self._cancelled = False

    def warm_up(self):
        pass        # Vosk is loaded only when it is needed (saves RAM)

    def listen(self, wait_seconds=8, min_confidence=0.0, on_ready=None, on_partial=None):
        """Returns (text, error). Exactly one of them is None."""
        self._cancelled = False
        self._active = "chrome"
        self.fallback_note = ""
        if on_ready:
            try:
                on_ready()
            except Exception:
                pass

        text, err = chrome_voice.listen(wait_seconds, on_partial=on_partial)
        if text:
            self.last_engine = "chrome"
            self.last_confidence = chrome_voice.last_confidence
            said = text.lower().strip(" .!?")
            self.last_source = "cmd" if said in ("stop", "cancel") else "free"
            return text, None

        if (self._cancelled or err == CANCELLED or not err
                or not err.startswith(_FALLBACK_STARTS)):
            return None, err

        # Chrome could not be used: switch to the offline engine
        self.fallback_note = err
        self._active = "vosk"
        text, err2 = voice.listener.listen(wait_seconds, min_confidence,
                                           on_ready, on_partial)
        self.last_engine = "vosk"
        self.last_confidence = voice.listener.last_confidence
        self.last_source = voice.listener.last_source
        return text, err2

    def stop(self):
        """Finish now and return what was heard so far."""
        if self._active == "vosk":
            voice.listener.stop()
        else:
            chrome_voice.stop()

    def cancel(self):
        self._cancelled = True
        chrome_voice.cancel()
        voice.listener.cancel()

    def shutdown(self):
        self._cancelled = True
        try:
            chrome_voice.cancel()
        except Exception:
            pass
        voice.listener.shutdown()


listener = Router()

if __name__ == "__main__":
    print("Say: open youtube and play atif aslam songs")
    result = listener.listen(10, on_partial=lambda t: print("   hearing:", t))
    print(result, "| engine:", listener.last_engine)
    if listener.fallback_note:
        print("Fallback reason:", listener.fallback_note)