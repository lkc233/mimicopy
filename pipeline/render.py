"""Render a score MIDI with real-recording sample libraries (SFZ + sfizz_render).

Usage: .venv-mir/bin/python pipeline/render.py work/<name> [file.mid] [--dynamics] [--gain NAME=DB ...]
  default file: score/score.mid
  --dynamics: keep the MIDI's velocities, pedal and expression (a written arrangement); without it a transcription,
  which has no dynamics, gets a light metric accent instead
  --gain violin=2: change the level of the tracks whose name contains NAME (dB, added to LIB's level)
  --lib violin=soundlib/iowa.violin/violin.sfz: use another library for the tracks whose name contains NAME
Writes next to the MIDI: <stem>.wav, <stem>.mp3, and compare.mp3 (original left, rendering right).

One track per MIDI instrument (all rendered in parallel), each through the library chosen from its name (LIB below),
levelled to the given loudness and mixed. Libraries live in soundlib/ (not in git):
  SalamanderGrandPiano (CC BY 3.0), Karoryfer Emilyguitar / Growlybass / Big Rusty Drums (CC0),
  musescore-general/MuseScore_General.sf2 (MIT, rendered with FluidSynth) and Virtual Playing Orchestra 3 (free).
setup.sh downloads them; sfizz_render, FluidSynth and ffmpeg are found as in pipeline/exe.py.
"""
import subprocess
import sys
import tempfile
from pathlib import Path

import miditoolkit
import numpy as np
import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parent))
from exe import FFMPEG, FLUIDSYNTH, SFIZZ  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
LIBS = ROOT / "soundlib"
SR = 48000
# first key found in the track name wins: (library file, level in dB relative to the lead)
LIB = [
    ("drums", (LIBS / "karoryfer.big-rusty-drums/Programs/01-full.sfz", -5)),
    ("bass", (LIBS / "karoryfer.growlybass/growlybass_clean.sfz", -4)),
    ("guitar", (LIBS / "karoryfer.emilyguitar/emily_clean.sfz", -7)),
    ("piano", (LIBS / "SalamanderGrandPiano/Salamander Grand Piano V3.sfz", 0)),
    # a sung line has no usable free sample set; a piano gives each note a clear attack and pitch for checking
    ("vocal", (LIBS / "SalamanderGrandPiano/Salamander Grand Piano V3.sfz", 0)),
    # solo violin: the violin of MuseScore 3's MuseScore_General.sf2 (MIT; FluidSynth), chosen by ear over the
    # No Budget Orchestra, VSCO 2 CE and Iowa MIS violins (tools/make_violin_sfz.py builds the latter two)
    ("violin", (LIBS / "musescore-general/MuseScore_General.sf2", 0)),
    ("string", (LIBS / "musescore-general/MuseScore_General.sf2", 0)),   # string section: GM String Ensemble
    ("", (LIBS / "SalamanderGrandPiano/Salamander Grand Piano V3.sfz", -6)),  # anything else
    ("cello", (LIBS / "Virtual-Playing-Orchestra3/Strings/cello-SEC-sustain.sfz", -6)),
    ("viola", (LIBS / "Virtual-Playing-Orchestra3/Strings/viola-SEC-sustain.sfz", -6)),
]


def rms_db(x):
    """Level of the loudest parts: RMS over the 400 ms windows above the median."""
    w = SR * 4 // 10
    e = np.array([np.mean(x[i:i + w] ** 2) for i in range(0, max(1, len(x) - w), w)])
    e = e[e >= np.median(e)]
    return 10 * np.log10(e.mean() + 1e-12)


def main():
    dyn = "--dynamics" in sys.argv
    argv = [a for a in sys.argv if a != "--dynamics"]
    extra, libs = {}, {}
    while "--lib" in argv:
        i = argv.index("--lib")
        k, v = argv[i + 1].split("=", 1)
        libs[k.lower()] = Path(v).resolve()
        del argv[i:i + 2]
    while "--gain" in argv:
        i = argv.index("--gain")
        k, v = argv[i + 1].split("=")
        extra[k.lower()] = float(v)
        del argv[i:i + 2]
    W = Path(argv[1]).resolve()
    mid = Path(argv[2]).resolve() if len(argv) > 2 else W / "score/score.mid"
    m = miditoolkit.MidiFile(str(mid))
    bar = m.ticks_per_beat * 4 * m.time_signature_changes[0].numerator // m.time_signature_changes[0].denominator
    tmp = Path(tempfile.mkdtemp())
    jobs = []   # (name, sfz, gain, n notes, wav): one sfizz_render per track, all run at the same time
    for k, inst in enumerate(m.instruments):
        name = "drums" if inst.is_drum else (inst.name or "").lower()
        sfz, gain = next(v for key, v in LIB if key in name)
        gain += sum(v for k, v in extra.items() if k in name)
        sfz = next((v for k, v in libs.items() if k in name), sfz)
        if not sfz.exists():
            sys.exit(f"missing sample library: {sfz}")
        one = miditoolkit.MidiFile(ticks_per_beat=m.ticks_per_beat)
        one.tempo_changes, one.time_signature_changes = m.tempo_changes, m.time_signature_changes
        t = miditoolkit.Instrument(program=0, is_drum=False, name=name)
        # the transcription carries no dynamics: a light metric accent keeps it from sounding flat
        if dyn:
            t.notes, t.control_changes = inst.notes, inst.control_changes
        elif "vocal" in name:   # a sung line: even, or every bar's downbeat jumps out of the phrase
            t.notes = [miditoolkit.Note(88, n.pitch, n.start, n.end) for n in inst.notes]
        else:
            t.notes = [miditoolkit.Note(min(127, 84 + (10 if n.start % bar == 0 else 4 if n.start % (bar // 2) == 0 else 0)),
                                        n.pitch, n.start, n.end) for n in inst.notes]
        if sfz.suffix == ".sf2":
            # a General MIDI SoundFont (FluidSynth): the track's own program picks the instrument, and CC1 is
            # vibrato depth there, so the loudness written as CC1 goes to CC11 (expression)
            t.program = inst.program
            t.control_changes = [miditoolkit.ControlChange(11 if c.number == 1 else c.number, c.value, c.time)
                                 for c in t.control_changes]
            cmd = [str(FLUIDSYNTH), "-ni", "-q", "-R", "0", "-C", "0", "-r", str(SR), "-F", str(tmp / f"{k}.wav"),
                   str(sfz), str(tmp / f"{k}.mid")]
        else:
            cmd = [str(SFIZZ), "--sfz", str(sfz), "--midi", str(tmp / f"{k}.mid"), "--wav", str(tmp / f"{k}.wav"),
                   "-s", str(SR), "-p", "256", "--use-eot"]
        one.instruments.append(t)
        one.dump(str(tmp / f"{k}.mid"))
        jobs.append((name, sfz, gain, len(inst.notes), tmp / f"{k}.wav", subprocess.Popen(
            cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)))
    mix = None
    for name, sfz, gain, n, wav, proc in jobs:
        err = proc.communicate()[1]
        if proc.returncode:
            sys.exit(f"sfizz_render failed for {name}:\n{err[-800:]}")
        y, _ = sf.read(str(wav), dtype="float32", always_2d=True)
        level = rms_db(y)
        print(f"  {name:26} {n:5} notes  {sfz.parent.name}/{sfz.name}  rendered at {level:.1f} dB" +
              ("   <-- SILENT: notes outside the library's range?" if level < -70 else ""))
        if level < -70:
            continue
        y *= 10 ** ((-20 + gain - level) / 20)
        if mix is None or len(y) > len(mix):
            mix, y = y, mix
        if y is not None:
            mix[:len(y)] += y
    mix *= 10 ** (-1 / 20) / np.abs(mix).max()
    out = mid.with_suffix(".wav")
    sf.write(str(out), mix, SR, subtype="PCM_16")
    ff = [str(FFMPEG), "-y", "-loglevel", "error"]
    subprocess.run(ff + ["-i", str(out), "-b:a", "256k", str(mid.with_suffix(".mp3"))], check=True)
    subprocess.run(ff + ["-i", str(W / "mix.wav"), "-i", str(out), "-filter_complex",
                         "[0:a]pan=mono|c0=0.5*c0+0.5*c1[a];[1:a]pan=mono|c0=0.5*c0+0.5*c1[b];[a][b]amerge=inputs=2[o]",
                         "-map", "[o]", "-b:a", "256k", str(mid.parent / "compare.mp3")], check=True)
    print("wrote", out, "+ .mp3 + compare.mp3")


if __name__ == "__main__":
    main()
