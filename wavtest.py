import os
import subprocess
import tempfile
import wave

import numpy as np
import sounddevice as sd

RATE = 16000
SECONDS = 4

PS = r'''
param([string]$wav, [string]$mode)
Add-Type -AssemblyName System.Speech
$r = New-Object System.Speech.Recognition.SpeechRecognitionEngine
$r.SetInputToWaveFile($wav)
if ($mode -eq "cmd") {
    $c = New-Object System.Speech.Recognition.Choices
    foreach ($a in @("open calculator","open notepad","open paint","open explorer","open chrome","open youtube","create file","search file","download file","play music","stop")) { $c.Add($a) }
    $r.LoadGrammar((New-Object System.Speech.Recognition.Grammar((New-Object System.Speech.Recognition.GrammarBuilder($c)))))
} else {
    $r.LoadGrammar((New-Object System.Speech.Recognition.DictationGrammar))
}
$x = $r.Recognize()
if ($x) { Write-Output ($x.Text + "|" + [math]::Round($x.Confidence,2)) } else { Write-Output "NOTHING" }
'''

print("Get ready. Recording starts now - say 'open calculator' clearly.")
a = sd.rec(int(SECONDS * RATE), samplerate=RATE, channels=1, dtype="float32")
sd.wait()
a = a[:, 0]

peak = float(np.abs(a).max())
print(f"original peak = {peak:.2f}")
if peak > 0.01:
    a = a * (0.7 / peak)        # software volume: scale to a healthy level
a = np.clip(a, -1, 1)

wav_path = os.path.join(tempfile.gettempdir(), "nexus_test.wav")
with wave.open(wav_path, "wb") as w:
    w.setnchannels(1)
    w.setsampwidth(2)
    w.setframerate(RATE)
    w.writeframes((a * 32767).astype(np.int16).tobytes())

fd, ps_path = tempfile.mkstemp(suffix=".ps1")
with os.fdopen(fd, "w", encoding="utf-8-sig") as f:
    f.write(PS)

for mode in ("cmd", "dict"):
    r = subprocess.run(
        ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", ps_path, wav_path, mode],
        capture_output=True, text=True, timeout=60,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    print(f"[{mode}] ->", (r.stdout or "").strip() or (r.stderr or "").strip()[:200])

os.remove(ps_path)