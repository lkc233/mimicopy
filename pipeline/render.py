"""Render a score MIDI with real-recording sample libraries (SFZ + sfizz_render).

Usage: .venv-mir/bin/python pipeline/render.py work/<name> [file.mid] [--dynamics] [--gain NAME=DB ...]
  default file: score/score.mid
  --dynamics: keep the MIDI's velocities, pedal and expression (a written arrangement); without it a transcription,
  which has no dynamics, gets a light metric accent instead
  --gain violin=2: change the level of the tracks whose name contains NAME (dB, added to LIB's level)
  --lib violin=soundlib/iowa.violin/violin.sfz: use another library for the tracks whose name contains NAME
  --together "violin 1,violin 2,viola,cello": these instruments get ONE common gain (the median of what each would
  get alone) instead of each being levelled by itself, so the balance written into their dynamics is kept: the part
  that accompanies stays under the part that sings. --gain still moves each of them.
  --room chamber | hall: seat the instruments in a room (pipeline/hall.py: direct sound and early reflections from
  each seat to a stereo pair of microphones, one shared reverberation tail), then a high-pass and a limiter that
  touches only the highest peaks. Seats by track name (SEAT below). Without it the tracks are summed dry.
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


# seat by track name (first key found wins): (left -1 .. right +1, metres behind the front of the stage, width of the source in metres)
SEAT = [("violin 1", (-0.65, 1.0, 0.3)), ("violin 2", (-0.25, 1.4, 0.3)), ("viola", (0.25, 1.4, 0.3)), ("cello", (0.65, 1.0, 0.4)),
        ("violin", (-0.4, 1.0, 0.3)), ("piano", (0.0, 3.0, 1.6)), ("vocal", (0.0, 1.0, 0.3)), ("drums", (0.0, 4.0, 2.0)),
        ("bass", (0.3, 3.5, 0.4)), ("guitar", (-0.5, 2.5, 0.5)), ("string", (0.0, 3.0, 4.0)), ("", (0.0, 2.5, 1.0))]


def in_room(tracks, kind):
    """tracks: [(name, stereo float32 array)] -> the stereo recording of them in the room"""
    from hall import Hall, fftconv
    hall = Hall.chamber(SR) if kind == "chamber" else Hall(SR)
    tail = hall.tail()
    n = max(len(y) for _, y in tracks) + len(tail)
    out, send = np.zeros((n, 2)), np.zeros(n, dtype=np.float32)
    for name, y in tracks:
        lr, depth, width = next(v for k, v in SEAT if k in name)
        c = hall.seat(lr, depth)
        for ch, dx in ((0, -width / 2), (1, width / 2)):
            ir, _ = hall.early(c + np.array([dx, 0, 0]))
            for k in range(2):
                z = fftconv(y[:, ch], ir[:, k])
                out[:len(z), k] += z[:n]
        send[:len(y)] += y.mean(1)
    for k in range(2):
        z = fftconv(send, tail[:, k])[:n]
        out[:len(z), k] += z
    f = np.fft.rfftfreq(n, 1 / SR)            # zero-phase high-pass at 28 Hz
    r = (f / 28.0) ** 2
    out = np.stack([np.fft.irfft(np.fft.rfft(out[:, k]) * r / np.sqrt(1 + r ** 2), n) for k in range(2)], axis=1)
    return limit(out)


def limit(y, ceiling_db=-1.0, drive_db=1.5, look_ms=4, release_ms=150):
    """look-ahead peak limiter: the highest peak is pushed drive_db over the ceiling and what exceeds it is turned down"""
    T = 10 ** (ceiling_db / 20)
    y = y * (T * 10 ** (drive_db / 20) / np.abs(y).max())
    blk = SR // 1000
    nb = len(y) // blk + 1
    pad = np.zeros((nb * blk, y.shape[1]))
    pad[:len(y)] = y
    pk = np.abs(pad).reshape(nb, blk, -1).max(axis=(1, 2))
    win = np.lib.stride_tricks.sliding_window_view(np.pad(pk, look_ms, mode="edge"), 2 * look_ms + 1).max(axis=1)
    target = np.minimum(1.0, T / np.maximum(win, 1e-9))
    g, cur, coef = np.empty(nb), 1.0, 1 - np.exp(-1.0 / release_ms)
    for i in range(nb):
        cur = min(target[i], cur + (1.0 - cur) * coef)
        g[i] = cur
    gs = np.interp(np.arange(len(y)), np.arange(nb) * blk + blk / 2, g)
    return np.clip(y * gs[:, None], -T, T).astype(np.float32)


def patched(sfz):
    """A Virtual Playing Orchestra patch is used through an adjusted copy next to it (the sample paths in it are
    relative): no delay of the attack with CC1 and no random delay (parts would not be together, and the random
    delay makes sfizz miss a note-off now and then), releases cut to 0.5 s (the room gives the ring), and the random
    detuning of a solo instrument 12 -> 4 cents. Other libraries are returned as they are."""
    if "Virtual-Playing-Orchestra" not in str(sfz) or sfz.name.startswith("mc-"):
        return sfz
    import re
    s = sfz.read_text(encoding="utf-8", errors="replace")
    s = re.sub(r"delay_cc1=[\d.]+", "delay_cc1=0", s)
    s = re.sub(r"delay_random=[\d.]+", "delay_random=0", s)
    if "pizz" not in sfz.name:
        s = re.sub(r"ampeg_release=([\d.]+)", lambda m: "ampeg_release=%g" % min(float(m.group(1)), 0.5), s)
        s = re.sub(r"ampeg_vel2release=-?[\d.]+", "ampeg_vel2release=-0.15", s)
    if "SOLO" in sfz.name:
        s = re.sub(r"pitch_random=\d+", "pitch_random=4", s)
    dst = sfz.with_name("mc-" + sfz.name)
    if not dst.exists() or dst.read_text(encoding="utf-8", errors="replace") != s:
        dst.write_text(s, encoding="utf-8")
    return dst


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
    room, together = None, []
    if "--together" in argv:
        i = argv.index("--together")
        together = [x.strip().lower() for x in argv[i + 1].split(",")]
        del argv[i:i + 2]
    if "--room" in argv:
        i = argv.index("--room")
        room = argv[i + 1]
        del argv[i:i + 2]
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
        sfz = patched(sfz)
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
    # the layers of one instrument ("viola", "viola pizz", "viola stac": one patch per way of playing) are summed
    # before levelling, so that they keep the library's own balance
    layers = {}
    for name, sfz, gain, n, wav, proc in jobs:
        err = proc.communicate()[1]
        if proc.returncode:
            sys.exit(f"sfizz_render failed for {name}:\n{err[-800:]}")
        y, _ = sf.read(str(wav), dtype="float32", always_2d=True)
        print(f"  {name:26} {n:5} notes  {sfz.parent.name}/{sfz.name}")
        base = name[:-5] if name.endswith((" pizz", " stac")) else name
        g = layers.setdefault(base, [None, sfz, gain if base == name else None, 0])
        if base == name:
            g[1], g[2] = sfz, gain
        if g[0] is None or len(y) > len(g[0]):
            y, g[0] = g[0], y
        if y is not None:
            g[0][:len(y)] += y
        g[3] += n
    mix, placed = None, []
    common = [rms_db(y) for name, (y, *_) in layers.items() if name in together]
    common = float(np.median([x for x in common if x > -70])) if any(x > -70 for x in common) else None
    for name, (y, sfz, gain, n) in layers.items():
        gain = next(v for key, v in LIB if key in name)[1] + sum(v for k, v in extra.items() if k in name) if gain is None else gain
        level = rms_db(y)
        print(f"  {name:26} {n:5} notes  {sfz.parent.name}/{sfz.name}  rendered at {level:.1f} dB" +
              ("   <-- SILENT: notes outside the library's range?" if level < -70 else ""))
        if level < -70:
            continue
        y *= 10 ** ((-20 + gain - (common if name in together and common is not None else level)) / 20)
        if room:
            placed.append((name, y if y.shape[1] == 2 else np.repeat(y, 2, axis=1)))
            continue
        if mix is None or len(y) > len(mix):
            mix, y = y, mix
        if y is not None:
            mix[:len(y)] += y
    if room:
        mix = in_room(placed, room)
    else:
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
