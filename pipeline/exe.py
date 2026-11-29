"""Where the external programs are: LilyPond, ffmpeg, FluidSynth, sfizz_render.

Looked up in this order: an environment variable (LILYPOND, FFMPEG, FLUIDSYNTH, SFIZZ_RENDER) holding the path,
then third_party/bin/ (where setup.sh puts them), then PATH.
"""
import os
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BIN = ROOT / "third_party" / "bin"


def exe(name):
    env = os.environ.get(name.upper().replace("-", "_"))
    if env:
        return Path(env)
    if (BIN / name).exists():
        return BIN / name
    found = shutil.which(name)
    return Path(found) if found else BIN / name   # a missing program fails when it is run, naming this path


LILYPOND = exe("lilypond")
FFMPEG = exe("ffmpeg")
FLUIDSYNTH = exe("fluidsynth")
SFIZZ = exe("sfizz_render")
