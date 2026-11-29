"""Check a violin-and-piano arrangement (LilyPond) against the transcription.

Usage: .venv-mir/bin/python tools/duo_check.py work/<name> <section.ly>     one section file (duo/sections/*.ly)
       .venv-mir/bin/python tools/duo_check.py work/<name> --all            the assembled duo/duo.ly
       .venv-mir/bin/python tools/duo_check.py work/<name> --loudness       per-bar loudness of duo/duo_sync.wav
       add --quiet to print only the summary and the problems

A section file holds complete bars with the bar numbers of the original song, as three blocks:
    %% bars 46-53
    %% VN
    { ... the violin, absolute pitches, bar checks | ... }
    %% RH
    { ... piano right hand }
    %% LH
    { ... piano left hand }
It decides nothing. Everything tools/piano_check.py reports, with the violin counted as a third voice (the tune may
be in the violin or in the piano; the summary says who plays it), the piano-hand rules for RH and LH, and:
  violin     notes below G3 (impossible) or above E7 (out of reach; above C7 thin, for a climax only);
             double and triple stops that cannot be fingered: each note on its own string, strings adjacent, the
             fingers within one hand position (a tenth is a stretch); chords of 3-4 notes (rolled) followed
             by another note within 0.4 s; more than 4 notes at once; leaps of more than an octave and a half within one slot
  balance    piano notes doubling the violin's tune in unison (they blur the intonation and the colour: double an
             octave below, or not at all)
  bowing     slurs, see tools/duo_bowing.py: one syllable per bow, a slur only over one syllable's notes (not over
             a rest, not longer than a bow where nobody sings)
  faithful   the violin is the singer: bars where it plays the tune in another octave than it mostly does (the
             record changes octave there, or it should not); bars where it plays while nobody sings (fine only for
             a lead line of the record: a solo, a lead melody); double stops in bars without a harmony vocal
"""
import json
import re
import sys
import tempfile
from pathlib import Path

from piano_check import check, compile_ly, load_midi, loudness, name

OPEN = (55, 62, 69, 76)  # G3 D4 A4 E5
STAVES = (("vn", "VN"), ("rh", "RH"), ("lh", "LH"))


def blocks(text):
    """the VN, RH and LH music of a section file"""
    m = re.search(r"%%\s*VN\s*\n(.*?)%%\s*RH\s*\n(.*?)%%\s*LH\s*\n(.*)$", text, re.S)
    if not m:
        sys.exit("section file needs '%% VN', '%% RH' and '%% LH' blocks, in this order")
    return tuple(g.strip() for g in m.groups())


def glob(D, first_bar):
    G, key = D["grid"], D["key"]
    tonic = "c cis d dis e f fis g gis a ais b".split()[key["tonic"]]
    return f"\\key {tonic} \\{key['mode']} \\time {G['bpb']}/{G['unit']} \\set Score.currentBarNumber = #{first_bar}"


def staves(vn, rh, lh, g, small_violin=False):
    """the violin staff over the piano staff (the piano player's score prints the violin smaller)"""
    size = "\\magnifyStaff #5/7 " if small_violin else ""
    return f"""  <<
    \\new Staff = "vn" \\with {{ midiInstrument = "violin" instrumentName = "Violin" {size}}} {{ {g}
{vn}
    }}
    \\new PianoStaff \\with {{ instrumentName = "Piano" }} <<
      \\new Staff = "rh" \\with {{ midiInstrument = "acoustic grand" }} {{ {g}
{rh}
      }}
      \\new Staff = "lh" \\with {{ midiInstrument = "acoustic grand" }} {{ {g} \\clef bass
{lh}
      }}
    >>
  >>"""


MIDI = "\\midi { \\tempo 4. = 60 \\context { \\Staff midiMinimumVolume = #0.45 midiMaximumVolume = #0.9 } }"


def wrap(vn, rh, lh, D, first_bar):
    return f"""\\version "2.24.0"
\\header {{ tagline = ##f }}
\\score {{
{staves(vn, rh, lh, glob(D, first_bar))}
  \\layout {{ }}
  {MIDI}
}}
"""


def fingerable(ps):
    """None if the notes struck together can be stopped on the violin, else why not (ps sorted, 2-4 notes)"""
    best = None
    for j in range(5 - len(ps)):
        offs = [p - OPEN[j + k] for k, p in enumerate(ps)]
        if min(offs) < 0:
            continue
        stopped = [o for o in offs if o > 0]   # open strings need no finger
        spread = max(stopped) - min(stopped) if stopped else 0
        best = spread if best is None else min(best, spread)
    if best is None:
        return "no strings for it (each note needs its own string, adjacent strings, no note below its string)"
    if best > 9:
        return f"fingers {best} semitones apart on adjacent strings: cannot be stopped"
    if best > 7:
        return "a stretch (a tenth): only slow and rare"
    return None


def violin(ns, issues, S, slot_sec):
    onsets = {}
    for s, e, p, v in ns:
        onsets.setdefault(round(s, 3), []).append(p)
    ts = sorted(onsets)
    for i, t in enumerate(ts):
        ps = sorted(set(onsets[t]))
        bar = int(t) // S + 1
        if bar not in issues:
            continue
        at = f"at {t % S:g}"
        if ps[0] < 55:
            issues[bar].append(f"violin {name(ps[0])} {at}: below G3, the violin has no such note")
        if ps[-1] > 100:
            issues[bar].append(f"violin {name(ps[-1])} {at}: above E7, out of reach")
        elif ps[-1] > 96:
            issues[bar].append(f"violin {name(ps[-1])} {at}: above C7, thin and hard — a climax only")
        if len(ps) > 4:
            issues[bar].append(f"violin {len(ps)} notes at once {at}: four strings")
        elif len(ps) > 1:
            why = fingerable(ps)
            if why:
                issues[bar].append(f"violin {'-'.join(name(p) for p in ps)} {at}: {why}")
            if len(ps) >= 3 and i + 1 < len(ts) and (ts[i + 1] - t) * slot_sec < 0.4:
                issues[bar].append(f"violin {len(ps)}-note chord {at} followed within 0.4 s: a chord is rolled across "
                                   "the strings and needs time (use double stops for fast chords)")
        if i and t - ts[i - 1] <= 1.01:
            q = sorted(onsets[ts[i - 1]])
            if min(abs(ps[0] - q[0]), abs(ps[-1] - q[-1])) > 19:
                issues[bar].append(f"violin leaps more than an octave and a half within one slot {at}")


def unison(hands, issues, S):
    """piano notes struck with a violin note of the same pitch, counted per bar"""
    vn = {(round(s, 2), p) for s, e, p, v in hands["VN"]}
    per = {}
    for h in ("RH", "LH"):
        for s, e, p, v in hands[h]:
            if (round(s, 2), p) in vn:
                per.setdefault(int(s) // S + 1, []).append(p)
    for bar, ps in per.items():
        if bar in issues and len(ps) >= 3:
            issues[bar].append(f"balance piano doubles the violin in unison {len(ps)} times ({', '.join(name(p) for p in ps[:3])}…): "
                               "an octave below, or leave it to the violin")


def faithful(hands, D, issues, S, lo, hi):
    """the violin as the singer; returns {octave offset: syllables} of the tune it plays"""
    vn = hands["VN"]
    voc = [n for n in D["parts"].get("vocal", []) if lo <= n[0] < hi]
    bvoc = D["parts"].get("backing vocal", [])
    per = {}
    for v in voc:
        hit = [x for x in vn if abs(x[0] - v[0]) <= 1.01 and x[2] % 12 == v[1] % 12]
        if hit:
            k = round((max(x[2] for x in hit) - v[1]) / 12)
            per.setdefault(v[0] // S + 1, []).append(k)
    count = {}
    for ks in per.values():
        for k in ks:
            count[k] = count.get(k, 0) + 1
    if count:
        usual = max(count, key=count.get)
        for bar, ks in per.items():
            k = max(set(ks), key=ks.count)
            if k != usual and bar in issues:
                issues[bar].append(f"faithful violin plays the tune {k - usual:+d} octave(s) from its usual octave here: "
                                   "only where the record changes octave")
    for bar in issues:
        s0, s1 = (bar - 1) * S, bar * S
        mine = [x for x in vn if s0 <= x[0] < s1]
        if not mine:
            continue
        if not any(n[0] < s1 and n[0] + n[2] > s0 for n in voc):
            issues[bar].append("faithful violin plays where nobody sings: only a lead line of the record (a solo, a lead melody)")
        on = {}
        for x in mine:
            on.setdefault(round(x[0], 3), []).append(x)
        if any(len(v) > 1 for v in on.values()) and not any(n[0] < s1 and n[0] + n[2] > s0 for n in bvoc):
            issues[bar].append("faithful violin double stop where the song has no harmony vocal: single line")
    return count


def main():
    from duo_bowing import analyse, events
    W = Path(sys.argv[1]).resolve()
    D = json.load(open(W / "score/score.json"))
    if sys.argv[2] == "--loudness":
        return loudness(W, D, W / "duo/duo_sync.wav")
    quiet = "--quiet" in sys.argv
    tmp = Path(tempfile.mkdtemp())
    if sys.argv[2] == "--all":
        src = W / "duo/duo.ly"
        first = int(re.search(r"currentBarNumber = #(\d+)", src.read_text(encoding="utf-8")).group(1))
        vn = re.search(r"^violin = (\{.*?^\})$", src.read_text(encoding="utf-8"), re.S | re.M).group(1)
        last = len(D["grid"]["bars"]) - 1
        code, msgs = compile_ly(src, tmp / "x")
    else:
        text = Path(sys.argv[2]).read_text(encoding="utf-8")
        m = re.search(r"%%\s*bars\s+(\d+)\s*-\s*(\d+)", text)
        if not m:
            sys.exit("first line of a section file: %% bars <first>-<last>")
        first, last = int(m.group(1)), int(m.group(2))
        (tmp / "x.ly").write_text(wrap(*blocks(text), D, first), encoding="utf-8")
        vn = blocks(text)[0]
        code, msgs = compile_ly(tmp / "x.ly", tmp / "x")
    mid = next(tmp.glob("x.mid*"), None)
    print(f"lilypond: exit {code}, {len(msgs)} warnings/errors")
    for l in msgs[:30]:
        print("  " + l.replace(str(tmp) + "/", ""))
    if code or mid is None:
        sys.exit(1)
    G = D["grid"]
    S = G["bpb"] * G["div"]
    hands = load_midi(mid, first, G, STAVES)
    got = sorted({int(s) // S + 1 for ns in hands.values() for s, *_ in ns})
    if got and (got[0] < first or got[-1] > last):
        print(f"WARNING: music runs over bars {got[0]}-{got[-1]}, the file says {first}-{last} (count the bars!)")
    issues, st = check(W, hands, D, (first, last), quiet, hand_rules=("RH", "LH"))
    violin(hands["VN"], issues, S, G["period"] / S)
    unison(hands, issues, S)
    octs = faithful(hands, D, issues, S, (first - 1) * S, last * S)
    for bar, msg in analyse(events(vn, D, first), D, (first, last))[3]:
        if bar in issues:
            issues[bar].append(msg)
    pc = lambda a, b: f"{100 * a / b:.0f}%" if b else "-"
    by = st["melody_by"]
    print(f"bars {first}-{last}: melody syllables kept {st['melody_found']}/{st['melody']} ({pc(st['melody_found'], st['melody'])}), "
          f"on top {pc(st['melody_top'], st['melody_found'])}, played by violin {by.get('VN', 0)} / piano "
          f"{by.get('RH', 0) + by.get('LH', 0)}; bass on strong slots {st['bass_ok']}/{st['bass']} "
          f"({pc(st['bass_ok'], st['bass'])}); problems: {sum(len(v) for v in issues.values())}")
    vn = {k: 0 for k in st["density"]}
    for s, *_ in hands["VN"]:
        if int(s) // S + 1 in vn:
            vn[int(s) // S + 1] += 1
    print("violin plays the tune at octave offset (vs the voice): " +
          (", ".join(f"{k:+d}: {v} syllables" for k, v in sorted(octs.items())) or "nowhere"))
    print("notes struck per bar (violin+piano): " + " ".join(f"{k}:{vn[k]}+{v - vn[k]}" for k, v in st["density"].items()))
    for bar, v in issues.items():
        if v:
            print(f"bar {bar}: " + "; ".join(v))


if __name__ == "__main__":
    main()
