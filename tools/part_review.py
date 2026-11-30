"""Review sheet for one instrument part of the finished score: every bar's chords, the vocal line and the part's notes,
each note checked against the part's stem, plus the stem's energy that no written note explains. For reading the score
for mistakes (a wrong note against the harmony, a repeat that differs, a line shifted off the beat) and checking each
suspicion against the audio before changing anything.

  .venv-mir/bin/python tools/part_review.py work/<name> <part> [--stem FILE] [A B]

<part> is a part of score/score.json; the stem is the part's single inventory source (sep/sw/<src>.wav) unless --stem
is given; A B limit the bars.

Per bar:
  [chords]            one per beat group
  vocal               slot:pitch/length
  <part>              slot:pitch/length, slots 0-based within the bar. '?' = the stem's energy at the pitch (or its
                      octave), median over the whole written length, is 20-30 dB under the strongest bin; '??' = more
                      than 30 dB under (nothing audible there). The whole length is used, not the attack: a bowed or
                      swelling note is weak at its start.
  unexplained energy  first-last slot:pitch(seconds): strong spectral peaks at a pitch that no written note or its
                      harmonics (octave, twelfth, double octave, ...) explains, 0.24 s or more in the bar. A missed
                      note, another instrument in the same stem, or a neighbour of a strong low note (semitone bins
                      smear below about C3).
The sheet lists; it does not judge. A '?' on a quiet inner voice is common and is not a reason to delete the note.
"""
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "pipeline"))
import evidence  # noqa: E402
import instruments  # noqa: E402
from evidence import LO, NP  # noqa: E402

argv = sys.argv[1:]
stem_file = None
if "--stem" in argv:
    i = argv.index("--stem")
    stem_file = Path(argv[i + 1])
    del argv[i:i + 2]
W, part = Path(argv[0]), argv[1]
D = json.load(open(W / "score/score.json"))
G = json.load(open(W / "score/grid.json"))
S, bars = G["bpb"] * G["div"], np.array(G["bars"])
NB = len(bars) - 1
A, B = (int(argv[2]), int(argv[3])) if len(argv) > 3 else (1, NB)
st = np.concatenate([np.linspace(bars[k], bars[k + 1], S, endpoint=False) for k in range(NB)] + [bars[-1:]])
NAMES = "C C# D D# E F F# G G# A A# B".split()
if part not in D["parts"]:
    sys.exit(f"no part {part!r}; parts: {', '.join(D['parts'])}")
if stem_file is None:
    inv = json.load(open(W / "inventory.json")) if (W / "inventory.json").exists() else None
    ip = [p for p in (instruments.inventory_parts(inv) if inv else []) if p["id"] == part]
    if not ip or len(ip[0]["sources"]) != 1:
        sys.exit("give the part's stem with --stem FILE")
    stem_file = W / f"sep/sw/{ip[0]['sources'][0]['src']}.wav"


def nm(p):
    return f"{NAMES[p % 12]}{p // 12 - 1}"


stem = evidence.Stem(stem_file)
dB, top, t = stem.dB, stem.top, stem.t
N, V = D["parts"][part], D["parts"].get("vocal", [])


def level(s, n, p):
    a, b = np.searchsorted(t, [st[s], st[min(s + n, len(st) - 1)]])
    rows = [r for r in (p - LO, p - LO + 12) if 0 <= r < NP]
    return max(float(np.median(dB[r, a:max(b, a + 2)] - top[a:max(b, a + 2)])) for r in rows) if rows else 0.0


roll = np.zeros_like(dB, bool)
for s, p, n in N:
    if LO <= p < LO + NP:
        a, b = np.searchsorted(t, [st[s], st[min(s + n, len(st) - 1)] + 0.05])
        roll[p - LO, a:max(b, a + 1)] = True
expl = roll.copy()
for up in (12, 19, 24, 28, 31):
    expl[up:] |= roll[:-up]
peak = np.zeros_like(dB, bool)
peak[1:-1] = (dB[1:-1] >= dB[:-2]) & (dB[1:-1] >= dB[2:]) & (dB[1:-1] > top - 12)
peak &= top > top.max() - 40
miss = peak & ~expl
fs = np.searchsorted(st, t, side="right") - 1   # slot of each frame
dt = float(t[1] - t[0])
cpb = len(D["chords"]) // NB
for k in range(A - 1, min(B, NB)):
    print(f"bar {k + 1}  [{' | '.join(c['main'] for c in D['chords'][k * cpb:(k + 1) * cpb])}]")
    v = [f"{s % S}:{nm(p)}/{n}" for s, p, n in V if s // S == k]
    if v:
        print("  vocal  " + " ".join(v))
    q = []
    for s, p, n in sorted(N):
        if s // S == k:
            r = level(s, n, p)
            q.append(f"{s % S}:{nm(p)}/{n}" + ("" if r > -20 else "?" if r > -30 else "??"))
    if q:
        print(f"  {part}  " + " ".join(q))
    m = []
    for r in range(NP):
        fr = np.where(miss[r] & (fs >= k * S) & (fs < (k + 1) * S))[0]
        if len(fr) * dt >= 0.24:
            m.append(f"{fs[fr].min() % S}-{fs[fr].max() % S}:{nm(r + LO)}({len(fr) * dt:.1f}s)")
    if m:
        print("  unexplained energy  " + " ".join(m))
