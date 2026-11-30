"""Engrave the transcription as staff notation with LilyPond.

Usage: python3 pipeline/engrave.py work/<name> [--marks FILE]
Reads score/score.json (from pipeline/score.py); writes score/score.ly and score/score.pdf:
one staff per part, chord names on top, section names as rehearsal marks, the lyrics under the vocal
staff as written (kanji and kana, furigana in small type below; backing vocals too), set in the Japanese font in fonts/ (Noto Sans JP, SIL OFL 1.1; download:
https://github.com/notofonts/noto-cjk/raw/main/Sans/SubsetOTF/JP/NotoSansJP-Regular.otf); romaji only if it is missing.

--marks FILE: a review copy, written to score/score_marked.ly/.pdf (score.pdf is left alone). FILE is a JSON list of
{"part": "vocal", "bar": 39, "slot": 8, "pitch": "G#4", "label": "1", "color": "red"}: the label is boxed above the
part's staff at that bar; with "pitch" the notes of that pitch sounding at "slot" (or anywhere in the bar without
"slot") are coloured, and with neither every note of the bar is. "color" is red (default) or blue.

A slot is a sixteenth note in both metres. Each part is cut into slices at every note start
and end inside a bar; a slice is a rest, a note or a chord, tied onward when its pitches carry on.
"""
import json
import re
import subprocess
import sys
from pathlib import Path

from exe import LILYPOND

import instruments  # noqa: E402  (pipeline/, next to this file)

ROOT = Path(__file__).resolve().parent.parent
FONTS = ROOT / "fonts"
JP_FONT = "Noto Sans JP" if (FONTS / "NotoSansJP-Regular.otf").exists() else None
W = Path(sys.argv[1]).resolve()
MARKS = json.load(open(sys.argv[sys.argv.index("--marks") + 1])) if "--marks" in sys.argv else []
MARK_PART = [None]                      # the part part_music is writing, for the coloured notes of MARKS
_PC = {n: i for i, n in enumerate("C C# D D# E F F# G G# A A# B".split())}


def mark_color(k, e):
    """colour of the note event e = (start, end, pitch, tied) of bar index k under MARKS, or None"""
    for m in MARKS:
        if m["part"] != MARK_PART[0] or m["bar"] != k + 1 or ("pitch" not in m and "slot" in m):
            continue
        if "pitch" in m and _PC[m["pitch"][:-1]] + 12 * (int(m["pitch"][-1]) + 1) != e[2]:
            continue
        if "slot" in m and not e[0] <= m["slot"] < e[1]:
            continue
        return m.get("color", "red")
    return None


def mark_staff(name):
    """a line of boxed labels above the staff of a part with MARKS (a Dynamics context), or nothing"""
    by = {}
    for m in MARKS:
        if m["part"] == name and m.get("label"):
            t = (m.get("color", "red"), m["label"])
            if t not in by.setdefault(m["bar"], []):
                by[m["bar"]].append(t)
    if not by:
        return []
    bars = []
    for k in range(NB):
        txt = " ".join(f'\\with-color #{c} \\box \\bold "{t}"' for c, t in by.get(k + 1, []))
        bars.append(f"s1*{G['bpb']}/{G['unit']}" + (f"^\\markup {{ {txt} }}" if txt else ""))
    return ["  \\new Dynamics \\with { \\override VerticalAxisGroup.staff-affinity = #DOWN } { " + " ".join(bars) + " }"]

D = json.load(open(W / "score/score.json"))
G = D["grid"]
S = G["bpb"] * G["div"]                 # slots per bar
GROUP = G["cell"]                       # slots per beat group: 6 in compound metre, 4 in simple
NB = len(G["bars"]) - 1
SHARP = "c cis d dis e f fis g gis a ais b".split()
FLAT = "c des d es e f ges g as a bes b".split()
key = D["key"] or dict(tonic=0, mode="major")
major_tonic = (key["tonic"] + (3 if key["mode"] == "minor" else 0)) % 12
NAMES = FLAT if major_tonic in (5, 10, 3, 8, 1) else SHARP
LEN = {1: "16", 2: "8", 3: "8.", 4: "4", 6: "4.", 8: "2", 12: "2.", 16: "1"}
DRUM = {35: "bd", 36: "bd", 37: "ss", 38: "sn", 40: "sn", 42: "hh", 44: "hhp", 46: "hho", 49: "cymc", 57: "cymc",
        51: "cymr", 59: "cymr", 53: "rb", 41: "tomfl", 43: "tomfh", 45: "toml", 47: "tomml", 48: "tommh", 50: "tomh"}
KANA = dict(zip("あいうえおかきくけこさしすせそたちつてとなにぬねのはひふへほまみむめもやゆよらりるれろわをん"
                "がぎぐげござじずぜぞだぢづでどばびぶべぼぱぴぷぺぽっー",
                "a i u e o ka ki ku ke ko sa shi su se so ta chi tsu te to na ni nu ne no ha hi fu he ho ma mi mu me mo "
                "ya yu yo ra ri ru re ro wa o n ga gi gu ge go za ji zu ze zo da ji zu de do ba bi bu be bo pa pi pu pe po ' -".split()))
SMALL = dict(zip("ゃゅょぁぃぅぇぉ", "ya yu yo a i u e o".split()))


def romaji(text):
    out = []
    for c in text:
        if c in SMALL and out:                              # きゃ kya, しゃ sha, ふぁ fa
            stem = out[-1][:-1]
            out[-1] = stem + (SMALL[c][-1] if stem in ("sh", "ch", "j") or c not in "ゃゅょ" else SMALL[c])
        else:
            out.append(KANA.get(c, c))
    return "".join(out)


def lyric_lines(name, notes, text):
    """Two Lyrics lines under a sung part: the lyrics as written (kanji and kana; a kanji word stands under its first
    note with an extender over the notes of its reading) and, in small type, the furigana of the kanji."""
    main, ruby = [], []
    for i, (a, _, _) in enumerate(notes):
        t, r = text.get(a, ("", ""))
        nxt = text.get(notes[i + 1][0], ("", "")) if i + 1 < len(notes) else ("", "")
        cont = not nxt[0] and nxt[1]                # the next note sings more of this kanji word
        main.append((f'"{t}"' if t else "_") + (" __" if t and cont else ""))
        ruby.append(f'"{r}"' if r else "_")
    out = [f'  \\new Lyrics \\lyricsto "{name}" {{ {" ".join(main)} }}']
    if any(r != "_" for r in ruby):
        out.append(f'  \\new Lyrics \\with {{ \\override LyricText.font-size = #-3 }} \\lyricsto "{name}" {{ {" ".join(ruby)} }}')
    return out


def ly_pitch(p):
    o = p // 12 - 4
    return NAMES[p % 12] + ("'" * o if o > 0 else "," * -o)


def split(pos, n, sync=False):
    """Cut n slots starting at bar position pos into printable note values that respect the beat groups.
    sync (simple metre): a note exactly one beat long that starts on the half beat is one value, not two tied halves."""
    out = []
    while n:
        if pos % 2:
            v = 1
        elif GROUP == 6:                                    # compound: never cross a dotted-quarter line
            g, room = pos % 6, min(n, 6 - pos % 6)
            v = (12 if pos == 0 and n >= 12 and S == 12 else 6 if g == 0 and n >= 6 else
                 4 if room >= 4 else 3 if g == 0 and room >= 3 else 2 if room >= 2 else 1)
        else:                                               # simple: a value starts on a multiple of itself
            room = min(n, S - pos)
            ok = [x for x in (16, 8, 4, 2, 1) if x <= room and pos % x == 0]
            ok += [x for x in (12, 6, 3) if x <= room and pos % (x // 3 * 4) == 0]
            if sync and pos % 4 == 2 and n == 4 and room >= 4:
                ok.append(4)
            v = max(ok)
        out.append((pos, v))
        pos, n = pos + v, n - v
    return out


def clean_hand(notes):
    """Display only: a played piano hand as it would be written. Notes starting in the same slot are one chord; a
    chord lasts until the hand's next chord or the bar line, whichever is first (the pedal's ring is not written as
    length, so chords no longer overlap and tie into each other), shortened to the nearest written length (LEN).
    A chord released one slot before the next one is written up to it, and a one-slot chord with room is written as
    two slots: a transcribed release is not that exact, and the slot-long rests it leaves are not what was played.
    Longer rests stay. The MIDI and the rendering keep the played lengths."""
    chords = {}
    for a, p, d in notes:
        c = chords.setdefault(a, [set(), 0])
        c[0].add(p)
        c[1] = max(c[1], d)
    on, out = sorted(chords), []
    for i, a in enumerate(on):
        room = min(on[i + 1] - a if i + 1 < len(on) else S, S - a % S)
        d = min(chords[a][1], room)
        if room - d == 1 or (d == 1 and room >= 2):
            d += 1
        d = max(v for v in LEN if v <= d)
        out += [(a, p, d) for p in sorted(chords[a][0])]
    return out


def split_hand(notes):
    """A piano hand as two voices, as a pianist writes it: a note held by the player (the pedal or the finger) for at
    least a beat group past the hand's next onset - a bass under a broken chord, a melody note over moving inner
    notes - goes to a second voice at its played length (up to the next held note and the bar line); the rest are
    written as chords by clean_hand. Notes struck together whose lengths differ by less than a beat group are one
    chord of the longest length. A held note that is neither above nor below everything the other voice plays under
    it would cross that voice: it stays in the chords. -> (chord voice, held voice)"""
    by_on = {}
    for a, p, d in notes:
        by_on.setdefault(a, []).append((p, d))
    notes = []
    for a, c in by_on.items():
        m = max(d for _, d in c)
        notes += [(a, p, m if m - d < GROUP else d) for p, d in c]
    on = sorted(by_on)
    nxt = {a: (on[i + 1] if i + 1 < len(on) else a + S) for i, a in enumerate(on)}
    held = [(a, p, d) for a, p, d in notes if d >= nxt[a] - a + GROUP]
    hs = set(held)
    rest = [n for n in notes if n not in hs]
    hon = sorted({a for a, _, _ in held})
    hnxt = {a: (hon[i + 1] if i + 1 < len(hon) else a + S) for i, a in enumerate(hon)}
    out = []
    for a, p, d in held:
        room = min(d, hnxt[a] - a, S - a % S)
        room = max(v for v in LEN if v <= room)
        under = [q for b, q, _ in rest if a <= b < a + room]
        if under and min(under) < p < max(under):
            rest.append((a, p, d))
        else:
            out.append((a, p, room))
    return clean_hand(rest), sorted(set(out))


def bar_pitches(notes):
    """mean pitch of the notes sounding in each bar (None where there are none)"""
    ps = [[] for _ in range(NB)]
    for a, p, d in notes:
        for k in range(a // S, min((a + d - 1) // S, NB - 1) + 1):
            ps[k].append(p)
    return [sum(x) / len(x) if x else None for x in ps]


def spacers(bar):
    """A bar of the held voice with its rests made invisible (s): only the held notes show."""
    return re.sub(r"(?<![A-Za-z])r(?=\d)", "s", bar.replace("R1*", "s1*"))


def part_music(notes, drum, sync=False):
    """Notes [(start slot, pitch, length)] -> list of bars, each a LilyPond string."""
    by_bar = [[] for _ in range(NB)]
    for a, p, d in notes:
        while d > 0 and a < NB * S:                         # cut at bar lines, remember the tie
            k, pos = divmod(a, S)
            n = min(d, S - pos)
            by_bar[k].append((pos, pos + n, DRUM.get(p, "tomml") if drum else p, d > n))
            a, d = a + n, d - n
    bars = []
    for k, ev in enumerate(by_bar):
        if not ev:
            bars.append(f"R1*{G['bpb']}/{G['unit']}")
            continue
        cuts = sorted({0, S} | {e[0] for e in ev} | {e[1] for e in ev})
        toks = []
        for a, z in zip(cuts, cuts[1:]):
            on = [e for e in ev if e[0] <= a and e[1] >= z]
            ps = sorted({e[2] for e in on}, key=lambda x: (str(type(x)), x))
            pieces = split(a, z - a, sync and bool(ps))
            for i, (pos, v) in enumerate(pieces):
                if not ps:
                    toks.append("r" + LEN[v])
                    continue
                last = i == len(pieces) - 1
                tied = [(not last) or any(e[2] == p and (e[1] > z or (e[1] == z == S and e[3])) for e in on) for p in ps]
                if drum:
                    tied = [False] * len(ps)
                    if i:                                   # a drum hit has no length: rest after the stroke
                        toks.append("r" + LEN[v])
                        continue
                col = {e[2]: mark_color(k, e) for e in on} if MARKS and not drum else {}
                names = [(f"\\tweak color #{col[p]} " if col.get(p) else "") + (p if drum else ly_pitch(p))
                         + ("~" if t and len(ps) > 1 else "") for p, t in zip(ps, tied)]
                body = names[0].rstrip("~") if len(ps) == 1 else "<" + " ".join(names) + ">"
                toks.append(body + LEN[v] + ("~" if len(ps) == 1 and tied[0] else ""))
        bars.append(" ".join(toks))
    return bars


def chord_ly(name, v):
    if name == "N":
        return "r" + LEN[v]
    name, _, bass = name.partition("/")
    n = 2 if len(name) > 1 and name[1] in "#b" else 1
    spell = lambda x: NAMES[("C D EF G A B".index(x[0]) + (x[1:] == "#") - (x[1:] == "b")) % 12]
    qual = {"": "", "m": ":m", "7": ":7", "maj7": ":maj7", "m7": ":m7", "sus4": ":sus4", "sus2": ":sus2",
            "dim": ":dim", "5": ":1.5"}.get(name[n:], "")
    return spell(name[:n]) + LEN[v] + qual + (f"/{spell(bass)}" if bass else "")


def main():
    sec = {s["bar"]: s["label"] for s in D["sections"]}
    cpb = S // GROUP
    chords, marks = [], []
    for k in range(NB):
        chords.append(" ".join(chord_ly(c["main"], GROUP) for c in D["chords"][k * cpb:(k + 1) * cpb]))
        marks.append((f'\\mark \\markup \\box "{sec[k]}" ' if k in sec else "") + f"s1*{G['bpb']}/{G['unit']}")
    mode = "\\" + key["mode"]
    beat = "4." if GROUP == 6 else "4"
    bpm = round(60 / (G["period"] / cpb))
    head = f"\\key {NAMES[key['tonic']]} {mode} \\time {G['bpb']}/{G['unit']}"
    staves = []
    order = sorted(D["parts"], key=lambda n: (n == "drums", "bass" in n, n != "vocal"))
    TEXT = {}                                                # part -> {slot: (text, ruby)}
    if JP_FONT and D.get("lyrics_text"):
        for part, rows in D["lyrics_text"].items():
            TEXT[part] = {a: (t, r) for a, t, r in rows}
    else:                                                    # kana from the notes, as romaji without the font
        for part, key_ in (("vocal", "lyrics"), ("backing vocal", "backing_lyrics")):
            if D.get(key_):
                TEXT[part] = {a: ((t if JP_FONT else romaji(t)) if t.strip("っー") else "", "") for a, t in D[key_]}
    # staff names: an inventory's parts take the vocabulary's English engraving names (Piano / Pno.), the drum part
    # its drum track's; other parts keep their own name and its initials
    ENG, V = {}, instruments.vocab()
    for t in (D.get("inventory") or {}).get("tracks", []):
        e = V.get(t.get("vocab"), {}).get("engrave")
        if e:
            ENG["drums" if V[t["vocab"]].get("family") == "drums" else t["id"]] = e
        for sp in t.get("parts") or []:
            if V.get(sp["id"], {}).get("engrave"):
                ENG[sp["id"]] = V[sp["id"]]["engrave"]
    for name in order:
        notes = D["parts"][name]
        if not notes:
            continue
        drum = name == "drums"
        MARK_PART[0] = name
        staves += mark_staff(name)
        bars = part_music(notes, drum)
        label = name.replace("_", " ")
        short = "".join(w[0] for w in label.split()).upper()
        if name in ENG:
            label, short = ENG[name]
        body = " |\n    ".join(f"{b}  % {k + 1}" for k, b in enumerate(bars))
        low = sum(n[1] < 55 for n in notes) / len(notes)   # share below G3 / from E4 up
        high = sum(n[1] >= 64 for n in notes) / len(notes)
        if not drum and name not in TEXT and ("piano" in name or (low >= 0.15 and high >= 0.15 and "guitar" not in name)):
            # grand staff (piano, or a part wide enough to need both clefs; guitar keeps its single treble_8 staff): middle C and up on the treble staff
            hands = [("treble", split_hand([n for n in notes if n[1] >= 60])),
                     ("bass", split_hand([n for n in notes if n[1] < 60]))]
            two = []
            for _, (hand_chords, held) in hands:
                b1 = part_music(hand_chords, False, True)
                if not held:
                    two.append(" |\n      ".join(f"{b}  % {k + 1}" for k, b in enumerate(b1)))
                    continue
                # per bar: the held voice goes above or below the chords by pitch; a bar without held notes is one voice
                b2 = [spacers(b) for b in part_music(held, False, True)]
                m1, m2 = bar_pitches(hand_chords), bar_pitches(held)
                v1, v2 = [], []
                for k in range(NB):
                    if m2[k] is None:
                        v1.append("\\oneVoice " + b1[k])
                        v2.append(b2[k])
                    else:
                        up = m1[k] is not None and m2[k] > m1[k]   # held notes above the chords
                        v1.append(("\\voiceTwo " if up else "\\voiceOne ") + b1[k])
                        v2.append(("\\voiceOne " if up else "\\voiceTwo ") + b2[k])
                t1 = " |\n      ".join(f"{b}  % {k + 1}" for k, b in enumerate(v1))
                t2 = " |\n      ".join(v2)
                # newlines before the braces: each bar ends with a "% n" comment
                two.append(f"<< {{ {t1}\n      }}\n      \\new Voice {{ {t2}\n      }} >>")
            staves.append(f'  \\new PianoStaff \\with {{ instrumentName = "{label}" shortInstrumentName = "{short}" }} <<\n'
                          + "\n".join(f'    \\new Staff {{\n      \\clef {c} {head}\n      {t} |\n    }}'
                                       for (c, _), t in zip(hands, two)) + "\n  >>")
        elif drum:
            staves.append(f'  \\new DrumStaff \\with {{ instrumentName = "{label}" shortInstrumentName = "{short}" }} '
                          f'\\drummode {{\n    \\time {G["bpb"]}/{G["unit"]}\n    {body} |\n  }}')
        else:
            ps = sorted(p for _, p, _ in notes)
            med = ps[len(ps) // 2]
            clef = "bass" if med < 52 else '"treble_8"' if med < 62 else "treble"
            voice = f'\\new Voice = "{name}" ' if name in TEXT else ""
            staves.append(f'  \\new Staff \\with {{ instrumentName = "{label}" shortInstrumentName = "{short}" }} '
                          f'{voice}{{\n    \\clef {clef} {head}\n    {body} |\n  }}')
            if name in TEXT:
                staves += lyric_lines(name, notes, TEXT[name])
    font = (f'#(ly:font-config-add-directory "{FONTS}/")\n' if JP_FONT else "")
    meta = json.load(open(W / "meta.json", encoding="utf-8")) if (W / "meta.json").exists() else {}
    title = meta.get("title") if JP_FONT else None
    title, artist = (title or W.name), (meta.get("artist", "") if JP_FONT or meta.get("artist", "").isascii() else "")
    jp = (lambda t, size=0: f'\\markup \\override #\'(font-name . "{JP_FONT}") \\fontsize #{size} "{t}"') if JP_FONT else \
        (lambda t, size=0: f'"{t}"')
    lyr = f'\\context {{ \\Lyrics \\override LyricText.font-name = "{JP_FONT}" }}' if JP_FONT else ""
    ly = f'''\\version "2.24.0"
\\header {{ title = {jp(title, 3)} subtitle = {jp(artist)} subsubtitle = "transcription (automatic, unedited)" tagline = ##f }}
\\paper {{ #(set-paper-size "a4" 'landscape) indent = 32\\mm short-indent = 10\\mm }}
#(set-global-staff-size 14)
{font}\\score {{
  <<
  \\new ChordNames {{ \\set chordChanges = ##t \\chordmode {{
    {" | ".join(chords)} |
  }} }}
  \\new Dynamics {{ \\tempo {beat} = {bpm}
    {" ".join(marks)}
  }}
{chr(10).join(staves)}
  >>
  \\layout {{
    \\context {{ \\Score \\override BarNumber.break-visibility = ##(#f #t #t) barNumberVisibility = #(every-nth-bar-number-visible 4) }}
    \\context {{ \\Staff \\RemoveEmptyStaves }}
    \\context {{ \\DrumStaff \\RemoveEmptyStaves }}
    {lyr}
  }}
}}
'''
    out = W / ("score/score_marked" if MARKS else "score/score")
    out.with_suffix(".ly").write_text(ly)
    r = subprocess.run([str(LILYPOND), "-dno-point-and-click", "-o", str(out), str(out.with_suffix(".ly"))],
                       capture_output=True, text=True)
    log = W / ("score/engrave_marked.log" if MARKS else "score/engrave.log")
    log.write_text(r.stderr)
    bad = [l for l in r.stderr.splitlines() if "error" in l.lower() or "warning" in l.lower()]
    print(f"lilypond exit {r.returncode}, {len(bad)} warnings/errors (score/{log.name})")
    for l in bad[:15]:
        print("  ", l[:200])
    print("wrote", out.with_suffix(".pdf"))


if __name__ == "__main__":
    main()
