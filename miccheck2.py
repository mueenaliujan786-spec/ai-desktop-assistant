import numpy as np
import sounddevice as sd

for i, d in enumerate(sd.query_devices()):
    if d["max_input_channels"] < 1 or "Stereo Mix" in d["name"]:
        continue
    rate = int(d["default_samplerate"])
    print(f"\n[{i}] {d['name']}  -> count out loud now...")
    try:
        a = sd.rec(int(3 * rate), samplerate=rate, channels=1, dtype="float32", device=i)
        sd.wait()
        print(f"     peak = {float(np.abs(a).max()):.3f}")
    except Exception as e:
        print("     failed:", str(e)[:80])