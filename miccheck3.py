import wave
import numpy as np
import sounddevice as sd

RATE = 16000
print("Say 'open calculator' now (4 seconds)...")
a = sd.rec(int(4 * RATE), samplerate=RATE, channels=1, dtype="float32")
sd.wait()
a = a[:, 0]

peak = float(np.abs(a).max())
rms = float(np.sqrt(np.mean(a ** 2)))
clipped = float(np.mean(np.abs(a) > 0.98)) * 100
print(f"peak={peak:.2f}  rms={rms:.3f}  clipped samples={clipped:.2f}%")

with wave.open("test.wav", "wb") as w:
    w.setnchannels(1)
    w.setsampwidth(2)
    w.setframerate(RATE)
    w.writeframes((np.clip(a, -1, 1) * 32767).astype(np.int16).tobytes())

print("Playing it back - listen to how it sounds...")
sd.play(a, RATE)
sd.wait()