"""Listening files for an instrumentation inventory: short clips that let a person hear whether each track is the
instrument the inventory names, where it plays and where it does not, and what the stems hold that no track claims
(docs/INVENTORY.md section 7).

Usage: .venv-mir/bin/python tools/inv_listen.py work/<name> [--max-clips 60] [--inventory PATH] [--measure PATH]
         [--out DIR]
  --inventory  default work/<name>/inventory.json;  --measure  default work/<name>/inventory/measure.json
  --out        where the files go (default work/<name>/inventory)
Reads the sources of pipeline/instruments.py sources() (mix, stems, stem channels) and the bar grid of measure.json.
Writes:
  listen.mp3   44.1 kHz stereo 192 kbps. Clips of at most 8 s, each with 20 ms fades and levelled to -20 dBFS RMS
               (the gain is listed), separated by a 0.25 s 880 Hz beep and 0.4 s of silence. A single channel (other.L)
               plays in both ears. In this order:
                 Q<n>    one per track with a listen question, in track order: the track's loudest 8 s in its main source
                 C<n>    per track: loudest (the loudest 8 s of its main source inside its bars), entry (2 s before to
                         6 s after the first bar of each of its ranges), absent (the loudest bar of the same source
                         outside its bars: the track should not be heard there);
                         then per stereo stem in "sources": for each split_by_bars kind its loudest bar as L, R and LR,
                         4 s each
  residual_<stem>.mp3   every SW stem but vocals with what no track or residue entry claims: per bar the claimed
               channels muted (an LR claim mutes the whole stem; one channel left plays in both ears); bars with
               nothing left, or with what is left at bar peak_db <= -40, are cut; the runs left are joined with a
               beep between them. No file when nothing is left. Not levelled.
  listen.txt   "# listen.mp3 <mm:ss>, <n> clips; ..." then one line per clip:
                 <Q1|C1..>  <mm:ss>-<mm:ss>  <track id|stem>  <question|loudest|entry|absent|L|R|LR>  <src>[.<ch>]
                 b<a>-<b>  song <t0>-<t1>s  gain <g> dB  [<listen text>]
               (the first times are in listen.mp3, "song" times are in the original), then per residual its runs:
                 b<a>-<b> <channels left>  <mm:ss in residual_<stem>.mp3>
Last printed line: "listen: <dir>/listen.mp3 <mm:ss>, <n> clips (<q> questions); residual: <stem> <runs> runs, ...".
It decides nothing.
"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
import soundfile as sf

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "pipeline"))
import instruments as I  # noqa: E402
from exe import FFMPEG  # noqa: E402

SR = 44100
CLIP_S = 8.0        # longest clip
SPLIT_S = 4.0       # L / R / LR clip of a split kind; also the longest "absent" clip
ENTRY_PRE, ENTRY_POST = 2.0, 6.0
FADE_S = 0.02
TARGET_DB = -20.0   # clip RMS level
MAX_GAIN_DB = 40.0  # do not lift near-silence into noise
BEEP_S, BEEP_HZ, BEEP_AMP, GAP_S = 0.25, 880.0, 0.1, 0.4
LEFT_DB = -40       # residual: a bar whose remaining channels peak at or below this is cut
STEMS = ("vocals", "drums", "bass", "guitar", "piano", "other")

argv = sys.argv[1:]


def opt(name, default=None):
    if name in argv:
        i = argv.index(name)
        v = argv[i + 1]
        del argv[i:i + 2]
        return v
    return default


MAXC = int(opt("--max-clips", 60))
INVF, MEASF, OUTD = opt("--inventory"), opt("--measure"), opt("--out")
W = Path(argv[0]).resolve()
INV = json.load(open(INVF or W / "inventory.json"))
M = json.load(open(MEASF or W / "inventory/measure.json"))
OUT = Path(OUTD).resolve() if OUTD else W / "inventory"
OUT.mkdir(parents=True, exist_ok=True)
bars = np.maximum(np.array(M["grid"]["bars"], float), 0.0)
nb = len(bars) - 1
SRC = {s["id"]: s for s in I.sources(W)}
_audio = {}


def audio(sid):
    """(samples, channels) at SR of a source; a .L / .R source is that channel of its stem (stereo files are kept)"""
    if sid not in _audio:
        s = SRC[sid]
        x, sr = sf.read(str(s["file"]), always_2d=True, dtype="float32")
        if s.get("ch") in ("L", "R"):
            x = x[:, [0 if s["ch"] == "L" else -1]]
        if sr != SR:
            import librosa
            x = librosa.resample(x.T, orig_sr=sr, target_sr=SR).T
        _audio[sid] = np.ascontiguousarray(x)
    return _audio[sid]


def seg(sid, t0, t1):
    x = audio(sid)[int(t0 * SR):int(t1 * SR)]
    return np.repeat(x, 2, axis=1) if x.shape[1] == 1 else x[:, :2]


def fade(x):
    n = min(int(FADE_S * SR), len(x) // 2)
    if n:
        r = np.linspace(0, 1, n, dtype=np.float32)[:, None]
        x[:n] *= r
        x[-n:] *= r[::-1]
    return x


def level(x):
    rms = float(np.sqrt(np.mean(x ** 2))) if len(x) else 0.0
    g = min(TARGET_DB - 20 * np.log10(rms), MAX_GAIN_DB) if rms > 0 else 0.0
    pk = float(np.abs(x).max()) if len(x) else 0.0
    if pk > 0:
        g = min(g, 20 * np.log10(0.99 / pk))
    return x * np.float32(10 ** (g / 20)), round(g, 1)


def beep():
    t = np.arange(int(BEEP_S * SR)) / SR
    b = fade((BEEP_AMP * np.sin(2 * np.pi * BEEP_HZ * t)).astype(np.float32)[:, None])
    return np.concatenate([np.repeat(b, 2, axis=1), np.zeros((int(GAP_S * SR), 2), np.float32)])


def mmss(t):
    return f"{int(t // 60):02d}:{int(t % 60):02d}"


def rset(r):
    return I.ranges_to_set(r) if r else set()


def bar_of(t):
    return int(np.clip(np.searchsorted(bars, t, side="right"), 1, nb))


def dbs(sid):
    """per bar power (linear, re the mix) of a source; 0 where unknown"""
    rec = M["bars"].get(sid) or []
    return np.array([10 ** (r["db"] / 10) if r and r.get("db") is not None else 0.0 for r in rec] + [0.0] * (nb - len(rec)))


def main_sid(t):
    c = next((c for c in t["sources"] if c.get("share", "main") == "main"), t["sources"][0])
    sid = c["src"] if c["ch"] == "LR" else f"{c['src']}.{c['ch']}"
    return (sid if sid in SRC else c["src"]), rset(c["bars"]) or rset(t["bars"])


def loudest(sid, allowed, maxlen):
    """(t0, t1) of the window of consecutive allowed bars, at most maxlen s, with the highest mean power"""
    p, best = dbs(sid), None
    for k in sorted(allowed):
        e, tot = k, 0.0
        while e in allowed and bars[e] - bars[k - 1] <= maxlen:
            e += 1
        e = max(e, k + 1)   # at least the bar itself (cut to maxlen)
        dur = bars[e - 1] - bars[k - 1]
        tot = float(np.sum(p[k - 1:e - 1] * np.diff(bars[k - 1:e]))) / max(dur, 1e-9)
        if best is None or tot > best[0]:
            best = (tot, bars[k - 1], min(bars[e - 1], bars[k - 1] + maxlen))
    return best[1:] if best else None


clips = []   # (label, who, kind, sid, t0, t1, text)
TR = INV.get("tracks", [])
for t in TR:
    if (t.get("listen") or "").strip():
        sid, allowed = main_sid(t)
        if w := loudest(sid, allowed, CLIP_S):
            clips.append(("Q", t["id"], "question", sid, *w, t["listen"]))
for t in TR:
    sid, allowed = main_sid(t)
    if w := loudest(sid, allowed, CLIP_S):
        clips.append(("C", t["id"], "loudest", sid, *w, ""))
    for a, _ in t["bars"]:
        clips.append(("C", t["id"], "entry", sid, max(0.0, bars[a - 1] - ENTRY_PRE), bars[a - 1] + ENTRY_POST, ""))
    out = set(range(1, nb + 1)) - rset(t["bars"])
    if out:
        p = dbs(sid)
        k = max(out, key=lambda k: p[k - 1])
        lo = hi = k   # grow by quieter-or-not neighbours outside the track's bars up to SPLIT_S
        while True:
            cand = [j for j in (lo - 1, hi + 1) if j in out and bars[max(hi, j)] - bars[min(lo, j) - 1] <= SPLIT_S]
            if not cand:
                break
            j = max(cand, key=lambda j: p[j - 1])
            lo, hi = min(lo, j), max(hi, j)
        clips.append(("C", t["id"], "absent", sid, bars[lo - 1], min(bars[hi], bars[lo - 1] + CLIP_S), ""))
for stem, v in INV.get("sources", {}).items():
    if f"{stem}.L" not in SRC:
        continue
    for kind, r in v.get("split_by_bars", {}).items():
        bs = rset(r)
        if not bs:
            continue
        k = max(bs, key=lambda k: dbs(stem)[k - 1])
        mid = (bars[k - 1] + bars[k]) / 2
        t0 = max(0.0, mid - SPLIT_S / 2)
        for ch, sid in (("L", f"{stem}.L"), ("R", f"{stem}.R"), ("LR", stem)):
            clips.append(("C", stem, ch, sid, t0, t0 + SPLIT_S, kind))
dropped = max(0, len(clips) - MAXC)
clips = clips[:MAXC]

# ---- listen.mp3 ----
B = beep()
buf, lines, pos, nq, nc = [], [], 0.0, 0, 0
for lab, who, kind, sid, t0, t1, text in clips:
    t1 = min(t1, t0 + CLIP_S)
    x, g = level(fade(seg(sid, t0, t1).copy()))
    if lab == "Q":
        nq += 1
        name = f"Q{nq}"
    else:
        nc += 1
        name = f"C{nc}"
    d = len(x) / SR
    b0, b1 = bar_of(t0), bar_of(max(t0, t1 - 1e-3))
    lines.append(f"{name}  {mmss(pos)}-{mmss(pos + d)}  {who}  {kind}  {sid}  b{b0}-{b1}  song {t0:.1f}-{t0 + d:.1f}s  "
                 f"gain {g:+.1f} dB" + (f"  {text}" if text else ""))
    buf += [x, B]
    pos += d + len(B) / SR


def mp3(x, path):
    with tempfile.NamedTemporaryFile(suffix=".wav", dir=OUT) as f:
        sf.write(f.name, x, SR, subtype="PCM_16")
        subprocess.run([FFMPEG, "-y", "-loglevel", "error", "-i", f.name, "-ar", str(SR), "-ac", "2", "-b:a", "192k",
                        str(path)], check=True)


if buf:
    mp3(np.concatenate(buf), OUT / "listen.mp3")
head = [f"# listen.mp3 {mmss(pos)}, {len(clips)} clips; beep between clips; a single channel plays in both ears"]
if dropped:
    head.append(f"# {dropped} clips left out (--max-clips {MAXC})")

# ---- residuals ----
CL = [(c["src"], c["ch"], rset(c["bars"])) for t in TR for c in t["sources"]]
CL += [(r["src"], r["ch"], rset(r["bars"])) for r in INV.get("residue", [])]
res, summ = [], []
for stem in STEMS:
    if stem == "vocals" or stem not in SRC:
        continue
    stereo = f"{stem}.L" in SRC
    runs = []   # (a, b, left) consecutive bars with the same channels left
    for k in range(1, nb + 1):
        cl = set()
        for s, ch, bs in CL:
            if s == stem and k in bs:
                cl |= {"L", "R"} if ch == "LR" or not stereo else {ch}
        left = tuple(c for c in ("L", "R") if c not in cl) if stereo else (() if cl else ("LR",))
        if left == ("L", "R"):
            left = ("LR",)
        if not left:
            continue
        sid = stem if left == ("LR",) else f"{stem}.{left[0]}"
        r = (M["bars"].get(sid) or [None] * nb)[k - 1]
        if not r or r.get("peak_db") is None or r["peak_db"] <= LEFT_DB:
            continue
        if runs and runs[-1][1] == k - 1 and runs[-1][2] == left:
            runs[-1][1] = k
        else:
            runs.append([k, k, left])
    if not runs:
        res.append(f"residual_{stem}: nothing left")
        summ.append(f"{stem} nothing left")
        (OUT / f"residual_{stem}.mp3").unlink(missing_ok=True)
        continue
    parts, rp, rl = [], 0.0, [f"residual_{stem}.mp3:"]
    for a, b, left in runs:
        sid = stem if left == ("LR",) else f"{stem}.{left[0]}"
        x = fade(seg(sid, bars[a - 1], bars[b]).copy())
        rl.append(f"  b{a}-{b} {'+'.join(left)}  {mmss(rp)}")
        parts += [x, B]
        rp += (len(x) + len(B)) / SR
    mp3(np.concatenate(parts), OUT / f"residual_{stem}.mp3")
    rl[0] = f"residual_{stem}.mp3 {mmss(rp)}, {len(runs)} runs:"
    res += rl
    summ.append(f"{stem} {len(runs)} runs")
(OUT / "listen.txt").write_text("\n".join(head + lines + [""] + res) + "\n")
print(f"wrote {OUT / 'listen.txt'}")
print(f"listen: {OUT / 'listen.mp3'} {mmss(pos)}, {len(clips)} clips ({nq} questions); residual: {', '.join(summ)}")
