"""Review sheet for one instrument part of the finished score: every bar's chords, the vocal line and the part's notes,
each note checked against the part's stem, plus the stem's energy that no written note explains. For reading the score
for mistakes (a wrong note against the harmony, a repeat that differs, a line shifted off the beat) and checking each
suspicion against the audio before changing anything.

  .venv-mir/bin/python tools/part_review.py work/<name> <part> [--stem FILE] [A B]         the sheet
  .venv-mir/bin/python tools/part_review.py work/<name> <part> --probe BAR PITCH [PITCH...]  look closer at one bar
  .venv-mir/bin/python tools/part_review.py work/<name> <part> --apply                       part_fix/<part>/*.json -> notes/<part>_fix.json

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
--probe BAR C#3 E4 ...: for each pitch, the stem's energy in every slot of the bar and of the bar before and after, in
dB under the strongest bin of that moment (0 = the strongest; -20 and lower = not audible as a note), and where its
energy rises most ("rise" = slot, with the size of the rise in dB). Give the written pitch and the candidates
(a semitone either side, the octave) to see which one the stem holds and from when.

A fix file part_fix/<part>/AAA-BBB.json, written by a reviewer for bars A-B:
  {"bars": [A, B], "edits": [["del", bar, slot, "C3"], ["add", bar, slot, length, "B2"], ...],
   "why": ["one line per change: what was wrong and the evidence"], "open": ["suspicions the audio did not settle"]}
A wrong pitch or a wrong position is a "del" and an "add". --apply collects every fix file into notes/<part>_fix.json,
which pipeline/score.py applies to the part each time it builds the score.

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
if "--apply" in argv:
    files = sorted((W / "part_fix" / part).glob("*.json"))
    edits = [e for f in files for e in json.load(open(f)).get("edits", [])]
    for e in edits:
        if e[0] not in ("del", "add") or len(e) != (4 if e[0] == "del" else 5):
            sys.exit(f"bad edit {e}")
    (W / "notes" / f"{part}_fix.json").write_text(json.dumps(dict(edits=edits, files=[f.name for f in files]), ensure_ascii=False))
    print(f"{len(edits)} edits from {len(files)} fix files -> notes/{part}_fix.json; now run pipeline/score.py")
    sys.exit()
probe = None
if "--probe" in argv:
    i = argv.index("--probe")
    probe = (int(argv[i + 1]), argv[i + 2:])
    del argv[i:]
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


if probe:
    k, names = probe[0] - 1, probe[1]
    PC = {n: i for i, n in enumerate(NAMES)}
    cols = [(b, x) for b in range(max(k - 1, 0), min(k + 2, NB)) for x in range(S)]
    print("slot      " + "".join((f"|b{b + 1}".ljust(4) if x == 0 else f"{x:4d}") for b, x in cols))
    for name in names:
        p = PC[name[:-1]] + 12 * (int(name[-1]) + 1)
        if not LO <= p < LO + NP:
            continue
        row, best = [], (0.0, None)
        for b, x in cols:
            a, z = np.searchsorted(t, [st[b * S + x], st[b * S + x + 1]])
            z = max(z, a + 1)
            row.append(float(np.median(dB[p - LO, a:z] - top[a:z])))
        for i in range(1, len(row)):
            if row[i] - row[i - 1] > best[0] and row[i] > -20:
                best = (row[i] - row[i - 1], cols[i])
        print(f"{name:9} " + "".join(f"{max(int(round(v)), -99):4d}" for v in row)
              + (f"   rise: bar {best[1][0] + 1} slot {best[1][1]} (+{best[0]:.0f} dB)" if best[1] else ""))
    sys.exit()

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
