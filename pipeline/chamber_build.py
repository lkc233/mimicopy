"""Assemble the arrangement for strings and piano (piano trio, quartet, quintet) and produce scores, MIDI and audio.

Usage: .venv-mir/bin/python pipeline/chamber_build.py work/<name> [--no-audio] [--gain NAME=DB ...]
       .venv-mir/bin/python pipeline/chamber_build.py work/<name> --sections     the song's sections as bar ranges (JSON)
Reads   chamber/sections/*.ly (one block per staff, see pipeline/llm/chamber_guide.md and tools/chamber_check.py),
        chamber/header.ly if present (title, \\paper settings)
Writes  chamber/chamber.ly; chamber/chamber.pdf (the full score, which is also the pianist's part) and one part per
        string instrument (chamber/violin1.pdf ...); chamber/chamber.midi (LilyPond's, steady tempo);
        chamber/chamber_sync.mid (one track per instrument on the song's own bar times, the strings' dynamics also
        as CC1); chamber/chamber_sync.mp3 and chamber/compare.mp3 (original left, arrangement right) via
        pipeline/render.py --dynamics.
--gain: level of an instrument in dB against the defaults below (track names: "violin 1", "violin 2", "violin",
        "viola", "cello", "piano"), passed on to render.py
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
from chamber_check import INST, MIDI, ORDER, VAR, blocks, glob, staves  # noqa: E402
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
LEVEL = {"violin 2": -3, "viola": 3, "cello": 4, "piano": -1}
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
    var = "\n".join(f"{VAR[t]} = {{\n" + "\n".join(f"  % {s[2]}\n  {s[3][t]}" for s in secs) + "\n}" for t in tags)
    part = lambda t: f"""\\book {{
  \\bookOutputName "{TRACK[t][2]}"
  \\score {{
    \\new Staff \\with {{ instrumentName = "{INST[t][1]}" }} {{ {g} \\clef {INST[t][3]} \\compressMMRests \\{VAR[t]} }}
    \\layout {{ }}
  }}
}}"""
    ly = f"""\\version "2.24.0"
{head}
{var}
\\book {{
  \\score {{
{staves({t: chr(92) + VAR[t] for t in tags}, g)}
    \\layout {{ #(layout-set-staff-size 15) }}
    {MIDI}
  }}
}}
{chr(10).join(part(t) for t in strs)}
"""
    (P / "chamber.ly").write_text(ly, encoding="utf-8")
    return first, tags


def expression(m):
    """one CC1 per string note from its velocity, so that the written dynamics and hairpins are heard (render.py
    moves it to CC11, expression, for a General MIDI SoundFont)"""
    for inst in m.instruments:
        if inst.name == "piano":
            continue
        cc = {}
        for n in inst.notes:
            cc[n.start] = max(cc.get(n.start, 0), int(min(127, max(40, 70 + (n.velocity - 57) * 0.8))))
        inst.control_changes += [miditoolkit.ControlChange(1, v, t) for t, v in cc.items()]
        inst.control_changes.sort(key=lambda c: c.time)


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
    m = pb.sync_midi(first, src=next(P.glob("chamber.mid*")), dst=P / "chamber_sync.mid", tracks=tracks)
    expression(m)
    m.dump(str(P / "chamber_sync.mid"))
    if "--no-audio" not in sys.argv:
        level = dict(LEVEL)
        argv = sys.argv[:]
        while "--gain" in argv:
            i = argv.index("--gain")
            k, v = argv[i + 1].split("=")
            level[k.lower()] = level.get(k.lower(), 0) + float(v)
            del argv[i:i + 2]
        cmd = [sys.executable, ROOT / "pipeline/render.py", W, P / "chamber_sync.mid", "--dynamics"]
        for k in ("viola", "cello"):
            cmd += ["--lib", f"{k}={SF2}"]
        for k, v in level.items():
            cmd += ["--gain", f"{k}={v}"]
        subprocess.run(cmd, check=True)
    print("wrote", P / "chamber.pdf", *(P / f"{TRACK[t][2]}.pdf" for t in tags if TRACK[t][2]), P / "chamber_sync.mid",
          "" if "--no-audio" in sys.argv else P / "compare.mp3")


if __name__ == "__main__":
    main()
