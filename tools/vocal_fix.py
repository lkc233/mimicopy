"""Targeted repair of the decided lead vocal (notes/vocal_llm.json): find the suspect passages, draw them so a language
model can "see" what was sung, and apply its corrections.

  .venv-mir/bin/python tools/vocal_fix.py work/<name> --suspects [--top N]     passages to look at, worst first (JSON)
  .venv-mir/bin/python tools/vocal_fix.py work/<name> --sheet                  the whole line, bar by bar, to read as music
  .venv-mir/bin/python tools/vocal_fix.py work/<name> --plot A B               draw bars A-B -> vocal_fix/A-B.png
  .venv-mir/bin/python tools/vocal_fix.py work/<name> --notes A B              the decided notes of bars A-B (rows)
  .venv-mir/bin/python tools/vocal_fix.py work/<name> --apply                  vocal_fix/*.json -> notes/vocal_llm.json

Suspects (per 2-bar window, flags counted):
  pitch   the voice holds a steady pitch (RMVPE, spread < 35 cents) for >= 150 ms, >= 80 cents from the written note
  onset   a written note carrying a mora starts more than 1.5 slots from that mora's aligned start (lyrics alignment)
Scoops, vibrato and short glides stay under these limits; what remains is worth a look, not necessarily wrong.

The sheet (--sheet): one line per bar with its section, chords (one per beat group) and the decided notes as
slot:pitch/length'mora (slots 0-based within the bar); the bars already rewritten by a fix file are marked "fixed".
For reading the line as a musician: a phrase that differs from its repeat, a note against the harmony, a rhythm
that breaks the pattern of the lines around it. What is found there goes back to --plot to be checked on the audio.

The plot: x = time with bar and beat lines and slot ticks; y = pitch (MIDI, note names). Grey: the measured pitch
curve (RMVPE, 10 ms); orange bars: the written notes with their mora; blue ticks at the bottom: each mora's aligned
start; the shaded band at the bottom: loudness of the lead stem. A written note that does not sit on the curve, or
starts away from its mora tick or from a rise in loudness, is what to check.

A fix file vocal_fix/A-B.json is {"bars": [A, B], "notes": [[bar, slot, length, "C#4", "mora", certain], ...]}, the
same rows as vocal_llm.json; --apply replaces the notes of bars A-B by them (the old file is kept as
notes/vocal_llm.before_fix.json the first time).
"""
import json
import sys
from pathlib import Path

import numpy as np
import soundfile as sf

W = Path(sys.argv[1])
ROOT = Path(__file__).resolve().parent.parent
NAMES = "C C# D D# E F F# G G# A A# B".split()
PC = {n: i for i, n in enumerate(NAMES)}
G = json.load(open(W / "score/grid.json"))
S, bars = G["bpb"] * G["div"], np.array(G["bars"])
NB = len(bars) - 1
slot_t = np.concatenate([np.linspace(bars[k], bars[k + 1], S, endpoint=False) for k in range(NB)] + [bars[-1:]])
LLM = W / "notes/vocal_llm.json"
OUT = W / "vocal_fix"


def midi(name):
    return 12 * (int(name[-1]) + 1) + PC[name[:-1]]


def notes():
    """decided notes as (start s, end s, midi, mora, row)"""
    out = []
    for r in json.load(open(LLM))["notes"]:
        a = (r[0] - 1) * S + r[1]
        out.append((slot_t[a], slot_t[min(a + r[2], len(slot_t) - 1)], midi(r[3]), r[4], r))
    return out


def f0_curve():
    f0 = np.load(W / "notes/lead_f0.npy")   # RMVPE, one value per 10 ms
    return np.arange(len(f0)) * 0.01, np.where(f0 > 0, 69 + 12 * np.log2(np.maximum(f0, 1e-6) / 440), np.nan)


def morae():
    return [(m["start"], m["kana"]) for m in json.load(open(W / "notes/lyrics_align.json"))["morae"] if m.get("start") is not None]


def bar_of(t):
    return int(np.searchsorted(bars, t, side="right"))   # 1-based


def suspects(top):
    t, mp = f0_curve()
    N = notes()
    flags = {}
    # pitch: steady plateaus far from the written note
    written = np.full(len(t), np.nan)
    for a, b, p, _, _ in N:
        written[(t >= a) & (t < b)] = p
    i = 0
    while i < len(t):
        if np.isnan(mp[i]):
            i += 1
            continue
        j = i
        while j + 1 < len(t) and not np.isnan(mp[j + 1]) and abs(mp[j + 1] - np.nanmedian(mp[i:j + 1])) < 0.35:
            j += 1
        if (j - i + 1) * 0.01 >= 0.15:
            med = np.nanmedian(mp[i:j + 1])
            w = np.nanmedian(written[i:j + 1]) if not np.all(np.isnan(written[i:j + 1])) else np.nan
            if np.isnan(w) or abs(med - w) >= 0.8:
                k = (bar_of(t[i]) + 1) // 2
                flags.setdefault(k, []).append(f"pitch {t[i]:.2f}s sung {med:.1f} written {'rest' if np.isnan(w) else w}")
        i = j + 1
    # onset: a note with a mora starting away from that mora's aligned start
    slot = (slot_t[1] - slot_t[0])
    M = morae()
    for a, _, _, mora, _ in N:
        if not mora:
            continue
        near = [s for s, k in M if k == mora[:1] and abs(s - a) < 1.0]
        if near:
            d = min(near, key=lambda s: abs(s - a)) - a
            if abs(d) > 1.5 * slot:
                k = (bar_of(a) + 1) // 2
                flags.setdefault(k, []).append(f"onset {a:.2f}s mora {mora} aligned {d * 1000:+.0f} ms")
    ranked = sorted(flags.items(), key=lambda kv: -len(kv[1]))[:top]
    print(json.dumps([[2 * k - 1, min(2 * k, NB), len(v), v[:6]] for k, v in sorted(ranked)], ensure_ascii=False))


def plot(a, b):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib import font_manager
    fp = ROOT / "fonts/NotoSansJP-Regular.otf"
    if fp.exists():
        font_manager.fontManager.addfont(str(fp))
        plt.rcParams["font.family"] = font_manager.FontProperties(fname=str(fp)).get_name()
    t0, t1 = bars[a - 1], bars[min(b, NB)]
    t, mp = f0_curve()
    sel = (t >= t0) & (t <= t1)
    N = [n for n in notes() if n[1] > t0 and n[0] < t1]
    ps = [p for *_, p, _, _ in [(n[0], n[1], n[2], n[3], n[4]) for n in N]] + list(mp[sel][~np.isnan(mp[sel])])
    lo, hi = (int(min(ps)) - 2, int(max(ps)) + 3) if ps else (55, 80)
    fig, ax = plt.subplots(figsize=(4.5 * (b - a + 1), 6), dpi=110)
    for k in range(a - 1, min(b, NB) + 1):
        ax.axvline(bars[k], color="black", lw=1.2)
        if k < min(b, NB):
            ax.text(bars[k], hi + 0.3, f"bar {k + 1}", fontsize=9)
            for s in range(1, S):
                tt = slot_t[k * S + s]
                ax.axvline(tt, color="#bbb" if s % G["cell"] == 0 else "#eee", lw=0.6 if s % G["cell"] == 0 else 0.4)
    for p in range(lo, hi + 1):
        ax.axhline(p, color="#f3f3f3" if NAMES[p % 12].endswith("#") else "#e4e4e4", lw=0.5, zorder=0)
    ax.plot(t[sel], mp[sel], color="#555", lw=1.2, label="sung pitch (RMVPE)")
    for s, e, p, mora, _ in N:
        ax.add_patch(plt.Rectangle((s, p - 0.4), e - s, 0.8, color="#ff8c2a", alpha=0.55, lw=0))
        ax.text(s, p + 0.45, f"{NAMES[p % 12]}{p // 12 - 1} {mora}", fontsize=8, color="#b34a00")
    for s, k in morae():
        if t0 <= s <= t1:
            ax.plot([s, s], [lo, lo + 0.8], color="#2a6fff", lw=1.2)
            ax.text(s, lo + 0.9, k, fontsize=8, color="#2a6fff")
    y, sr = sf.read(str(W / "sep/lead.wav"), dtype="float32", always_2d=True)
    y = y.mean(1)[int(t0 * sr):int(t1 * sr)]
    hop = int(0.01 * sr)
    rms = np.array([np.sqrt((y[i:i + hop] ** 2).mean()) for i in range(0, max(len(y) - hop, 1), hop)])
    db = 20 * np.log10(rms + 1e-6)
    env = np.clip((db + 50) / 50, 0, 1) * 2.5
    ax.fill_between(t0 + np.arange(len(env)) * 0.01, lo - 3, lo - 3 + env, color="#9ec5ff", alpha=0.6, label="loudness")
    ax.set_xlim(t0, t1)
    ax.set_ylim(lo - 3, hi + 1)
    ax.set_yticks(range(lo, hi + 1))
    ax.set_yticklabels([f"{NAMES[p % 12]}{p // 12 - 1}" for p in range(lo, hi + 1)], fontsize=7)
    ax.set_xlabel("seconds")
    ax.legend(loc="upper right", fontsize=8)
    OUT.mkdir(exist_ok=True)
    f = OUT / f"{a:03d}-{b:03d}.png"
    fig.tight_layout()
    fig.savefig(f)
    print(f)


def show_notes(a, b):
    for r in json.load(open(LLM))["notes"]:
        if a <= r[0] <= b:
            print(json.dumps(r, ensure_ascii=False))


def apply():
    d = json.load(open(LLM))
    keep = W / "notes/vocal_llm.before_fix.json"
    if not keep.exists():
        keep.write_text(json.dumps(d, ensure_ascii=False))
    n = 0
    for f in sorted(OUT.glob("*.json"), key=lambda f: f.stat().st_mtime):   # a later fix of the same bars wins
        fx = json.load(open(f))
        a, b = fx["bars"]
        d["notes"] = [r for r in d["notes"] if not a <= r[0] <= b] + [list(r) for r in fx["notes"]]
        n += 1
    d["notes"].sort(key=lambda r: (r[0], r[1]))
    d.setdefault("fixes", []).extend(sorted(p.name for p in OUT.glob("*.json")))
    LLM.write_text(json.dumps(d, ensure_ascii=False))
    print(f"applied {n} fix files -> {LLM} ({len(d['notes'])} notes)")


def sheet():
    D = json.load(open(W / "score/score.json"))
    cpb = len(D["chords"]) // NB
    sec = {x["bar"]: x["label"] for x in D["sections"]}
    fixed = set()
    for f in OUT.glob("*.json"):
        a, b = json.load(open(f))["bars"]
        fixed.update(range(a, b + 1))
    rows = {}
    for r in json.load(open(LLM))["notes"]:
        rows.setdefault(r[0], []).append(f"{r[1]}:{r[3]}/{r[2]}'{r[4]}")
    print(f"# {S} slots per bar, {G['cell']} per beat; note = slot:pitch/length'mora")
    for k in range(NB):
        if k in sec:
            print(f"== {sec[k]} ==")
        ch = " | ".join(c["main"] for c in D["chords"][k * cpb:(k + 1) * cpb])
        print(f"bar {k + 1}{' fixed' if k + 1 in fixed else ''}  [{ch}]  " + " ".join(rows.get(k + 1, [])))


if "--sheet" in sys.argv:
    sheet()
elif "--suspects" in sys.argv:
    suspects(int(sys.argv[sys.argv.index("--top") + 1]) if "--top" in sys.argv else 10)
elif "--plot" in sys.argv:
    i = sys.argv.index("--plot")
    plot(int(sys.argv[i + 1]), int(sys.argv[i + 2]))
elif "--notes" in sys.argv:
    i = sys.argv.index("--notes")
    show_notes(int(sys.argv[i + 1]), int(sys.argv[i + 2]))
elif "--apply" in sys.argv:
    apply()
