# Chord detection on a synthetic song with known chords (C, Am, F, G, 2 beats each at 120 bpm), run like the worker runs it.
import os, sys, tempfile, shutil, subprocess
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "laptop"))
os.environ.setdefault("SONGSMITH_CONFIG", os.path.join(tempfile.gettempdir(), "none.ini"))
import songsmith_worker as sw

ace = os.environ.get("ACESTEP_DIR", r"D:\Claude Programs\GH Song Smith\ACESTEP")
py = os.path.join(ace, "python_embeded", "python.exe")
if not os.path.isfile(py):
    print("CHORDS SKIPPED (no ACE-Step python here)"); sys.exit(0)

d = tempfile.mkdtemp()
gen = os.path.join(d, "gen.py")
open(gen, "w").write('''
import numpy as np, soundfile as sf
sr = 44100; notes = {"C": [60, 64, 67], "Am": [57, 60, 64], "F": [53, 57, 60], "G": [55, 59, 62]}
out = []
for chord in ["C", "Am", "F", "G"] * 4:
    t = np.arange(int(sr * 1.0)) / sr   # 1 s = 2 beats at 120 bpm
    sig = sum(sum(0.5 ** h * np.sin(2 * np.pi * 440 * 2 ** ((m - 69) / 12) * (h + 1) * t) for h in range(4)) for m in notes[chord])
    out.append(sig)
sf.write(r"%s", np.concatenate(out) / 8, sr)
''' % os.path.join(d, "song.wav").replace("\\", "/"))
subprocess.run([py, gen], check=True)
got = sw.detect_chords(open(os.path.join(d, "song.wav"), "rb").read(), "wav", 120, ace)
shutil.rmtree(d, ignore_errors=True)
seq = [c.split(":")[1] for c in got.split(",")]
print(got[:120])
assert seq[:8] == ["C", "Am", "F", "G", "C", "Am", "F", "G"], seq
print("CHORDS OK")
