"""Evidence sheet for the vocal line: everything known about each 16th-note slot, side by side, as text.

Usage: .venv-mir/bin/python tools/evidence_sheet.py work/<name> <first bar> <last bar>      bars as printed (1-based)
       .venv-mir/bin/python tools/evidence_sheet.py work/<name> --fine <first bar> <last bar>  the same bars, 20 ms per line
       .venv-mir/bin/python tools/evidence_sheet.py work/<name> --chunks                    vocal passages as bar ranges
  add --backing anywhere: the same for the backing vocals (sep/backing.wav, notes/backing_*); the slot line then also
  shows the lead line already decided (notes/vocal_llm.json) and the lead's level, so the harmony can be read against it

The sheet is what a transcriber (a person or a language model) reads to decide the notes; it decides nothing itself.
One line per slot:
  bar:slot  time   chord   level  f0 in three parts of the slot       note model            lyric
  10:8      16.83  E       -17    D#4+28 D#4+13 D#4+11                >D#4-3 (16.86-17.16)  ろ
    level   loudness of the lead vocal in dB ('bk' appended when the backing vocals are louder than the lead)
    f0      measured pitch (RMVPE) as note name and cents, '.' where the voice has no pitch (rest, breath, consonant, whisper)
    note    '>' = the note model (GAME) starts a note in this slot: its pitch with cents and exact times; '|' = that note goes on
    lyric   the mora the forced alignment puts in this slot, with '?' when the aligner had no acoustic support for it;
            with --backing, 'b:' marks the backing singers' own words (lyrics in brackets, aligned on the backing stem)
"""
import json
import sys
from pathlib import Path

import numpy as np
import soundfile as sf

NAMES = "C C# D D# E F F# G G# A A# B".split()
BK = "--backing" in sys.argv
sys.argv = [a for a in sys.argv if a != "--backing"]
SRC = "backing" if BK else "lead"
W = Path(sys.argv[1])
G = json.load(open(W / "score/grid.json"))
D = json.load(open(W / "score/score.json"))
S, bars = G["bpb"] * G["div"], np.array(G["bars"])
nb = len(bars) - 1
slot_t = np.concatenate([np.linspace(bars[k], bars[k + 1], S, endpoint=False) for k in range(nb)] + [bars[-1:]])
f0 = np.load(W / f"notes/{SRC}_f0.npy")
mp = np.where(f0 > 0, 69 + 12 * np.log2(np.maximum(f0, 1e-6) / 440), np.nan)
game = [l.strip().split(",") for l in open(W / f"notes/{SRC}_game.csv").readlines()[1:]]
game = [(float(a), float(b), p) for a, b, p in game]
al = W / "notes/lyrics_align.json"
morae = [m for m in json.load(open(al))["morae"] if m.get("start") is not None] if al.exists() else []
bal = W / "notes/backing_lyrics_align.json"    # lyrics in brackets, aligned on the backing stem (pipeline/run.py)
if BK and bal.exists():
    morae += [dict(m, kana="b:" + m["kana"]) for m in json.load(open(bal))["morae"] if m.get("start") is not None]
LEAD = {}   # slot -> the lead's decided note starting there, for --backing
if BK and (W / "notes/vocal_llm.json").exists():
    for b, s_, n, p, text, ok in json.load(open(W / "notes/vocal_llm.json"))["notes"]:
        for j in range(n):
            LEAD[(b - 1) * G["bpb"] * G["div"] + s_ + j] = (">" if j == 0 else "|") + p


def level(wav):
    """dB per slot"""
    y, sr = sf.read(str(W / wav), dtype="float32", always_2d=True)
    y = y.mean(1)
    seg = lambda a, b: y[max(int(a * sr), 0):max(int(b * sr), 1)]
    return np.array([10 * np.log10(np.mean(seg(a, b) ** 2) + 1e-10) if len(seg(a, b)) else -100 for a, b in zip(slot_t, slot_t[1:])])


def name(m):
    r = int(round(m))
    return f"{NAMES[r % 12]}{r // 12 - 1}{round((m - r) * 100):+d}"


def slot_of(t):
    """the slot whose start is nearest to t (where the score will put an onset at t)"""
    return int(np.clip(np.rint(np.interp(t, slot_t, np.arange(len(slot_t)))), 0, len(slot_t) - 2))


def sung(k):
    """does bar k (0-based) hold a model note or a mora"""
    a, b = bars[k], bars[k + 1]
    return any(x[0] < b and x[1] > a for x in game) or any(a <= m["start"] < b for m in morae)


def chunks(size=8):
    """vocal passages as (first bar, last bar), 1-based: runs of sung bars (one silent bar may sit inside), cut to size"""
    out, run = [], []
    for k in range(nb + 1):
        if k < nb and (sung(k) or (run and k + 1 < nb and sung(k + 1))):
            run.append(k)
        elif run:
            n = -(-len(run) // size)
            for i in range(n):
                part = run[i * len(run) // n:(i + 1) * len(run) // n]
                out.append((part[0] + 1, part[-1] + 1))
            run = []
    return out


def sheet(first, last):
    lead, back = level("sep/lead.wav"), level("sep/backing.wav") if (W / "sep/backing.wav").exists() else None
    if BK:
        lead, back = back, lead   # 'level' is the backing; 'ld' appended when the lead is louder
    sec = {s["bar"]: s["label"] for s in D["sections"]}
    cell = G["cell"]
    key = D["key"]
    print(f"key {NAMES[key['tonic']]} {key['mode']}; {G['bpb']}/{G['unit']}, {S} slots per bar, slot = {G['period'] / S:.3f} s; "
          f"strong slots: {', '.join(str(x) for x in range(0, S, cell))}")
    for k in range(first - 1, last):
        label = [v for b, v in sorted(sec.items()) if b <= k]
        print(f"--- bar {k + 1}  ({label[-1] if label else ''})")
        for s in range(S):
            i = k * S + s
            a, b = slot_t[i], slot_t[i + 1]
            thirds = []
            for x in range(3):
                v = mp[int(round((a + (b - a) * x / 3) * 100)):int(round((a + (b - a) * (x + 1) / 3) * 100))]
                ok = v[~np.isnan(v)]
                thirds.append(name(np.median(ok)) if len(ok) * 2 >= max(len(v), 1) and len(ok) else ".")
            note = next((f">{p} ({x:.2f}-{y:.2f})" for x, y, p in game if slot_of(x) == i), None) or \
                ("|" if any(x < a + 0.02 and y > a + 0.03 for x, y, _ in game) else "")
            lyr = " ".join(m["kana"] + ("?" if m.get("score_ctc", 1) < 0.1 else "") for m in morae if slot_of(m["start"]) == i)
            ch = D["chords"][i // cell]["main"] if s % cell == 0 else ""
            lv = f"{lead[i]:4.0f}" + (("ld" if BK else "bk") if back is not None and back[i] > lead[i] + 3 and back[i] > -40 else "")
            ld = f" lead {LEAD.get(i, '-'):6}" if BK else ""
            print(f"{k + 1}:{s:<3} {a:7.2f}  {ch:7} {lv:7} {' '.join(thirds):24} {note:26}{ld} {lyr}")


def fine(first, last):
    """20 ms per line for bars first..last: where exactly the pitch moves, settles, and where consonants cut the voice"""
    y, sr = sf.read(str(W / f"sep/{SRC}.wav"), dtype="float32", always_2d=True)
    y = y.mean(1)
    print("time     bar:slot  f0          level  hiss   (hiss = share of energy above 4 kHz: high in s/sh/ts/k/h, low in vowels)")
    for t in np.arange(slot_t[(first - 1) * S], slot_t[last * S] - 1e-6, 0.02):
        i = int(np.searchsorted(slot_t, t + 1e-6) - 1)
        seg = y[max(int(t * sr), 0):int((t + 0.02) * sr)]
        if not len(seg):
            continue
        sp = np.abs(np.fft.rfft(seg * np.hanning(len(seg)))) ** 2
        hiss = sp[int(4000 * len(seg) / sr):].sum() / (sp.sum() + 1e-12)
        m = mp[int(round(t * 100)):int(round(t * 100)) + 2]
        m = m[~np.isnan(m)]
        mark = "  <" if abs(t - slot_t[i]) < 0.01 else ""
        print(f"{t:7.2f}  {i // S + 1}:{i % S:<5} {name(m.mean()) if len(m) else '.':10} {10 * np.log10(np.mean(seg ** 2) + 1e-10):5.0f}  {hiss:4.2f}{mark}")


if sys.argv[2] == "--fine":
    fine(int(sys.argv[3]), int(sys.argv[4]))
elif sys.argv[2] == "--chunks":
    print(json.dumps(chunks()))
else:
    sheet(int(sys.argv[2]), int(sys.argv[3]))
