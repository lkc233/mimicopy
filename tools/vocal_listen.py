"""Listening file for the vocal part: the vocal stem on the left, the transcribed vocal notes on the right.

Usage: .venv-mir/bin/python tools/vocal_listen.py work/<name> [out prefix] [--backing | --part <name>]     default: work/<name>/vocal_ab/E_lyrics
  --backing: the "backing vocal" track against sep/backing.wav instead of the lead line against sep/vocals.wav
  --part bass (guitar, ...): that instrument track, in its own sound, against its stem sep/sw/<stem>.wav -> <prefix>_vs_<part>.mp3
Takes the vocal track of score/score.mid (after pipeline/score.py), writes <prefix>.mid, renders it with
pipeline/render.py (piano) and writes <prefix>_vs_vocal.mp3, as long as the stem.
"""
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "pipeline"))
from exe import FFMPEG  # noqa: E402

import miditoolkit

ROOT = Path(__file__).resolve().parent.parent
back = "--backing" in sys.argv
argv = sys.argv[1:]
part = None
if "--part" in argv:
    i = argv.index("--part")
    part = argv[i + 1]
    del argv[i:i + 2]
args = [a for a in argv if a != "--backing"]
W = Path(args[0]).resolve()
out = Path(args[1]).resolve() if len(args) > 1 else W / "vocal_ab/E_lyrics"
out.parent.mkdir(exist_ok=True)
m = miditoolkit.MidiFile(str(W / "score/score.mid"))
track = part or ("backing vocal" if back else "vocal")
m.instruments = [i for i in m.instruments if i.name == track]
m.dump(f"{out}.mid")
subprocess.run([sys.executable, ROOT / "pipeline/render.py", W, f"{out}.mid"], check=True)
stem = W / ((f"sep/sw/{part}.wav" if (W / f"sep/sw/{part}.wav").exists() else "sep/sw/other.wav") if part else
             "sep/backing.wav" if back else "sep/vocals.wav")
suffix = f"_vs_{part}" if part else "_vs_vocal"
mono = "pan=mono|c0=0.5*c0+0.5*c1"
subprocess.run([FFMPEG, "-y", "-loglevel", "error", "-i", stem, "-i", f"{out}.wav", "-filter_complex",
                f"[0:a]{mono}[a];[1:a]{mono},apad[b];[a][b]amerge=inputs=2[o]", "-map", "[o]", "-b:a", "192k",
                f"{out}{suffix}.mp3"], check=True)
for f in (f"{out}.wav", f"{out}.mp3", out.parent / "compare.mp3"):   # by-products of render.py
    Path(f).unlink(missing_ok=True)
print("wrote", f"{out}{suffix}.mp3")
