"""Build SFZ instruments from free solo-violin recordings (soundlib/, not in git).

Usage: .venv-mir/bin/python tools/make_violin_sfz.py iowa     soundlib/iowa.violin/raw/*.aiff -> notes/*.wav + violin.sfz
       .venv-mir/bin/python tools/make_violin_sfz.py vsco     soundlib/vsco2.solo-violin/samples/*.wav -> violin.sfz

iowa: University of Iowa Musical Instrument Samples, violin arco with vibrato, pp/mf/ff, every semitone, recorded
      per string as one file per run of notes (free for any use, https://theremin.music.uiowa.edu/MISviolin.html).
      Each file is cut at its silences into notes, every note's pitch checked against the file name's range; for
      each pitch the highest string that has it is used (the normal fingering: D4 on the open D, not on the G).
vsco: VSCO 2 Community Edition solo violin "Arco Vib" (CC0), every minor third, p and f.
Both: the onset is found and skipped to (offset), short release so that the next note follows like a bow change.
"""
import re
import sys
from pathlib import Path

import librosa
import numpy as np
import soundfile as sf

ROOT = Path(__file__).resolve().parent.parent
LIB = ROOT / "soundlib"
STRINGS = {"sulG": 0, "sulD": 1, "sulA": 2, "sulE": 3}
VEL = {"pp": (1, 55), "mf": (56, 95), "ff": (96, 127), "p": (1, 80), "f": (81, 127)}
HEAD = """// solo violin, built by tools/make_violin_sfz.py from {src}
<global>
ampeg_attack=0.03
ampeg_release=0.25
amp_veltrack=70
<control>
set_cc1=100
<group>
gain_cc1=12
volume=-12
"""


def envelope(x, sr, hop):
    e = np.array([np.sqrt(np.mean(x[i:i + hop] ** 2)) for i in range(0, len(x) - hop, hop)])
    return 20 * np.log10(e + 1e-9)


def segments(x, sr, thr=-60, min_len=0.4):
    hop = int(sr * 0.01)
    on = envelope(x, sr, hop) > thr
    out, start = [], None
    for i, v in enumerate(np.append(on, False)):
        if v and start is None:
            start = i
        elif not v and start is not None:
            if (i - start) * hop / sr >= min_len:
                out.append((start * hop, i * hop))
            start = None
    return out


def iowa():
    base = LIB / "iowa.violin"
    (base / "notes").mkdir(exist_ok=True)
    pick = {}  # (dyn, pitch) -> (string, wav)
    for f in sorted((base / "raw").glob("*.aiff")):
        m = re.match(r"Violin\.arco\.(pp|mf|ff)\.(sul[GDAE])\.([A-G]b?\d)([A-G]b?\d)?\.aiff", f.name)
        dyn, st, lo, hi = m.group(1), m.group(2), m.group(3), m.group(4) or m.group(3)
        lo, hi = librosa.note_to_midi(lo), librosa.note_to_midi(hi)
        x, sr = sf.read(str(f), dtype="float32", always_2d=True)
        x = x.mean(1)
        # cut at silences, then at pitch changes inside a segment (some runs are played without a gap)
        cand = []
        for a, b in segments(x, sr):
            hop = 512
            f0 = librosa.yin(x[a:b], fmin=180, fmax=4200, sr=sr, frame_length=2048, hop_length=hop)
            m_ = np.round(librosa.hz_to_midi(f0)).astype(int)
            k0 = 0
            for k in range(1, len(m_) + 1):
                if k == len(m_) or abs(m_[k] - m_[k0]) > 0 and np.all(m_[k:k + 5] != m_[k0]):
                    ra, rb = a + k0 * hop, a + k * hop
                    if (rb - ra) / sr >= 0.6:
                        cand.append((int(np.median(m_[k0:k])), ra, rb, k0 == 0))
                    k0 = k
        for p, a, b, attack in cand:
            if not lo <= p <= hi:
                continue
            # prefer a note with its own attack, then the higher string, then the longer one
            score = (attack, STRINGS[st], b - a)
            if (dyn, p) in pick and pick[(dyn, p)][2] >= score:
                continue
            a = max(0, a - int(sr * 0.01))
            fade = np.ones(b - a, dtype="float32")
            n = min(len(fade), int(sr * 0.15))
            fade[-n:] = np.linspace(1, 0, n)
            pick[(dyn, p)] = (st, (x[a:b] * fade, sr), score)
    for (dyn, p), (st, (y, sr), _) in pick.items():
        out = base / "notes" / f"{dyn}_{p}_{st}.wav"
        sf.write(str(out), y, sr, subtype="PCM_16")
        pick[(dyn, p)] = (st, out)
    lines = [HEAD.format(src="University of Iowa MIS violin arco (vibrato), pp/mf/ff")]
    for dyn in ("pp", "mf", "ff"):
        ps = sorted(p for d, p in pick if d == dyn)
        for i, p in enumerate(ps):
            lk = p if i == 0 else (ps[i - 1] + p) // 2 + 1
            hk = p if i == len(ps) - 1 else (p + ps[i + 1]) // 2
            if i == 0:
                lk = min(lk, 55)
            lo, hi = VEL[dyn]
            lines.append(f"<region> sample=notes/{pick[(dyn, p)][1].name} pitch_keycenter={p} lokey={lk} hikey={hk} "
                         f"lovel={lo} hivel={hi}")
        print(f"  {dyn}: {len(ps)} notes, {librosa.midi_to_note(ps[0])}-{librosa.midi_to_note(ps[-1])}")
    (base / "violin.sfz").write_text("\n".join(lines) + "\n")
    print("wrote", base / "violin.sfz")


def vsco():
    base = LIB / "vsco2.solo-violin"
    pick = {}
    for f in sorted((base / "samples").glob("*.wav")):
        m = re.match(r"LLVln_ArcoVib_([A-G]#?\d)_(p|f)\.wav", f.name)
        p, dyn = librosa.note_to_midi(m.group(1)), m.group(2)
        x, sr = sf.read(str(f), dtype="float32", always_2d=True)
        seg = segments(x.mean(1), sr)
        off = max(0, seg[0][0] - int(sr * 0.01)) if seg else 0
        pick[(dyn, p)] = (f.name, off)
    lines = [HEAD.format(src="VSCO 2 CE solo violin Arco Vib (CC0), p/f")]
    for dyn in ("p", "f"):
        ps = sorted(p for d, p in pick if d == dyn)
        for i, p in enumerate(ps):
            lk = 55 if i == 0 else (ps[i - 1] + p) // 2 + 1
            hk = 103 if i == len(ps) - 1 else (p + ps[i + 1]) // 2
            lo, hi = VEL[dyn]
            name, off = pick[(dyn, p)]
            lines.append(f"<region> sample=samples/{name} offset={off} pitch_keycenter={p} lokey={lk} hikey={hk} "
                         f"lovel={lo} hivel={hi}")
        print(f"  {dyn}: {len(ps)} notes, {librosa.midi_to_note(ps[0])}-{librosa.midi_to_note(ps[-1])}")
    (base / "violin.sfz").write_text("\n".join(lines) + "\n")
    print("wrote", base / "violin.sfz")


if __name__ == "__main__":
    {"iowa": iowa, "vsco": vsco}[sys.argv[1]]()
