"""Assemble the violin-and-piano arrangement and produce scores, MIDI and audio.

Usage: .venv-mir/bin/python pipeline/duo_build.py work/<name> [--no-audio] [--balance DB]
       .venv-mir/bin/python pipeline/duo_build.py work/<name> --sections     the song's sections as bar ranges (JSON)
Reads   duo/sections/*.ly (three blocks VN / RH / LH, see pipeline/llm/duo_guide.md and tools/duo_check.py),
        duo/header.ly if present (title, \\paper settings)
Writes  duo/duo.ly; duo/duo.pdf (the piano player's score: small violin staff over the piano) and duo/violin.pdf
        (the violin part); duo/duo.midi (LilyPond's, steady tempo); duo/duo_sync.mid (tracks "violin" and "piano"
        on the song's own bar times, the violin's dynamics also as CC1); duo/duo_sync.mp3 and duo/compare.mp3
        (original left, duo right) via pipeline/render.py --dynamics; duo/duo_hands.mid (same timing, tracks "violin",
        "right hand", "left hand": for the falling-notes video, one colour per part; not rendered).
--balance: level of the violin against the piano in dB (default +2: a violin sits a little above its accompaniment)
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
from duo_check import MIDI, blocks, glob, staves  # noqa: E402
from piano_check import LILYPOND  # noqa: E402

W = pb.W
P = W / "duo"
D = pb.D


def assemble():
    secs = []
    for f in (P / "sections").glob("*.ly"):
        text = f.read_text(encoding="utf-8")
        m = re.search(r"%%\s*bars\s+(\d+)\s*-\s*(\d+)", text)
        secs.append((int(m.group(1)), int(m.group(2)), f.name, *blocks(text)))
    secs.sort()
    if not secs:
        sys.exit(f"no section files in {P / 'sections'}")
    for (a, b, f, *_), (c, d, g, *_) in zip(secs, secs[1:]):
        if c != b + 1:
            print(f"WARNING: {f} ends at bar {b}, {g} starts at bar {c}")
    head = (P / "header.ly").read_text(encoding="utf-8") if (P / "header.ly").exists() else \
        pb.header("for violin and piano")
    part = lambda k: "\n".join(f"  % {s[2]}\n  {s[k]}" for s in secs)
    g = glob(D, secs[0][0])
    full = staves("\\violin", "\\right", "\\left", g, small_violin=True)
    ly = f"""\\version "2.24.0"
{head}
violin = {{
{part(3)}
}}
right = {{
{part(4)}
}}
left = {{
{part(5)}
}}
\\book {{
  \\score {{
{full}
    \\layout {{ }}
    {MIDI}
  }}
}}
\\book {{
  \\bookOutputName "violin"
  \\score {{
    \\new Staff \\with {{ instrumentName = "Violin" }} {{ {g} \\compressMMRests \\violin }}
    \\layout {{ }}
  }}
}}
"""
    (P / "duo.ly").write_text(ly, encoding="utf-8")
    return secs[0][0]


def expression(m):
    """one CC1 per violin note from its velocity, so that the written dynamics and hairpins are heard on libraries
    whose loudness follows CC1 rather than velocity (the VPO/SFZ violins; render.py moves it to CC11, expression,
    for a General MIDI SoundFont, where CC1 would be vibrato depth)"""
    for inst in m.instruments:
        if inst.name != "violin":
            continue
        cc = {}
        for n in inst.notes:
            cc[n.start] = max(cc.get(n.start, 0), int(min(127, max(40, 70 + (n.velocity - 57) * 0.8))))
        inst.control_changes += [miditoolkit.ControlChange(1, v, t) for t, v in cc.items()]
        inst.control_changes.sort(key=lambda c: c.time)


def main():
    if "--sections" in sys.argv:
        print(json.dumps(pb.sections()))
        return
    bal = float(sys.argv[sys.argv.index("--balance") + 1]) if "--balance" in sys.argv else 2.0
    first = assemble()
    r = subprocess.run([str(LILYPOND), "-dno-point-and-click", "-o", str(P / "duo"), str(P / "duo.ly")],
                       capture_output=True, text=True)
    (P / "lilypond.log").write_text(r.stderr)
    warn = [l for l in r.stderr.splitlines() if re.search(r"warning|error", l, re.I)]
    print(f"lilypond exit {r.returncode}, {len(warn)} warnings/errors (duo/lilypond.log)")
    if r.returncode:
        sys.exit(1)
    m = pb.sync_midi(first, src=next(P.glob("duo.mid*")), dst=P / "duo_sync.mid",
                     tracks=(("vn", "violin", 40), ("", "piano", 0)))
    expression(m)
    m.dump(str(P / "duo_sync.mid"))
    pb.sync_midi(first, src=next(P.glob("duo.mid*")), dst=P / "duo_hands.mid",
                 tracks=(("vn", "violin", 40), ("rh", "right hand", 0), ("lh", "left hand", 0), ("", "piano", 0)))
    if "--no-audio" not in sys.argv:
        subprocess.run([sys.executable, ROOT / "pipeline/render.py", W, P / "duo_sync.mid", "--dynamics",
                        "--gain", f"violin={bal}"], check=True)
    print("wrote", P / "duo.pdf", P / "violin.pdf", P / "duo_sync.mid",
          "" if "--no-audio" in sys.argv else P / "compare.mp3")


if __name__ == "__main__":
    main()
