"""Assemble the arrangement for strings and piano (piano trio, quartet, quintet) and produce scores, MIDI and audio.

Usage: .venv-mir/bin/python pipeline/chamber_build.py work/<name> [--no-audio] [--gain NAME=DB ...]
       .venv-mir/bin/python pipeline/chamber_build.py work/<name> --sections     the song's sections as bar ranges (JSON)
Reads   chamber/sections/*.ly (one block per staff, see pipeline/llm/chamber_guide.md and tools/chamber_check.py),
        chamber/header.ly if present (title, \\paper settings)
Writes  chamber/chamber.ly; chamber/chamber.pdf (the full score, which is also the pianist's part) and one part per
        string instrument (chamber/violin1.pdf ...); chamber/chamber.midi (LilyPond's, steady tempo);
        chamber/chamber_sync.mid (one track per instrument on the song's own bar times, the strings shaped by
        pipeline/bow.py: continuous dynamics, legato overlaps, onsets a little apart); chamber/chamber_sync.mp3 and chamber/compare.mp3 (original left, arrangement right) via
        pipeline/render.py --dynamics --room chamber (the players seated in a recital hall; --dry: without the room).
--gain: level of an instrument in dB against the defaults below (track names: "violin 1", "violin 2", "violin",
        "viola", "cello", "piano"), passed on to render.py
--rubato: the tempo breathes with the tune's phrases (pipeline/bow.py rubato; compare.mp3 then drifts from the
        song), the last note of each phrase is held up to the next one and every part follows the arch of the phrase.
        Without it the piece is in the song's time bar by bar, as written, with a ritardando at the very end only
--strings gm: the strings from the General MIDI SoundFont (MuseScore_General.sf2: one bowed sound per instrument, no
        plucked or short notes of their own) instead of the Virtual Playing Orchestra solo strings
"""
import json
import re
import subprocess
import sys
from pathlib import Path

import miditoolkit

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "pipeline"))
import piano_build as pb  # noqa: E402  (reads work/<name> from sys.argv[1], as this script does)
from chamber_check import INST, MIDI, ORDER, VAR, blocks, check, glob, staves  # noqa: E402
from piano_check import load_midi  # noqa: E402
from bow import balance, bowed, hold_ends, phrase_ends, rubato, shape, tune_line  # noqa: E402
from piano_check import LILYPOND  # noqa: E402

W = pb.W
P = W / "chamber"
D = pb.D
# tag: (track name, General MIDI program, file name of the part)
TRACK = {"VN": ("violin", 40, "violin"), "VN1": ("violin 1", 40, "violin1"), "VN2": ("violin 2", 40, "violin2"),
         "VA": ("viola", 41, "viola"), "VC": ("cello", 42, "cello"), "RH": ("piano", 0, None), "LH": ("piano", 0, None)}
# solo strings from one General MIDI SoundFont (render.py's violin), so that the four sound like one group;
# levels in dB against render.py's own: the lower strings and the piano a little under the first violin
SF2 = ROOT / "soundlib/musescore-general/MuseScore_General.sf2"
LEVEL = {"viola": 6, "cello": 6, "piano": -3}   # render.py has viola and cello at -6: the four strings equal, the piano under them
# the default strings: the solo strings of Virtual Playing Orchestra 3 (real recordings, one patch per way of playing:
# sustained with soft and loud samples blended by CC1, staccato, pizzicato); render.py adjusts the patches
VPO = ROOT / "soundlib" / "Virtual-Playing-Orchestra3" / "Strings"
VPO_NAME = {"violin 1": "1st-violin", "violin": "1st-violin", "violin 2": "2nd-violin", "viola": "viola", "cello": "cello"}
PIZZ = 45   # General MIDI pizzicato strings: the program the notes between "pizz." and "arco" get in LilyPond's MIDI
MARK = re.compile(r"""((?:<[^<>]*>|\b[a-g](?:is|es|s)*[',]*)[0-9.]*(?:\\[a-zA-Z]+|[-_^][.>\-]|~|\(|\))*)\^"(pizz\.|arco)\"""")
DYN = ["ppp", "pp", "p", "mp", "mf", "f", "ff", "fff"]
EV = re.compile(r"\\(ppp|pp|p|mp|mf|f|ff|fff|<|>|!|cresc|decresc|dim)(?![a-zA-Z])")


def targets(x):
    """A hairpin that ends without a dynamic mark gets one for the MIDI only (tagged, left out of the print), a step from where it began: LilyPond's MIDI
    otherwise moves it by a quarter of the whole range (mp < arrives near fff)."""
    cur, hair, out = 3, 0, []
    for w in re.split(r"(\s+)", x):
        named = any(e.group(1) in DYN for e in EV.finditer(w))
        res, at = "", 0
        for e in EV.finditer(w):
            k = e.group(1)
            add = ""
            if k in DYN:
                cur, hair = DYN.index(k), 0
            else:
                if hair and not named:
                    cur = max(0, min(len(DYN) - 1, cur + hair))
                    add = f"-\\tag #'heard \\{DYN[cur]}"
                hair = 0 if k == "!" else 1 if k in ("<", "cresc") else -1
            res += w[at:e.end()] + add if k == "!" else w[at:e.start()] + add + e.group(0)
            at = e.end()
        out.append(res + w[at:])
    return "".join(out)


PRINT = "\\removeWithTag #'heard \\"   # before a variable in the printed scores
NAMES = {2: "piano trio", 3: "piano quartet", 4: "piano quintet"}


def assemble():
    secs = []
    for f in (P / "sections").glob("*.ly"):
        text = f.read_text(encoding="utf-8")
        m = re.search(r"%%\s*bars\s+(\d+)\s*-\s*(\d+)", text)
        secs.append((int(m.group(1)), int(m.group(2)), f.name, blocks(text)))
    secs.sort()
    if not secs:
        sys.exit(f"no section files in {P / 'sections'}")
    tags = list(secs[0][3])
    G = D["grid"]
    full = []
    for i, s in enumerate(secs):
        if list(s[3]) != tags:
            sys.exit(f"{s[2]} has the staves {list(s[3])}, {secs[0][2]} has {tags}")
        if i and s[0] != secs[i - 1][1] + 1:
            n = s[0] - secs[i - 1][1] - 1
            print(f"WARNING: {secs[i - 1][2]} ends at bar {secs[i - 1][1]}, {s[2]} starts at bar {s[0]}" +
                  (f": {n} bars of rest in between (sections not written yet)" if n > 0 else ""))
            if n > 0:   # keep the bar numbers and the timing of what follows
                full.append((0, 0, "not written", {t: f"R1*{G['bpb']}/{G['unit']}*{n}" for t in tags}))
        full.append(s)
    first, secs = secs[0][0], full
    strs = [t for t in tags if INST[t][5]]
    head = (P / "header.ly").read_text(encoding="utf-8") if (P / "header.ly").exists() else \
        pb.header("for " + NAMES.get(len(strs), "strings and piano"))
    g = glob(D, first)
    # "pizz." and "arco" also switch the staff's MIDI instrument, so that the plucked notes can be told apart
    midi = lambda t, x: MARK.sub(lambda g: f'\\set Staff.midiInstrument = "{"pizzicato strings" if g.group(2) == "pizz." else INST[t][4]}" '
                                           f'{g.group(1)}^"{g.group(2)}"', x) if INST[t][5] else x
    var = "\n".join(f"{VAR[t]} = {{\n" + targets("\n".join(f"  % {s[2]}\n  {midi(t, s[3][t])}" for s in secs)) + "\n}" for t in tags)
    part = lambda t: f"""\\book {{
  \\bookOutputName "{TRACK[t][2]}"
  \\score {{
    \\new Staff \\with {{ instrumentName = "{INST[t][1]}" }} {{ {g} \\clef {INST[t][3]} \\compressMMRests \\removeWithTag #'heard \\{VAR[t]} }}
    \\layout {{ }}
  }}
}}"""
    ly = f"""\\version "2.24.0"
{head}
{var}
\\book {{
  \\score {{
{staves({t: PRINT + VAR[t] for t in tags}, g)}
    \\layout {{ #(layout-set-staff-size 15) }}
  }}
  \\score {{
{staves({t: chr(92) + VAR[t] for t in tags}, g)}
    {MIDI}
  }}
}}
{chr(10).join(part(t) for t in strs)}
"""
    (P / "chamber.ly").write_text(ly, encoding="utf-8")
    return first, tags


def main():
    if "--sections" in sys.argv:
        print(json.dumps(pb.sections(8)))
        return
    first, tags = assemble()
    r = subprocess.run([str(LILYPOND), "-dno-point-and-click", "-o", str(P / "chamber"), str(P / "chamber.ly")],
                       capture_output=True, text=True)
    (P / "lilypond.log").write_text(r.stderr)
    warn = [l for l in r.stderr.splitlines() if re.search(r"warning|error", l, re.I)]
    print(f"lilypond exit {r.returncode}, {len(warn)} warnings/errors (chamber/lilypond.log)")
    if r.returncode:
        sys.exit(1)
    tracks = tuple((INST[t][0] + ":", TRACK[t][0], TRACK[t][1]) for t in tags) + (("", "piano", 0),)
    src = next(P.glob("chamber.mid*"))
    m = pb.sync_midi(first, src=src, dst=P / "chamber_sync.mid", tracks=tracks)
    gm = "--strings" in sys.argv and sys.argv[sys.argv.index("--strings") + 1] == "gm"
    # plucked notes (LilyPond gave them the pizzicato program) go to a track of their own, "<name> pizz"
    raw = miditoolkit.MidiFile(str(src))
    shift = raw.ticks_per_beat * 4 * D["grid"]["bpb"] // D["grid"]["unit"] if D["grid"]["bars"][first - 1] > 0 else 0
    for i in raw.instruments:
        if i.program != PIZZ:
            continue
        nm = next(t[1] for t in tracks if (i.name or "").startswith(t[0]))
        inst = next(x for x in m.instruments if x.name == nm)
        keys = {(n.start + shift, n.pitch) for n in i.notes}
        pz = miditoolkit.Instrument(program=PIZZ, name=f"{nm} pizz")
        pz.notes = [n for n in inst.notes if (n.start, n.pitch) in keys]
        for n in pz.notes:
            n.velocity = 86 if not gm else n.velocity
        inst.notes = [n for n in inst.notes if (n.start, n.pitch) not in keys]
        m.instruments.append(pz)
        print(f"  {nm}: {len(pz.notes)} plucked notes")
    # the part that carries the tune in a bar (as tools/chamber_check.py finds it) is brought out, the others held back
    G = D["grid"]
    parts = load_midi(src, first, G, [(INST[t][0], t) for t in tags])
    last = max(int(e) for ns in parts.values() for _, e, *_ in ns) // (G["bpb"] * G["div"]) + 1
    carrier = check(D, parts, (first, min(last, len(G["bars"]) - 1)))[2]
    name = {t: TRACK[t][0] for t in tags}
    bar_t = raw.ticks_per_beat * 4 * G["bpb"] // G["unit"]

    def role(track, k):
        who = {name[t] for t in carrier.get(first + k - shift // bar_t, [])}
        return None if not who else "tune" if track in who else "under"
    (P / "tune.json").write_text(json.dumps({str(b): sorted({name[t] for t in ts}) for b, ts in sorted(carrier.items()) if ts}))
    # the tune's phrases, from the song's sung line where there is one (bar times as in the synced MIDI), else from
    # the top line of the parts that carry the tune
    S = G["bpb"] * G["div"]
    tick = lambda slot: (slot - (first - 1) * S) * bar_t // S + shift
    sung = [(tick(s), tick(s + d)) for s, _, d in D["parts"].get("vocal", []) if s >= (first - 1) * S]
    phrases = phrase_ends(sung or tune_line(m, role, bar_t), m.ticks_per_beat, bar_t)
    free = "--rubato" in sys.argv
    if free:
        print(f"  {len(phrases)} phrases of the tune")
        hold_ends(m, phrases, role, bar_t)
        rubato(m, phrases, [(s["bar"] - first) * bar_t + shift for s in D["sections"] if s["bar"] > first])
    else:
        rubato(m, phrases[-1:])
    bowed(m, perf=not gm)
    balance(m, role, bar_t, perf=not gm)
    if free:
        shape(m, phrases)
    m.dump(str(P / "chamber_sync.mid"))
    if "--no-audio" not in sys.argv:
        level = dict(LEVEL)
        argv = sys.argv[:]
        while "--gain" in argv:
            i = argv.index("--gain")
            k, v = argv[i + 1].split("=")
            level[k.lower()] = level.get(k.lower(), 0) + float(v)
            del argv[i:i + 2]
        cmd = [sys.executable, ROOT / "pipeline/render.py", W, P / "chamber_sync.mid", "--dynamics",
               "--together", ",".join(sorted({TRACK[t][0] for t in tags if INST[t][5]}))] + \
            ([] if "--dry" in sys.argv else ["--room", "chamber"])
        names = sorted({TRACK[t][0] for t in tags if INST[t][5]}, key=len, reverse=True)   # "violin 1" before "violin"
        for k in names:
            if gm:
                cmd += ["--lib", f"{k}={SF2}"]
            else:
                v = VPO / f"{VPO_NAME[k]}-SOLO-PERF"
                cmd += ["--lib", f"{k} pizz={v}-pizzicato.sfz", "--lib", f"{k} stac={v}-staccato.sfz", "--lib", f"{k}={v}.sfz"]
        for k, v in level.items():
            cmd += ["--gain", f"{k}={v}"]
        subprocess.run(cmd, check=True)
    print("wrote", P / "chamber.pdf", *(P / f"{TRACK[t][2]}.pdf" for t in tags if TRACK[t][2]), P / "chamber_sync.mid",
          "" if "--no-audio" in sys.argv else P / "compare.mp3")


if __name__ == "__main__":
    main()
