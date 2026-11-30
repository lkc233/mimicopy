"""Check an arrangement for strings and piano (piano trio, quartet, quintet; LilyPond) against the transcription.

Usage: .venv-mir/bin/python tools/chamber_check.py work/<name> <section.ly>   one section file (chamber/sections/*.ly)
       .venv-mir/bin/python tools/chamber_check.py work/<name> --all          the assembled chamber/chamber.ly
       .venv-mir/bin/python tools/chamber_check.py work/<name> --loudness     per-bar loudness of chamber/chamber_sync.wav
       add --quiet to print only the summary and the problems
       add --free for a free arrangement (pipeline/llm/chamber_free.md): the reports on notes and string entries
       that the record does not have are left out

A section file holds complete bars with the bar numbers of the original song, one block per staff, in score order:
    %% bars 46-53
    %% VN1
    { ... first violin, absolute pitches, bar checks | ... }
    %% VN2
    %% VA
    %% VC
    %% RH
    %% LH
The blocks present are the ensemble: VN or VN1, VN2 (violins), VA (viola), VC (cello), RH and LH (piano).
It decides nothing. It compiles the music, puts every note on the song's slot grid and reports, bar by bar:
  melody     sung syllables that no instrument plays (any octave, within one slot); who carries the tune in which
             bars and in which octave against the voice; bars where the tune is not the top voice (fine when a lower
             instrument has it and the others leave it room)
  record     how much of each instrumental part of the record is kept: its notes at pitch (within one slot, or
             sounding), or at least in another octave; bars where less than half is kept; the top line of the
             record's strings kept at pitch by a string instrument; notes whose pitch nothing on the record plays
             at that moment (invented); string instruments playing (other than the tune) in bars where the record
             has no strings
  bass       beats where the record's lowest note (below G3, struck there) has another pitch class than the lowest
             note of the arrangement
  harmony    notes neither in the chord of the moment nor in the key; semitone clashes against the tune
  strings    notes outside an instrument's range or very high in it; double and triple stops that cannot be
             fingered (each note on its own string, adjacent strings, one hand position); a chord of 3-4 notes
             followed by another note within 0.4 s; leaps of more than an octave and a half within one slot
  bowing     slurs (tools/duo_bowing.py): where an instrument carries the tune, one syllable per bow and a slur only
             over one syllable's notes; elsewhere not over a rest, not longer than a bow, not over a repeated pitch
  ensemble   a lower string instrument above a higher one for a beat or more (crossing; fine when it has the tune);
             another instrument striking the tune's notes in unison (fine as a planned doubling)
  hands      the piano's hands: more than 5 notes at once, wider than a 10th, a leap of more than two octaves within
             one slot, muddy intervals below C3, notes outside the piano
  lilypond   compile errors and warnings (bar checks!)
"""
import copy
import json
import re
import sys
import tempfile
from pathlib import Path

from piano_check import MAJOR, MINOR, chord_pcs, compile_ly, key_tonic, load_midi, loudness, name

# tag: (staff name, instrument name, short name, clef, MIDI instrument, open strings, lowest, high (hard), top (out of reach))
INST = {
    "VN": ("vn", "Violin", "Vn.", "treble", "violin", (55, 62, 69, 76), 55, 93, 100),
    "VN1": ("vn1", "Violin I", "Vn. I", "treble", "violin", (55, 62, 69, 76), 55, 93, 100),
    "VN2": ("vn2", "Violin II", "Vn. II", "treble", "violin", (55, 62, 69, 76), 55, 93, 100),
    "VA": ("va", "Viola", "Va.", "alto", "viola", (48, 55, 62, 69), 48, 84, 91),
    "VC": ("vc", "Violoncello", "Vc.", "bass", "cello", (36, 43, 50, 57), 36, 79, 88),
    "RH": ("rh", "", "", "treble", "acoustic grand", None, 21, 108, 108),
    "LH": ("lh", "", "", "bass", "acoustic grand", None, 21, 108, 108),
}
ORDER = ["VN", "VN1", "VN2", "VA", "VC", "RH", "LH"]
VAR = {"VN": "partVn", "VN1": "partVnOne", "VN2": "partVnTwo", "VA": "partVa", "VC": "partVc", "RH": "partRh", "LH": "partLh"}
MIDI = "\\midi { \\tempo 4 = 60 \\context { \\Staff midiMinimumVolume = #0.45 midiMaximumVolume = #0.9 } }"
STRING_SRC = re.compile(r"string|violin|viola|cello", re.I)
NOT_BAND = ("vocal", "backing vocal", "drums")


def blocks(text):
    """{tag: music} of a section file, in score order"""
    parts = re.split(r"^%%\s*(VN1|VN2|VN|VA|VC|RH|LH)\s*$", text, flags=re.M)
    out = {parts[i]: parts[i + 1].strip() for i in range(1, len(parts) - 1, 2)}
    if "RH" not in out or "LH" not in out or not any(INST[t][5] for t in out):
        sys.exit("section file needs one '%% <TAG>' block per staff: strings (VN/VN1, VN2, VA, VC) and the piano (RH, LH)")
    return {t: out[t] for t in ORDER if t in out}


def glob(D, first_bar):
    G, key = D["grid"], D["key"]
    return f"\\key {key_tonic(key)} \\{key['mode']} \\time {G['bpb']}/{G['unit']} \\set Score.currentBarNumber = #{first_bar}"


def staves(music, g):
    """music: {tag: LilyPond expression}; the strings as a group over the piano"""
    st = lambda t: (f'      \\new Staff = "{INST[t][0]}" \\with {{ midiInstrument = "{INST[t][4]}" '
                    f'instrumentName = "{INST[t][1]}" shortInstrumentName = "{INST[t][2]}" }} {{ {g} \\clef {INST[t][3]}\n'
                    f'{music[t]}\n      }}')
    strings = "\n".join(st(t) for t in music if INST[t][5])
    return f"""  <<
    \\new StaffGroup <<
{strings}
    >>
    \\new PianoStaff \\with {{ instrumentName = "Piano" shortInstrumentName = "Pno." }} <<
{st("RH")}
{st("LH")}
    >>
  >>"""


def wrap(music, D, first_bar):
    return f"""\\version "2.24.0"
\\header {{ tagline = ##f }}
\\score {{
{staves(music, glob(D, first_bar))}
  \\layout {{ }}
  {MIDI}
}}
"""


def fingerable(ps, strings):
    """None if the notes struck together can be stopped, else why not (ps sorted, 2-4 notes)"""
    best = None
    for j in range(5 - len(ps)):
        offs = [p - strings[j + k] for k, p in enumerate(ps)]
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
        return "a stretch: only slow and rare"
    return None


def string_rules(tag, ns, issues, S, slot_sec):
    _, _, _, _, _, strings, low, high, top = INST[tag]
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
        if ps[0] < low:
            issues[bar].append(f"strings {tag} {name(ps[0])} {at}: below its lowest string ({name(low)})")
        if ps[-1] > top:
            issues[bar].append(f"strings {tag} {name(ps[-1])} {at}: out of reach")
        elif ps[-1] > high:
            issues[bar].append(f"strings {tag} {name(ps[-1])} {at}: very high for it — a climax only")
        if len(ps) > 4:
            issues[bar].append(f"strings {tag} {len(ps)} notes at once {at}: four strings")
        elif len(ps) > 1:
            why = fingerable(ps, strings)
            if why:
                issues[bar].append(f"strings {tag} {'-'.join(name(p) for p in ps)} {at}: {why}")
            if len(ps) >= 3 and i + 1 < len(ts) and (ts[i + 1] - t) * slot_sec < 0.4:
                issues[bar].append(f"strings {tag} {len(ps)}-note chord {at} followed within 0.4 s: a chord is rolled "
                                   "across the strings and needs time")
        if i and t - ts[i - 1] <= 1.01:
            q = sorted(onsets[ts[i - 1]])
            if min(abs(ps[0] - q[0]), abs(ps[-1] - q[-1])) > 19:
                issues[bar].append(f"strings {tag} leaps more than an octave and a half within one slot {at}")


def hand_rules(h, ns, issues, S):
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
            issues[bar].append(f"hands {h} {name(low[0][0])}-{name(low[0][1])} at {t % S:g}: interval under a fifth below C3 is muddy")
        if any(x < 21 or x > 108 for x in ps):
            issues[bar].append(f"hands {h} note outside the piano at {t % S:g}")
        if prev and t - prev[0] <= 1.01:
            jump = min(abs(ps[0] - prev[1][0]), abs(ps[-1] - prev[1][-1]))
            if jump > 24:
                issues[bar].append(f"hands {h} leaps {jump} semitones within one slot at {t % S:g}")
        prev = (t, ps)


def runs(pairs):
    """[(bar, value)] -> 'a-b value, c value' for consecutive bars with the same value"""
    out = []
    for bar, v in pairs:
        if out and out[-1][2] == v and out[-1][1] == bar - 1:
            out[-1][1] = bar
        else:
            out.append([bar, bar, v])
    return ", ".join(f"{a}{'' if a == b else f'-{b}'} {v}" for a, b, v in out)


def check(D, parts, bars_range, free=False):
    """parts: {tag: [(slot, end, pitch, velocity)]}. Returns issues per bar, the summary lines, and who carries the
    tune per bar ({bar: [tags]})"""
    G = D["grid"]
    S, cell = G["bpb"] * G["div"], G["cell"]
    key = D["key"]
    scale = {(key["tonic"] + i) % 12 for i in (MAJOR if key["mode"] == "major" else MINOR)}
    a, b = bars_range
    lo, hi = (a - 1) * S, b * S
    tags = list(parts)
    strs = [t for t in tags if INST[t][5]]
    allp = [(s, e, p, t) for t, ns in parts.items() for s, e, p, _ in ns]
    issues = {k: [] for k in range(a, b + 1)}
    out = []
    pc = lambda x, y: f"{100 * x / y:.0f}%" if y else "-"
    bar_of = lambda s: int(s) // S + 1

    def sounding(t, eps=0.01):
        return [x for x in allp if x[0] <= t + eps and x[1] > t + eps]

    # ---- melody: one group per sung syllable (a mora's note and its melisma notes)
    lead = D["parts"].get("vocal", [])
    alone = [n for n in D["parts"].get("backing vocal", []) if lo <= n[0] < hi
             and not any(v[0] < n[0] + n[2] and v[0] + v[2] > n[0] for v in lead)]
    vocal = sorted([n for n in lead if lo <= n[0] < hi] + alone)
    starts = {s for s, _ in D.get("lyrics", [])} | {n[0] for n in alone}
    groups = []
    for v in vocal:
        if v[0] in starts or not groups:
            groups.append([v])
        else:
            groups[-1].append(v)
    found = top = 0
    per = {k: {} for k in issues}       # bar -> tag -> [octave offsets of the syllables it plays]
    nsyl = {k: 0 for k in issues}
    tune = set()                        # arrangement notes that play the tune
    under = {}
    for g in groups:
        s0 = g[0][0]
        bar = s0 // S + 1
        nsyl[bar] += 1
        hits = [(v, x) for v in g for x in allp if x[2] % 12 == v[1] % 12 and (abs(x[0] - v[0]) <= 1.01 or abs(x[0] - s0) <= 1.01)]
        if not hits:
            main = max(g, key=lambda v: v[2])
            issues[bar].append(f"melody {s0 % S}:{name(main[1])} missing" +
                               (f" (sung {'-'.join(name(v[1]) for v in g)} on one syllable)" if len(g) > 1 else ""))
            continue
        found += 1
        for t in tags:
            mine = [(v, x) for v, x in hits if x[3] == t]
            if mine:
                v, x = max(mine, key=lambda h: h[1][2])
                per[bar].setdefault(t, []).append(round((x[2] - v[1]) / 12))
                tune.add(x)
        best = max(x[2] for _, x in hits)
        snd = sounding(g[0][0] + 0.5)
        if not snd or best >= max(x[2] for x in snd):
            top += 1
        else:
            under[bar] = under.get(bar, 0) + 1
    carrier = {}
    for bar in issues:
        n = nsyl[bar]
        carrier[bar] = [t for t, ks in per[bar].items() if n and len(ks) >= max(2, 0.6 * n)] if n >= 2 else \
            [t for t, ks in per[bar].items() if ks and INST[t][5]][:1]
    out.append(f"melody syllables kept {found}/{len(groups)} ({pc(found, len(groups))}), top voice {pc(top, found)}")
    who = []
    for bar in issues:
        if carrier[bar]:
            lab = "+".join(f"{t}{max(set(per[bar][t]), key=per[bar][t].count):+d}" for t in carrier[bar])
            who.append((bar, lab))
    out.append("tune carried by (instrument and octave against the voice): " + (runs(who) or "nobody"))
    for bar, n in under.items():
        if n * 2 >= nsyl[bar] and n >= 2:
            issues[bar].append(f"melody under other notes on {n}/{nsyl[bar]} syllables: fine when a lower instrument "
                               "has the tune and the others leave it room (register, dynamics)")

    # ---- the record's parts: kept at pitch / in another octave; invented notes
    src = {k: [n for n in ns if lo <= n[0] < hi] for k, ns in D["parts"].items() if k not in NOT_BAND}
    allsrc = [n for k, ns in D["parts"].items() if k != "drums" for n in ns if lo - S <= n[0] < hi + S]
    for k, ns in src.items():
        if not ns:
            continue
        kept = octv = 0
        bars = {}
        for s, p, n in ns:
            near = [x for x in allp if (abs(x[0] - s) <= 1.01 or (x[0] < s and x[1] > s + 0.5))]
            c = bars.setdefault(s // S + 1, [0, 0])
            c[1] += 1
            if any(x[2] == p for x in near):
                kept += 1
                c[0] += 1
            elif any(x[2] % 12 == p % 12 for x in near):
                octv += 1
        out.append(f"record's {k}: {pc(kept, len(ns))} of its notes kept at pitch, {pc(octv, len(ns))} more in another octave")
        thin = [(bar, f"{c[0]}/{c[1]}") for bar, c in sorted(bars.items()) if c[1] >= 4 and c[0] * 2 < c[1]]
        if thin:
            out.append(f"  bars keeping less than half of {k} (kept/notes): " + " ".join(f"{b_}:{v}" for b_, v in thin))
    ssrc = [n for k, ns in src.items() if STRING_SRC.search(k) for n in ns]
    if ssrc and strs:
        tops = {}
        for s, p, n in ssrc:
            tops[s] = max(tops.get(s, 0), p)
        ok = sum(1 for s, p in tops.items() if any(x[2] == p and x[3] in strs and (abs(x[0] - s) <= 1.01 or (x[0] < s and x[1] > s + 0.5)) for x in allp))
        out.append(f"top line of the record's strings kept at pitch by a string instrument: {ok}/{len(tops)} ({pc(ok, len(tops))})")
    for bar in issues:
        s0, s1 = (bar - 1) * S, bar * S
        inv = [x for x in allp if s0 <= x[0] < s1 and x not in tune and not any(
            n[1] % 12 == x[2] % 12 and n[0] - 1.01 <= x[0] < n[0] + n[2] + 1.01 for n in allsrc)]
        if len(inv) >= 3 and not free:
            issues[bar].append(f"record {len(inv)} notes whose pitch nothing on the record plays there "
                               f"({', '.join(f'{x[3]} {name(x[2])}@{x[0] % S:g}' for x in inv[:5])}{'…' if len(inv) > 5 else ''})")
        if ssrc and not free and not any(n[0] < s1 and n[0] + n[2] > s0 for n in ssrc):
            extra = [t for t in strs if t not in carrier[bar] and any(s0 <= x[0] < s1 and x not in tune for x in parts_iter(parts, t))]
            if extra:
                issues[bar].append(f"record has no strings in this bar, but {'/'.join(extra)} play(s) (besides the tune)")

    # ---- bass
    nb = ok = 0
    band = [n for k, ns in src.items() for n in ns]
    for s in range(lo, hi, cell):
        low = [n for n in band if n[0] <= s < n[0] + n[2]]
        if not low:
            continue
        m = min(low, key=lambda n: n[1])
        if m[1] >= 55 or m[0] != s:
            continue
        nb += 1
        snd = sounding(s + 0.5)
        if snd and min(x[2] for x in snd) % 12 == m[1] % 12:
            ok += 1
        else:
            issues[s // S + 1].append(f"bass {s % S}:{name(m[1])} -> lowest {name(min(x[2] for x in snd)) if snd else 'nothing'}")
    out.append(f"bass on the beats {ok}/{nb} ({pc(ok, nb)})")

    # ---- harmony
    chords = D["chords"]
    for s0, e0, p, t in allp:
        if not (lo <= s0 < hi):
            continue
        bar, ci = bar_of(s0), int(s0) // cell
        pcs = chord_pcs(chords[ci]["main"]) if ci < len(chords) else None
        if pcs is not None and p % 12 not in pcs and p % 12 not in scale and not any(
                n[1] % 12 == p % 12 and n[0] - 1.01 <= s0 < n[0] + n[2] + 1.01 for n in allsrc):
            issues[bar].append(f"harmony {t} {name(p)} at {s0 % S:g}: not in {chords[ci]['main']}, nor in the key, nor on the record")
        mel = [v for v in vocal if v[0] <= s0 < v[0] + v[2]]
        if mel and pcs is not None and p % 12 not in pcs and abs(p - mel[0][1]) % 12 in (1, 11) and (s0, e0, p, t) not in tune:
            issues[bar].append(f"harmony {t} {name(p)} at {s0 % S:g} clashes a semitone with melody {name(mel[0][1])}")

    # ---- instruments
    for t in tags:
        if INST[t][5]:
            string_rules(t, parts[t], issues, S, G["period"] / S)
        else:
            hand_rules(t, parts[t], issues, S)

    # ---- ensemble: crossing and unison doubling of the tune
    for hi_t, lo_t in zip(strs, strs[1:]):
        for bar in issues:
            if lo_t in carrier[bar] or hi_t in carrier[bar]:
                continue
            n = 0
            for s in range((bar - 1) * S, bar * S):
                up = [x[2] for x in sounding(s + 0.5) if x[3] == hi_t]
                dn = [x[2] for x in sounding(s + 0.5) if x[3] == lo_t]
                n += bool(up and dn and max(dn) > min(up))
            if n >= cell:
                issues[bar].append(f"ensemble {lo_t} above {hi_t} for {n} slots (crossing: fine if meant)")
    for bar in issues:
        car = carrier[bar]
        if not car:
            continue
        dbl = {}
        for x in tune:
            if bar_of(x[0]) == bar and x[3] in car:
                for y in allp:
                    if y[3] not in car and y[2] == x[2] and abs(y[0] - x[0]) < 0.05:
                        dbl[y[3]] = dbl.get(y[3], 0) + 1
        for t, n in dbl.items():
            if n >= 3:
                issues[bar].append(f"ensemble {t} strikes the tune's notes in unison {n} times: a planned doubling, or leave it to {'/'.join(car)}")

    dens = {k: {t: 0 for t in tags} for k in issues}
    for s, e, p, t in allp:
        if lo <= s < hi:
            dens[bar_of(s)][t] += 1
    out.append("notes struck per bar (" + "/".join(tags) + "): " + " ".join(f"{k}:" + "/".join(str(v[t]) for t in tags) for k, v in dens.items()))
    return issues, out, carrier


def parts_iter(parts, t):
    return [(s, e, p, t) for s, e, p, _ in parts[t]]


def bowing(music, D, first, last, carrier, issues):
    """slurs of every string block: the syllable rule where the instrument carries the tune, the plain rules elsewhere"""
    from duo_bowing import analyse, events
    D0 = copy.copy(D)
    D0["parts"] = {k: v for k, v in D["parts"].items() if k != "vocal"}
    D0["lyrics"] = []
    for t, text in music.items():
        if not INST[t][5]:
            continue
        ev = events(text, D, first)
        sung = analyse(ev, D, (first, last))[3]
        plain = analyse(ev, D0, (first, last))[3]
        for bar, msg in sung:
            if bar in issues and t in carrier.get(bar, []):
                issues[bar].append(f"{msg} [{t}]")
        for bar, msg in plain:
            if bar in issues and t not in carrier.get(bar, []):
                issues[bar].append(f"{msg} [{t}]")


def main():
    W = Path(sys.argv[1]).resolve()
    D = json.load(open(W / "score/score.json"))
    if sys.argv[2] == "--loudness":
        return loudness(W, D, W / "chamber/chamber_sync.wav")
    quiet = "--quiet" in sys.argv
    tmp = Path(tempfile.mkdtemp())
    if sys.argv[2] == "--all":
        src = W / "chamber/chamber.ly"
        text = src.read_text(encoding="utf-8")
        first = int(re.search(r"currentBarNumber = #(\d+)", text).group(1))
        last = len(D["grid"]["bars"]) - 1
        # each part is a variable "partXx = {" ... up to the next variable or the first \\book
        music = {t: m.group(1).rstrip() for t in ORDER
                 for m in [re.search(rf"^{VAR[t]} = (\{{.*?)(?=^part\w+ = \{{|^\\book)", text, re.S | re.M)] if m}
        (tmp / "x.ly").write_text(wrap(music, D, first), encoding="utf-8")
    else:
        text = Path(sys.argv[2]).read_text(encoding="utf-8")
        m = re.search(r"%%\s*bars\s+(\d+)\s*-\s*(\d+)", text)
        if not m:
            sys.exit("first line of a section file: %% bars <first>-<last>")
        first, last = int(m.group(1)), int(m.group(2))
        music = blocks(text)
        (tmp / "x.ly").write_text(wrap(music, D, first), encoding="utf-8")
    code, msgs = compile_ly(tmp / "x.ly", tmp / "x")
    mid = next(tmp.glob("x.mid*"), None)
    print(f"lilypond: exit {code}, {len(msgs)} warnings/errors")
    for l in msgs[:30]:
        print("  " + l.replace(str(tmp) + "/", ""))
    if code or mid is None:
        sys.exit(1)
    G = D["grid"]
    S = G["bpb"] * G["div"]
    parts = load_midi(mid, first, G, [(INST[t][0], t) for t in music])
    got = sorted({int(s) // S + 1 for ns in parts.values() for s, *_ in ns})
    if sys.argv[2] == "--all" and got:
        last = min(last, got[-1])
    if got and (got[0] < first or got[-1] > last):
        print(f"WARNING: music runs over bars {got[0]}-{got[-1]}, the file says {first}-{last} (count the bars!)")
    issues, out, carrier = check(D, parts, (first, last), "--free" in sys.argv)
    bowing(music, D, first, last, carrier, issues)
    n = sum(len(v) for v in issues.values())
    print(f"bars {first}-{last}: problems: {n}; " + out[0])
    for l in out[1:]:
        if not (quiet and l.startswith("notes struck")):
            print(l)
    for bar, v in issues.items():
        if v:
            print(f"bar {bar}: " + "; ".join(v))


if __name__ == "__main__":
    main()
