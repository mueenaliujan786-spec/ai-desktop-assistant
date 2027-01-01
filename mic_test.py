import os
import wave

import numpy as np
import sounddevice as sd

RATE = 16000
SECONDS = 5

print("Speak now: play atif aslam songs")
audio = sd.rec(int(SECONDS * RATE), samplerate=RATE, channels=1, dtype="int16")
sd.wait()

peak = int(np.abs(audio).max())
rms = int(np.sqrt(np.mean(audio.astype(np.float32) ** 2)))
print("Peak level:", peak, "of 32767")
print("Average level:", rms)

with wave.open("mic_test.wav", "wb") as w:
    w.setnchannels(1)
    w.setsampwidth(2)
    w.setframerate(RATE)
    w.writeframes(audio.tobytes())

os.startfile("mic_test.wav")