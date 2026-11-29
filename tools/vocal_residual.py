"""Where the written vocal line and the measured pitch disagree: plateaus the score does not hold.

Usage: .venv-mir/bin/python tools/vocal_residual.py work/<name> [backing]
Lists runs of >= 70 ms where the voice holds a steady pitch (RMVPE, spread < 35 cents) that is more than 60 cents
from the written note sounding then (or where no note is written), and the lead is audible. It decides nothing:
a transcriber reads each spot (scoop, vibrato, real note) with tools/evidence_sheet.py --fine.
"""
import json
import sys
from pathlib import Path

import numpy as np
import soundfile as sf

NAMES = "C C# D D# E F F# G G# A A# B".split()
W = Path(sys.argv[1])
BK = len(sys.argv) > 2
G = json.load(open(W / "score/grid.json"))
S, bars = G["bpb"] * G["div"], np.array(G["bars"])
nb = len(bars) - 1
slot_t = np.concatenate([np.linspace(bars[k], bars[k + 1], S, endpoint=False) for k in range(nb)] + [bars[-1:]])
pc = {n: i for i, n in enumerate(NAMES)}
f0 = np.load(W / f"notes/{'backing' if BK else 'lead'}_f0.npy")
mp = np.where(f0 > 0, 69 + 12 * np.log2(np.maximum(f0, 1e-6) / 440), np.nan)
y, sr = sf.read(str(W / f"sep/{'backing' if BK else 'lead'}.wav"), dtype="float32", always_2d=True)
y = y.mean(1)
lev = np.array([10 * np.log10(np.mean(y[i * sr // 100:(i + 2) * sr // 100] ** 2) + 1e-10) for i in range(len(mp))])
written = np.full(len(mp), np.nan)   # the note sounding at each 10 ms frame
syl = {}
for r in json.load(open(W / f"notes/{'backing' if BK else 'vocal'}_llm.json"))["notes"]:
    a = (r[0] - 1) * S + r[1]
    t0, t1 = slot_t[a], slot_t[min(a + r[2], len(slot_t) - 1)]
    written[int(round(t0 * 100)):int(round(t1 * 100))] = pc[r[3][:-1]] + 12 * (int(r[3][-1]) + 1)
    syl[a] = r[4]
name = lambda m: f"{NAMES[int(round(m)) % 12]}{int(round(m)) // 12 - 1}{round((m - round(m)) * 100):+d}"
wname = lambda m: "rest" if np.isnan(m) else f"{NAMES[int(m) % 12]}{int(m) // 12 - 1}"
out, i = [], 0
while i < len(mp) - 7:
    v = mp[i:i + 7]
    if np.isnan(v).any() or v.max() - v.min() > 0.7 or lev[i] < -40:
        i += 1
        continue
    j = i + 7   # grow the plateau while it stays steady
    while j < len(mp) and not np.isnan(mp[j]) and abs(mp[j] - np.median(mp[i:j])) < 0.35:
        j += 1
    m, wn = np.median(mp[i:j]), written[i:j]
    known = wn[~np.isnan(wn)]
    w = np.median(known) if len(known) * 2 > len(wn) else np.nan
    if np.isnan(w) or abs(m - w) > 0.6:
        s = int(np.searchsorted(slot_t, i / 100 + 1e-6) - 1)
        out.append((i / 100, j / 100, m, w, s))
    i = j
for a, b, m, w, s in out:
    print(f"{a:7.2f}-{b:6.2f} ({(b - a) * 1000:4.0f} ms) {s // S + 1}:{s % S:<2}  sung {name(m):8} written {wname(w):5}")
print(len(out), "spots,", f"{sum(b - a for a, b, *_ in out):.1f} s")
