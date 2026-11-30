"""Check a piano arrangement (LilyPond) against the transcription: what is kept, what clashes, what cannot be played.

Usage: .venv-mir/bin/python tools/piano_check.py work/<name> <section.ly>      one section file (piano/sections/*.ly)
       .venv-mir/bin/python tools/piano_check.py work/<name> --all             the assembled piano/piano.ly
       .venv-mir/bin/python tools/piano_check.py work/<name> --loudness         per-bar loudness of the rendered
                                                                               piano/piano_sync.wav, the biggest jumps, and the
                                                                               steps that move unlike the record (mix.wav)
       add --quiet to print only the summary and the problems

A section file holds complete bars with the bar numbers of the original song, as two blocks:
    %% bars 46-53
    %% RH
    { ... music for the right hand, absolute pitches, bar checks | ... }
    %% LH
    { ... }
It decides nothing: it compiles the music (LilyPond -> MIDI), puts every piano note on the song's slot grid and
reports, bar by bar, against score/score.json:
  melody     sung syllables (the lead vocal; where it is silent, the backing vocal singing alone) (a mora's note plus its melisma notes: turns, slides) none of whose pitches the piano
             plays within one slot (any octave), and kept ones that some other piano note sounds above (the tune is
             not the top voice there). Vocal ornaments are not required: the piano owes the syllable's main pitch
  bass       bass notes on strong slots where the lowest piano note sounding has another pitch class
  harmony    piano notes that are neither in the chord of the moment nor in the key, and semitone / minor-9th
             clashes against the melody note sounding at the same time (chord tones excepted)
  texture    accompaniment notes a second below the tune; notes struck in the tune's hand while a tune note is held
             (the long note should sing alone); the tune doubled (most tune notes of a bar with notes under them in the
             same hand); 2+ left-hand chords of 3+ notes in the low-tenor register in a bar (oom-pah); notes per bar jumping by 2.5x between neighbours.
             Also prints the notes struck per bar, to see the thin-to-full arc of the piece
  orchestration  low notes (below C3) in a bar where the song has no bass; the piano's accompaniment striking more
             notes than the whole band (pitched parts, no vocal/drums) in that bar
  showpiece  6+ notes faster than the grid in a bar (runs, tremolo, fast tuplets); the melody doubled in octaves
  sound      notes below E1, and intervals smaller than a fifth with the lower note below C3 (they sound thick)
  hands      more than 5 notes struck at once by one hand, a chord wider than a 10th, a leap of more than two
             octaves within one slot, notes outside A0-C8
  lilypond   compile errors and warnings (bar checks!)
"""
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "pipeline"))
from exe import LILYPOND  # noqa: E402

import miditoolkit

ROOT = Path(__file__).resolve().parent.parent
NAMES = "C C# D D# E F F# G G# A A# B".split()
TEMPL = {"": (0, 4, 7), "m": (0, 3, 7), "7": (0, 4, 7, 10), "maj7": (0, 4, 7, 11), "m7": (0, 3, 7, 10),
         "sus4": (0, 5, 7), "sus2": (0, 2, 7), "dim": (0, 3, 6), "5": (0, 7), "aug": (0, 4, 8), "6": (0, 4, 7, 9),
         "m6": (0, 3, 7, 9), "dim7": (0, 3, 6, 9), "m7b5": (0, 3, 6, 10), "add9": (0, 2, 4, 7), "9": (0, 2, 4, 7, 10)}
MAJOR, MINOR = (0, 2, 4, 5, 7, 9, 11), (0, 2, 3, 5, 7, 8, 10)



def key_tonic(key):
    """LilyPond name of the key's tonic, flat-spelled in flat keys (relative major F, Bb, Eb, Ab, Db), as engrave.py does:
    Bb major is \\key bes \\major, never \\key ais \\major."""
    major = (key["tonic"] + (3 if key["mode"] == "minor" else 0)) % 12
    names = "c des d es e f ges g as a bes b" if major in (5, 10, 3, 8, 1) else "c cis d dis e f fis g gis a ais b"
    return names.split()[key["tonic"]]


def name(p):
    return f"{NAMES[p % 12]}{p // 12 - 1}"


def chord_pcs(label):
    """'F#m7/C#' -> pitch classes, or None"""
    m = re.match(r"([A-G][#b]?)([^/]*)(?:/([A-G][#b]?))?", label or "")
    if not m or label == "N":
        return None
    pc = lambda s: (NAMES.index(s[0]) + (1 if s[1:] == "#" else -1 if s[1:] == "b" else 0)) % 12
    r, q = pc(m.group(1)), m.group(2)
    t = TEMPL.get(q) or TEMPL.get(re.sub(r"\(.*\)", "", q)) or TEMPL[""]
    out = {(r + i) % 12 for i in t}
    if m.group(3):
        out.add(pc(m.group(3)))
    return out


def blocks(text):
    """the RH and LH music of a section file"""
    rh = re.search(r"%%\s*RH\s*\n(.*?)%%\s*LH", text, re.S)
    lh = re.search(r"%%\s*LH\s*\n(.*)$", text, re.S)
    if not rh or not lh:
        sys.exit("section file needs '%% RH' and '%% LH' blocks")
    return rh.group(1).strip(), lh.group(1).strip()


def wrap(rh, lh, D, first_bar):
    G, key = D["grid"], D["key"]
    tonic = key_tonic(key)
    glob = f"\\key {tonic} \\{key['mode']} \\time {G['bpb']}/{G['unit']} \\set Score.currentBarNumber = #{first_bar}"
    return f"""\\version "2.24.0"
\\header {{ tagline = ##f }}
\\score {{
  \\new PianoStaff <<
    \\new Staff = "rh" \\with {{ midiInstrument = "acoustic grand" }} {{ {glob} {rh} }}
    \\new Staff = "lh" \\with {{ midiInstrument = "acoustic grand" }} {{ {glob} \\clef bass {lh} }}
  >>
  \\layout {{ }}
  \\midi {{ \\tempo 4. = 60 \\context {{ \\Staff midiMinimumVolume = #0.5 midiMaximumVolume = #0.85 }} }}
}}
"""


def compile_ly(src, out_stem):
    r = subprocess.run([str(LILYPOND), "-dno-point-and-click", "-o", str(out_stem), str(src)], capture_output=True, text=True)
    msgs = [l for l in r.stderr.splitlines() if re.search(r"(warning|error|failed)", l, re.I)
            and "Converting" not in l and "Layout output" not in l]
    return r.returncode, msgs


def load_midi(mid, first_bar, G, staves=(("rh", "RH"), ("lh", "LH"))):
    """notes per staff as (slot, end slot, pitch, velocity); slot = global 16th index of the song.
    LilyPond names each MIDI track after its staff ("rh:"); a staff without notes has no track, so match by name."""
    m = miditoolkit.MidiFile(str(mid))
    S = G["bpb"] * G["div"]
    slot_ticks = m.ticks_per_beat * 4 / G["unit"] / G["div"]
    by = {}   # a staff that changes its MIDI instrument on the way comes as several instruments of one name
    for i in m.instruments:
        by.setdefault((i.name or "").rstrip(":"), []).extend(i.notes)
    hands = {}
    for staff, hand in staves:
        hands[hand] = [((first_bar - 1) * S + n.start / slot_ticks, (first_bar - 1) * S + n.end / slot_ticks, n.pitch, n.velocity)
                       for n in sorted(by.get(staff, []), key=lambda n: (n.start, n.pitch))]
    return hands


def check(W, hands, D, bars_range, quiet=False, hand_rules=("RH", "LH")):
    """hand_rules: the staves the piano-hand checks apply to (another instrument has its own, see duo_check.py)"""
    G = D["grid"]
    S, cell = G["bpb"] * G["div"], G["cell"]
    key = D["key"]
    scale = {(key["tonic"] + i) % 12 for i in (MAJOR if key["mode"] == "major" else MINOR)}
    a, b = bars_range
    lo, hi = (a - 1) * S, b * S
    allp = [(s, e, p, h) for h, ns in hands.items() for s, e, p, _ in ns]
    issues = {k: [] for k in range(a, b + 1)}
    stat = dict(melody=0, melody_found=0, melody_top=0, bass=0, bass_ok=0, melody_by={})

    def sounding(t, eps=0.01):
        return [(s, e, p, h) for s, e, p, h in allp if s <= t + eps and e > t + eps]

    vocal = [n for n in D["parts"].get("vocal", []) if lo <= n[0] < hi]
    # where the lead is silent and the backing vocal sings alone, the backing vocal IS the sung line
    lead = D["parts"].get("vocal", [])
    alone = [n for n in D["parts"].get("backing vocal", []) if lo <= n[0] < hi
             and not any(v[0] < n[0] + n[2] and v[0] + v[2] > n[0] for v in lead)]
    vocal = sorted(vocal + alone)
    # one group per sung syllable: the note that starts a mora and the melisma notes after it (turns, slides).
    # The piano owes the listener the syllable's main pitch, not every vocal ornament: a group counts as kept when
    # any of its pitches is played within a slot of the group's start or of that note's own start.
    starts = {s for s, _ in D.get("lyrics", [])} | {n[0] for n in alone}
    groups = []
    mel_piano = set()  # the piano notes that play the tune (highest match of each kept syllable)
    sung_end = {}      # tune note -> end slot of its sung syllable
    for v in vocal:
        if v[0] in starts or not groups:
            groups.append([v])
        else:
            groups[-1].append(v)
    for g in groups:
        s0 = g[0][0]
        stat["melody"] += 1
        bar = s0 // S + 1
        hits = [(v, x) for v in g for x in allp if x[2] % 12 == v[1] % 12 and (abs(x[0] - v[0]) <= 1.01 or abs(x[0] - s0) <= 1.01)]
        if not hits:
            main = max(g, key=lambda v: v[2])
            issues[bar].append(f"melody {s0 % S}:{name(main[1])} missing" +
                               (f" (sung {'-'.join(name(v[1]) for v in g)} on one syllable)" if len(g) > 1 else ""))
            continue
        s, p, hit = hits[0][0][0], hits[0][0][1], [x for _, x in hits]
        stat["melody_found"] += 1
        mel_piano.add(max(hit, key=lambda x: x[2]))
        sung_end[max(hit, key=lambda x: x[2])] = max(v[0] + v[2] for v in g)
        by = max(hit, key=lambda x: x[2])[3]
        stat["melody_by"][by] = stat["melody_by"].get(by, 0) + 1
        top = max(x[2] for x in sounding(s + 0.5)) if sounding(s + 0.5) else 0
        if max(x[2] for x in hit) >= top:
            stat["melody_top"] += 1
        else:
            issues[bar].append(f"melody {s % S}:{name(p)} under {name(top)} (inner voice — fine if meant)")
    for s, p, n in D["parts"].get("bass", []):
        if not (lo <= s < hi) or s % cell:
            continue
        stat["bass"] += 1
        snd = sounding(s + 0.5)
        if snd and min(x[2] for x in snd) % 12 == p % 12:
            stat["bass_ok"] += 1
        else:
            issues[s // S + 1].append(f"bass {s % S}:{name(p)} -> lowest {name(min(x[2] for x in snd)) if snd else 'nothing'}")
    # texture: the tune's hand stays free. While the tune holds a note, the hand that plays it strikes nothing else
    # (the held note sings alone; the band's motion is the other hand's job); a note a second below the tune at any
    # time thickens it; and the tune is a single line, not a chain of chords.
    fill = {}
    for x in allp:
        if x in mel_piano or not (lo <= x[0] < hi):
            continue
        if any(abs(v[0] - x[0]) <= 1.01 and v[1] % 12 == x[2] % 12 for v in vocal):
            continue  # it plays a sung note (a repeated note, a melisma note), not an accompaniment
        for y in mel_piano:
            # the tune note lasts as long as it is sung (the piano may have written it shorter)
            end = max(y[1], sung_end.get(y, y[1]))
            if not (y[0] - 0.01 <= x[0] < end - 0.01) or (x[2] >= y[2] and x[3] != y[3]):
                continue
            bar = int(x[0]) // S + 1
            if 0 < y[2] - x[2] <= 2 and x[0] < y[1] - 0.01:
                issues[bar].append(f"texture {x[3]} {name(x[2])} at {x[0] % S:g} a second below the tune {name(y[2])}")
            elif x[3] == y[3] and x[0] > y[0] + 0.01:
                fill.setdefault(bar, []).append(x)
            break
    for bar, xs in fill.items():
        issues[bar].append(f"texture {len(xs)} note(s) struck in the tune's hand under a held tune note "
                           f"({', '.join(name(x[2]) for x in xs[:4])}{'…' if len(xs) > 4 else ''}): let the long note sing "
                           "alone, the accompaniment's motion belongs to the other hand")
    chorded = {}
    for y in mel_piano:
        if lo <= y[0] < hi:
            k = int(y[0]) // S + 1
            w = [x for x in allp if x[3] == y[3] and x is not y and abs(x[0] - y[0]) < 0.05 and x[2] < y[2]]
            c = chorded.setdefault(k, [0, 0])
            c[0] += 1
            c[1] += len(w) >= 1
    for k, (n, c) in chorded.items():
        if n >= 3 and c * 2 > n:
            issues[k].append(f"texture tune doubled ({c}/{n} tune notes with other notes under them in the same hand): "
                             "the tune is a single line; a third or sixth under a long or strong note at most")
    # the left hand: block chords hammered in the low-tenor register sound like oom-pah, not like the band
    for k in range(a, b + 1):
        s0, s1 = (k - 1) * S, k * S
        lh = {}
        for x in allp:
            if x[3] != "RH" and s0 <= x[0] < s1:
                lh.setdefault(round(x[0], 3), []).append(x[2])
        blk = [ps for ps in lh.values() if len(ps) >= 3 and sorted(ps)[1] < 60]
        if len(blk) >= 2:
            issues[k].append(f"texture left hand strikes {len(blk)} close chords in the low-tenor register: break them "
                             "into the band's figure (open broken chord) or hold one chord")
    # orchestration: the piano follows what the song plays in each bar
    bassp = D["parts"].get("bass", [])
    band = {k: 0 for k in range(a, b + 1)}  # pitched band notes struck (no vocal, no drums), per bar
    for k, ns in D["parts"].items():
        if k in ("vocal", "drums"):
            continue
        for n in ns:
            if lo <= n[0] < hi:
                band[n[0] // S + 1] += 1
    acc = {k: 0 for k in range(a, b + 1)}
    fast = {k: 0 for k in range(a, b + 1)}
    for x in allp:
        if lo <= x[0] < hi:
            k = int(x[0]) // S + 1
            if x not in mel_piano:
                acc[k] += 1
            if x[1] - x[0] < 0.9:
                fast[k] += 1
    for k in range(a, b + 1):
        s0, s1 = (k - 1) * S, k * S
        low = [x[2] for x in allp if s0 <= x[0] < s1 and x[2] < 48]
        if low and not any(n[0] < s1 and n[0] + n[2] > s0 for n in bassp):
            issues[k].append(f"orchestration the song has no bass in this bar, the piano plays low notes (lowest {name(min(low))}): "
                             "take the band's figure in the middle register, let the low register enter with the bass")
        if acc[k] >= 6 and acc[k] > band[k]:
            issues[k].append(f"orchestration piano accompaniment strikes {acc[k]} notes, the whole band only {band[k]}: thinner")
        if fast[k] >= 6:
            issues[k].append(f"showpiece {fast[k]} notes faster than the grid (runs, tremolo, fast tuplets): only where the song has a matching gesture")
        mk = [y for y in mel_piano if s0 <= y[0] < s1]
        octs = [y for y in mk if any(abs(x[0] - y[0]) < 0.05 and x[2] == y[2] - 12 for x in allp)]
        if len(mk) >= 3 and len(octs) * 2 >= len(mk):
            issues[k].append(f"showpiece melody in octaves ({len(octs)}/{len(mk)} notes): only at the song's biggest moment, briefly")
    stat["band"], stat["acc"] = band, acc
    stat["density"] = {k: 0 for k in range(a, b + 1)}
    for s0, _, _, _ in allp:
        if lo <= s0 < hi:
            stat["density"][int(s0) // S + 1] += 1
    dn = stat["density"]
    for k in range(a + 1, b + 1):
        x, y = dn[k - 1], dn[k]
        if min(x, y) >= 4 and max(x, y) >= 2.5 * min(x, y):
            issues[k].append(f"texture notes per bar jump {x} -> {y}: thicken or thin over a bar or two (fine at a planned climax or subito)")
    chords = D["chords"]
    for s0, e0, p, h in allp:
        if not (lo <= s0 < hi):
            continue
        bar, ci = int(s0) // S + 1, int(s0) // cell
        pcs = chord_pcs(chords[ci]["main"]) if ci < len(chords) else None
        if pcs is not None and p % 12 not in pcs and p % 12 not in scale:
            issues[bar].append(f"harmony {h} {name(p)} at {s0 % S:g}: not in {chords[ci]['main']} nor in the key")
        mel = [v for v in vocal if v[0] <= s0 < v[0] + v[2]]
        if mel and pcs is not None and p % 12 not in pcs and abs(p - mel[0][1]) % 12 in (1, 11) and p != mel[0][1]:
            issues[bar].append(f"harmony {h} {name(p)} at {s0 % S:g} clashes a semitone with melody {name(mel[0][1])}")
    for h, ns in hands.items():
        if h not in hand_rules:
            continue
        onsets = {}
        for s, e, p, v in ns:
            onsets.setdefault(round(s, 3), []).append(p)
        prev = None
        for t in sorted(onsets):
            ps = sorted(onsets[t])
            bar = int(t) // S + 1
            if bar not in issues:
                continue
            if len(ps) > 5:
                issues[bar].append(f"hands {h} {len(ps)} notes at once at {t % S:g}")
            if ps[-1] - ps[0] > 16:
                issues[bar].append(f"hands {h} spans {ps[-1] - ps[0]} semitones ({name(ps[0])}-{name(ps[-1])}) at {t % S:g}: arpeggiate or split")
            low = [(x, y) for x, y in zip(ps, ps[1:]) if x < 48 and y - x < 7]
            if low:
                issues[bar].append(f"sound {h} {name(low[0][0])}-{name(low[0][1])} at {t % S:g}: interval under a fifth below C3 is muddy")
            if ps[0] < 28:
                issues[bar].append(f"sound {h} {name(ps[0])} at {t % S:g}: below E1, keep for rare weight only")
            if any(x < 21 or x > 108 for x in ps):
                issues[bar].append(f"hands {h} note outside the piano at {t % S:g}")
            if prev and t - prev[0] <= 1.01:
                jump = min(abs(ps[0] - prev[1][0]), abs(ps[-1] - prev[1][-1]))
                if jump > 24:
                    issues[bar].append(f"hands {h} leaps {jump} semitones within one slot at {t % S:g}")
            prev = (t, ps)
    if not quiet:
        pass
    return issues, stat


def loudness(W, D, wav=None):
    import numpy as np
    import soundfile as sf
    bars = D["grid"]["bars"]
    y, sr = sf.read(str(wav or W / "piano/piano_sync.wav"), dtype="float32", always_2d=True)
    y = y.mean(1)
    seg = lambda k: y[int(max(bars[k], 0) * sr):int(bars[k + 1] * sr)]
    d = {k + 1: 10 * np.log10(np.mean(seg(k) ** 2) + 1e-10) for k in range(len(bars) - 1) if len(seg(k))}
    peak = max(d.values())
    print("bar loudness in dB below the loudest bar (a listener hears a jump of 3 dB or more between neighbours as a change of level):")
    print("  " + "  ".join(f"{k}:{v - peak:.0f}" for k, v in d.items() if v > -80))
    j = sorted(((abs(d[k + 1] - d[k]), k + 1) for k in d if k + 1 in d and d[k] > -80 and d[k + 1] > -80), reverse=True)
    print("biggest jumps: " + ", ".join(f"into bar {k} {'+' if d[k] > d[k - 1] else '-'}{x:.1f} dB" for x, k in j[:10]))
    if (W / "mix.wav").exists():  # the level should move as the record's does
        z, zr = sf.read(str(W / "mix.wav"), dtype="float32", always_2d=True)
        z = z.mean(1)
        zs = lambda k: z[int(max(bars[k], 0) * zr):int(bars[k + 1] * zr)]
        o = {k + 1: 10 * np.log10(np.mean(zs(k) ** 2) + 1e-10) for k in range(len(bars) - 1) if len(zs(k))}
        ok = lambda k: k in d and k - 1 in d and k in o and k - 1 in o and min(d[k], d[k - 1], o[k], o[k - 1]) > -80
        bad = sorted(((abs((d[k] - d[k - 1]) - (o[k] - o[k - 1])), k) for k in d if ok(k)), reverse=True)
        bad = [(x, k) for x, k in bad if x >= 3]
        print("steps that move 3 dB or more unlike the record (mix.wav): " +
              (", ".join(f"into bar {k} piano {d[k] - d[k - 1]:+.1f} / record {o[k] - o[k - 1]:+.1f} dB" for _, k in bad) or "none"))


def main():
    W = Path(sys.argv[1]).resolve()
    if sys.argv[2] == "--loudness":
        return loudness(W, json.load(open(W / "score/score.json")))
    quiet = "--quiet" in sys.argv
    D = json.load(open(W / "score/score.json"))
    tmp = Path(tempfile.mkdtemp())
    if sys.argv[2] == "--all":
        src = W / "piano/piano.ly"
        first = int(re.search(r"currentBarNumber = #(\d+)", src.read_text(encoding="utf-8")).group(1))
        last = len(D["grid"]["bars"]) - 1
        code, msgs = compile_ly(src, tmp / "x")
        mid = next(tmp.glob("x*.mid*"), None)
    else:
        f = Path(sys.argv[2])
        text = f.read_text(encoding="utf-8")
        m = re.search(r"%%\s*bars\s+(\d+)\s*-\s*(\d+)", text)
        if not m:
            sys.exit("first line of a section file: %% bars <first>-<last>")
        first, last = int(m.group(1)), int(m.group(2))
        rh, lh = blocks(text)
        (tmp / "x.ly").write_text(wrap(rh, lh, D, first), encoding="utf-8")
        code, msgs = compile_ly(tmp / "x.ly", tmp / "x")
        mid = next(tmp.glob("x*.mid*"), None)
    print(f"lilypond: exit {code}, {len(msgs)} warnings/errors")
    for l in msgs[:30]:
        print("  " + l.replace(str(tmp) + "/", ""))
    if code or mid is None:
        sys.exit(1)
    hands = load_midi(mid, first, D["grid"])
    S = D["grid"]["bpb"] * D["grid"]["div"]
    got = sorted({int(s) // S + 1 for ns in hands.values() for s, *_ in ns})
    if got and (got[0] < first or got[-1] > last):
        print(f"WARNING: music runs over bars {got[0]}-{got[-1]}, the file says {first}-{last} (count the bars!)")
    issues, st = check(W, hands, D, (first, last), quiet)
    pc = lambda a, b: f"{100 * a / b:.0f}%" if b else "-"
    print(f"bars {first}-{last}: melody syllables kept {st['melody_found']}/{st['melody']} ({pc(st['melody_found'], st['melody'])}), "
          f"on top {pc(st['melody_top'], st['melody_found'])}; bass on strong slots {st['bass_ok']}/{st['bass']} "
          f"({pc(st['bass_ok'], st['bass'])}); problems: {sum(len(v) for v in issues.values())}")
    print("notes struck per bar: " + " ".join(f"{k}:{v}" for k, v in st["density"].items()))
    print("accompaniment notes per bar, piano/band (band = pitched parts without vocal and drums): " +
          " ".join(f"{k}:{st['acc'][k]}/{st['band'][k]}" for k in st["acc"]))
    for bar, v in issues.items():
        if v:
            print(f"bar {bar}: " + "; ".join(v))


if __name__ == "__main__":
    main()
