"""Evidence sheet for an instrument part (bass, guitar, ...): every run of the note model and the stem's own
spectrum, side by side per slot, as text. A transcriber (a language model) reads it to decide the notes.

Usage: .venv-mir/bin/python tools/inst_sheet.py work/<name> <part> <first bar> <last bar>   one line per slot
       .venv-mir/bin/python tools/inst_sheet.py work/<name> <part> --chunks                  passages of the part as bar ranges
       .venv-mir/bin/python tools/inst_sheet.py work/<name> --form                           one line per bar: what each bar
                                                                                              resembles (to map the repeats)
<part> is a part name of score/score.json other than vocal/drums (bass, guitar, piano, ...). A stem whose two channels
hold different instruments (pipeline/run.py multi_lr) gives the parts <part>_L and <part>_R: their S run and their stem
are that channel alone, while M and I (runs on the whole mix) hold both instruments.

One line per slot:
  12:6   20.23  B      notes B2/2 MIS  F#3/1 S    stem B2=0+ F#3=-9 B3=-11h   voc D#4 bk B3   K
    notes   pitches whose onset falls in this slot (+-1 slot between runs), length in slots, and which runs found them:
            M = the whole mix, I = the instrumental (vocals removed), S = the part's own stem. MIS = all three agree.
            For a part split by channel (guitar_L ...) a number follows: dB of that pitch in this channel against the
            other channel (-9 = 9 dB weaker here: most likely the other instrument, heard through the M and I runs).
    stem    the strongest semitone peaks of the part's stem (sep/sw/<stem>.wav) in the first half of the slot, in dB below
            the slot's strongest peak; '+' = the pitch got >= 4 dB louder than in the slot before (a new attack);
            'h' = it sits an octave, a twelfth or two octaves above a stronger peak (likely a harmonic of it)
    voc     the lead vocal (and 'bk' backing vocal) note sounding: a note of the part on that pitch may be vocal leak
    K S     kick / snare hit in this slot (drum bleed into the bass stem makes short low notes on kicks)
It decides nothing.
"""
import collections
import json
import sys
from pathlib import Path

import numpy as np
import pretty_midi

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "pipeline"))
from evidence import LO, NP, Stem  # noqa: E402
import instruments  # noqa: E402

NAMES = "C C# D D# E F F# G G# A A# B".split()
MIN_DUR = 0.05
W = Path(sys.argv[1]).resolve()
D = json.load(open(W / "score/score.json"))
G = D["grid"]
S, bars = G["bpb"] * G["div"], np.array(G["bars"])
nb = len(bars) - 1
slot_t = np.concatenate([np.linspace(bars[k], bars[k + 1], S, endpoint=False) for k in range(nb)] + [bars[-1:]])
IDX = np.arange(len(slot_t))
_inv = instruments.usable_inventory(W)[0]
INV_PARTS = {ip["id"]: ip for ip in (instruments.inventory_parts(_inv) if _inv else [])}   # parts named by the inventory


def pname(p):
    return f"{NAMES[p % 12]}{p // 12 - 1}"


def family(inst):   # as pipeline/score.py
    if inst.is_drum:
        return "drums"
    name = (inst.name or pretty_midi.program_to_instrument_name(inst.program)).lower()
    for key, fam in (("bass", "bass"), ("guitar", "guitar"), ("piano", "piano"), ("voice", "vocal"), ("sing", "vocal"), ("choir", "vocal")):
        if key in name:
            return fam
    return name.replace(" ", "_")


def base(part):
    """guitar_L -> guitar: a part split by stereo channel (pipeline/run.py multi_lr) belongs to its instrument family"""
    return part[:-2] if part[-2:] in ("_L", "_R") else part


def stem_name(part):
    if part in INV_PARTS:   # an inventory part: the stem (and channel) of its track's first source
        c = INV_PARTS[part]["sources"][0]
        return c["src"] + (f"_{c['ch']}" if c.get("ch") in ("L", "R") else "")
    b = base(part)
    s = b if b in ("guitar", "bass", "piano") else "other"
    return s + part[len(b):]


NAMED = ("guitar", "bass", "piano", "vocal", "drums")   # families with a stem or a part of their own


def wants(part):
    """Which instrument families of a note-model run belong to this part. The model never labels anything 'other':
    the 'other' stem's parts (pipeline/score.py) are other, other_L / other_R (every family without a stem of its
    own) or other_<family>_L / _R (one family); any other name is a family itself (guitar, bass, organ ...)."""
    b = base(part)
    if b == "other":
        return lambda fam: fam not in NAMED
    if b.startswith("other_"):
        return lambda fam: fam == b[len("other_"):]
    return lambda fam: fam == b


def runs(part):
    """{'M'|'I'|'S': [(slot, pitch, length)]} of the note model's runs that have this part"""
    nd, out = W / "notes", {}
    if part in INV_PARTS:   # its track's runs on its own sources, in its pitch range (instruments.part_notes)
        notes = [n for n in instruments.part_notes(W, INV_PARTS[part], bars) if n[1] - n[0] >= MIN_DUR]
        if notes:
            on = np.rint(np.interp([n[0] for n in notes], slot_t, IDX)).astype(int)
            off = np.rint(np.interp([n[1] for n in notes], slot_t, IDX)).astype(int)
            out["S"] = sorted({(int(a), p, max(1, int(z - a))) for (_, _, p), a, z in zip(notes, on, off)})
        return out
    b, ok = base(part), wants(part)
    for tag, f, only in (("M", "mix_muscriptor.mid", None), ("I", "inst_muscriptor.mid", None),
                         ("S", f"stem_{stem_name(part)}_muscriptor.mid", b if b in ("guitar", "bass", "piano") else None)):
        if not (nd / f).exists():
            continue
        notes = [(n.start, n.end, n.pitch) for i in pretty_midi.PrettyMIDI(str(nd / f)).instruments
                 if not i.is_drum and (only == b if only else ok(family(i))) for n in i.notes if n.end - n.start >= MIN_DUR]
        if part == "piano" and tag != "S" and (nd / "piano_transkun.mid").exists():
            continue
        if not notes:
            continue
        on = np.rint(np.interp([n[0] for n in notes], slot_t, IDX)).astype(int)
        off = np.rint(np.interp([n[1] for n in notes], slot_t, IDX)).astype(int)
        out[tag] = sorted({(int(a), p, max(1, int(z - a))) for (_, _, p), a, z in zip(notes, on, off)})
    return out


def candidates(R):
    """slot -> [(pitch, length, 'MIS')]: the runs' notes merged when the same pitch starts within one slot"""
    seen = {}   # (slot, pitch) -> [length, tags]
    for tag in "MIS":
        for a, p, d in R.get(tag, []):
            hit = next(((a + e, p) for e in (0, -1, 1) if (a + e, p) in seen), None)
            if hit:
                seen[hit][0] = max(seen[hit][0], d)
                seen[hit][1] += tag if tag not in seen[hit][1] else ""
            else:
                seen[(a, p)] = [d, tag]
    by = collections.defaultdict(list)
    for (a, p), (d, t) in seen.items():
        by[a].append((p, d, t))
    return by


def sounding(part, i):
    return [p for a, p, d in D["parts"].get(part, []) if a <= i < a + d]


def peaks(st, i):
    """the stem's strongest semitone peaks in the first half of slot i: [(pitch, dB below slot max, attack, harmonic)]"""
    a, b = np.searchsorted(st.t, [slot_t[i], (slot_t[i] + slot_t[i + 1]) / 2])
    b = max(b, a + 1)
    v = st.dB[:, a:b].mean(1)
    pa, pb = np.searchsorted(st.t, [slot_t[i - 1], (slot_t[i - 1] + slot_t[i]) / 2]) if i else (a, b)
    prev = st.dB[:, pa:max(pb, pa + 1)].mean(1)
    top = v.max()
    if top - st.top.max() < -45:
        return []
    pk = [r for r in range(NP) if v[r] > top - 18 and (r == 0 or v[r] >= v[r - 1]) and (r == NP - 1 or v[r] >= v[r + 1])]
    pk = sorted(pk, key=lambda r: -v[r])[:6]
    out = []
    for r in pk:
        harm = any(r - up in pk and v[r - up] > v[r] for up in (12, 19, 24))
        out.append((LO + r, v[r] - top, v[r] - prev[r] >= 4, harm))
    return sorted(out)


class Leak:
    """Is a note of the part on the vocal's pitch the instrument, or vocal leak in its stem? Compares the energy at that
    pitch (fundamental and 2nd harmonic, +-3%) in the part's stem and in the lead vocal stem over the note:
    leak is much weaker than the voice there (separation leaves -10 to -30 dB) and rises and falls with it."""
    def __init__(self, part):
        import librosa
        self.lr, self.sr, self.hop = librosa, 22050, 220
        sp = lambda f: np.abs(librosa.stft(librosa.load(str(f), sr=self.sr, mono=True)[0], n_fft=4096, hop_length=self.hop)) ** 2
        self.P, self.L = sp(W / f"sep/sw/{stem_name(part)}.wav"), sp(W / "sep/lead.wav")
        self.fr = librosa.fft_frequencies(sr=self.sr, n_fft=4096)

    def __call__(self, i, p, n):
        """-> (part stem minus lead stem in dB at that pitch, correlation of their envelopes)"""
        a = int(slot_t[i] * self.sr / self.hop)
        b = max(a + 3, int(slot_t[min(i + max(n, 2), len(slot_t) - 1)] * self.sr / self.hop))
        f = self.lr.midi_to_hz(p)
        m = ((self.fr > f * .97) & (self.fr < f * 1.03)) | ((self.fr > 2 * f * .97) & (self.fr < 2 * f * 1.03))
        g, v = (10 * np.log10(X[m, a:b].sum(0) + 1e-12) for X in (self.P, self.L))
        r = np.corrcoef(g, v)[0, 1] if g.std() > 0 and v.std() > 0 else 0.0
        return g.mean() - v.mean(), r


def sheet(part, first, last):
    R = runs(part)
    C = candidates(R)
    wav = W / f"sep/sw/{stem_name(part)}.wav"
    st = Stem(wav) if wav.exists() else None
    other = None
    if part != base(part):   # split by channel: how strong each candidate is here against the other channel
        ow = W / f"sep/sw/{stem_name(part)[:-1]}{'R' if part.endswith('_L') else 'L'}.wav"
        other = Stem(ow) if ow.exists() else None

    def bal(i, p):
        if not (st and other and LO <= p < LO + NP):
            return ""
        a, b = np.searchsorted(st.t, [slot_t[i], (slot_t[i] + slot_t[i + 1]) / 2])
        d = st.dB[p - LO, a:max(b, a + 1)].mean() - other.dB[p - LO, a:max(b, a + 1)].mean()
        return f" {d:+.0f}"
    drums = collections.defaultdict(set)
    for a, p, _ in D["parts"].get("drums", []):
        drums[a].add("K" if p in (35, 36) else "S" if p in (37, 38, 40) else "")
    sec = {s["bar"]: s["label"] for s in D["sections"]}
    cell = G["cell"]
    print(f"part {part}; runs {' '.join(f'{k}={len(v)}' for k, v in R.items())}; stem {wav.name if st else 'none'}; "
          f"{G['bpb']}/{G['unit']}, {S} slots per bar, slot = {G['period'] / S:.3f} s; strong slots "
          f"{', '.join(str(x) for x in range(0, S, cell))}")
    for k in range(first - 1, min(last, nb)):
        label = [v for b, v in sorted(sec.items()) if b <= k]
        print(f"--- bar {k + 1}  ({label[-1] if label else ''})")
        for s in range(S):
            i = k * S + s
            ch = D["chords"][i // cell]["main"] if s % cell == 0 else ""
            notes = "  ".join(f"{pname(p)}/{d} {t}{bal(i, p)}" for p, d, t in sorted(C.get(i, [])))
            pk = " ".join(f"{pname(p)}={db:.0f}{'+' if att else ''}{'h' if h else ''}" for p, db, att, h in peaks(st, i)) if st else ""
            v = sounding("vocal", i)
            bk = sounding("backing vocal", i)
            voc = (" ".join(map(pname, v)) or "-") + (" bk " + " ".join(map(pname, bk)) if bk else "")
            dr = "".join(sorted(drums.get(i, set()) - {""}))
            print(f"{k + 1}:{s:<3} {slot_t[i]:7.2f}  {ch:6} notes {notes:38} stem {pk:40} voc {voc:12} {dr}")


def chunks(part, size=8):
    C = candidates(runs(part))
    active = [any(C.get(k * S + s) for s in range(S)) for k in range(nb)]
    out, run = [], []
    for k in range(nb + 1):
        if k < nb and (active[k] or (run and k + 1 < nb and active[k + 1])):
            run.append(k)
        elif run:
            n = -(-len(run) // size)
            for j in range(n):
                p = run[j * len(run) // n:(j + 1) * len(run) // n]
                out.append((p[0] + 1, p[-1] + 1))
            run = []
    return out


def form():
    """per bar: chords, the vocal's pitches and lyrics, and the other bars it most resembles (all parts compared)"""
    P = D["parts"]
    fp = []
    for k in range(nb):
        f = set()
        for name, q in P.items():
            for a, p, d in q:
                if k * S <= a < (k + 1) * S:
                    f.add((name, a - k * S, p % 12 if name != "drums" else p))
        fp.append(f)
    ly = collections.defaultdict(str)
    for a, t in D.get("lyrics", []):
        ly[a // S] += t
    sec = {s["bar"]: s["label"] for s in D["sections"]}
    cell = G["cell"]
    print("bar  section     chords            vocal (pitch classes)        lyrics        most similar bars (share of shared onsets, all parts)")
    for k in range(nb):
        sims = sorted(((len(fp[k] & fp[j]) / max(1, len(fp[k] | fp[j])), j) for j in range(nb) if j != k and fp[j]), reverse=True)
        sims = [f"{j + 1}({x:.2f})" for x, j in sims[:5] if x >= 0.25]
        ch = " ".join(D["chords"][c]["main"] for c in range(k * S // cell, (k + 1) * S // cell))
        voc = " ".join(NAMES[p % 12] for a, p, d in P.get("vocal", []) if k * S <= a < (k + 1) * S)
        lab = [v for b, v in sorted(sec.items()) if b <= k]
        print(f"{k + 1:<4} {lab[-1] if lab else '':11} {ch:17} {voc:28} {ly[k][:12]:13} {' '.join(sims)}")


if __name__ == "__main__":
    if sys.argv[2] == "--form":
        form()
    elif sys.argv[3] == "--chunks":
        print(json.dumps(chunks(sys.argv[2])))
    else:
        sheet(sys.argv[2], int(sys.argv[3]), int(sys.argv[4]))
