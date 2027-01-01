import numpy as np
import sounddevice as sd

print("Input devices:")
for i, d in enumerate(sd.query_devices()):
    if d["max_input_channels"] > 0:
        print(f"  {i}: {d['name']}")
print("Default input:", sd.default.device[0])

print("\nTalk now for 4 seconds...")
audio = sd.rec(int(4 * 16000), samplerate=16000, channels=1, dtype="float32")
sd.wait()
peak = float(np.abs(audio).max())
print(f"Peak level: {peak:.3f}")
print("GOOD" if peak > 0.1 else "TOO QUIET - fix the volume or pick another device")