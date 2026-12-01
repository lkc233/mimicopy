"""A plain MIDI file of the chamber arrangement for other programs (a DAW, a notation program, an audio model).

Usage: .venv-mir/bin/python pipeline/chamber_midi.py work/<name>
Run pipeline/chamber_build.py first. Reads chamber/chamber.midi (the notes as written), chamber/chamber_sync.mid (the
song's bar times) and chamber/tune.json (who carries the tune). Writes chamber/chamber_export.mid: one track per
instrument (the piano's two staves together, plucked notes in their instrument's track), General MIDI programs, the
first bar at the start of the file (the time of that bar in the song is printed), the song's tempo bar by bar, the pedal, and note velocities from the written
dynamics (ppp 30 ... fff 118) with the part that sings a little above the others. No controller curves, no split
tracks, no shifted onsets: those belong to this project's own rendering.
"""
import json
import re
import sys
from pathlib import Path

import miditoolkit
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "pipeline"))
import piano_build as pb  # noqa: E402  (reads work/<name> from sys.argv[1])

P = Path(sys.argv[1]).resolve() / "chamber"
DYN_V = [77, 81, 85, 88, 92, 96, 100, 102, 105, 127]      # LilyPond's velocities (pipeline/bow.py)
VEL = [22, 30, 42, 54, 66, 78, 92, 106, 118, 127]
NAME = {"vn": ("Violin", 40), "vn1": ("Violin 1", 40), "vn2": ("Violin 2", 40), "va": ("Viola", 41),
        "vc": ("Cello", 42), "rh": ("Piano", 0), "lh": ("Piano", 0)}
TRACK = {"Violin": "violin", "Violin 1": "violin 1", "Violin 2": "violin 2", "Viola": "viola", "Cello": "cello", "Piano": "piano"}
TUNE, UNDER = 8, -8


def first_bar():
    return int(re.search(r"currentBarNumber = #(\d+)", (P / "chamber.ly").read_text(encoding="utf-8")).group(1))


def song_tempo(syn, first):
    """The tempo map of chamber_sync.mid from the first bar on, as [(tick from the start of that bar, bpm)], and the
    time of that bar in the song (negative: the bar begins before the audio). pipeline/piano_build.py sync_midi
    puts a bar of silence before a first bar that comes late and squeezes the part of one that comes early."""
    tc = sorted(syn.tempo_changes, key=lambda c: c.time)
    t = pb.D["grid"]["bars"][first - 1]
    if t > 0:
        out = [(c.time - tc[1].time, c.tempo) for c in tc[1:]]
    elif t < 0:
        out = [(0, tc[1].tempo)] + [(c.time, c.tempo) for c in tc[2:]]
    else:
        out = [(c.time, c.tempo) for c in tc]
    return ritardando(out, syn.ticks_per_beat, first), t


def ritardando(tc, tpb, first):
    """chamber/rit.json {"from": bar, "until": bar, "to": factor}: the arrangement's own slowing, which the song does
    not have. From the start of bar `from` the tempo falls beat by beat to `to` times the song's at the start of bar
    `until` and stays there to the end."""
    f = P / "rit.json"
    if not f.exists():
        return tc
    r = json.loads(f.read_text())
    G = pb.D["grid"]
    beat = int(tpb * 4 / G["unit"])
    a, b = (r["from"] - first) * G["bpb"] * beat, (r["until"] - first) * G["bpb"] * beat
    base = [v for t, v in tc if t <= a][-1]          # the tempo the slowing starts from
    end = max(tc[-1][0], b) + beat
    out = [(t, v) for t, v in tc if t < a]
    for x in range(a, end + 1, beat):
        out.append((x, base * (1 + (r["to"] - 1) * min(1.0, (x - a) / max(1, b - a)))))
    return out


def main():
    raw = miditoolkit.MidiFile(str(P / "chamber.midi"))
    syn = miditoolkit.MidiFile(str(P / "chamber_sync.mid"))
    tune = {int(b): set(v) for b, v in json.loads((P / "tune.json").read_text()).items()} if (P / "tune.json").exists() else {}
    first = first_bar()
    tc, t0 = song_tempo(syn, first)
    k = raw.ticks_per_beat / syn.ticks_per_beat
    out = miditoolkit.MidiFile(ticks_per_beat=raw.ticks_per_beat)
    out.tempo_changes = [miditoolkit.TempoChange(round(b, 3), int(round(t * k))) for t, b in tc]
    out.time_signature_changes = raw.time_signature_changes or [miditoolkit.TimeSignature(4, 4, 0)]
    out.key_signature_changes = raw.key_signature_changes
    ts = out.time_signature_changes[0]
    bar = raw.ticks_per_beat * 4 * ts.numerator // ts.denominator
    tracks = {}
    for i in raw.instruments:
        staff = (i.name or "").rstrip(":")
        if staff not in NAME:
            continue
        nm, prog = NAME[staff]
        t = tracks.setdefault(nm, miditoolkit.Instrument(prog, False, nm))
        for n in i.notes:
            who = tune.get(first + n.start // bar)
            v = float(np.interp(n.velocity, DYN_V, VEL)) + (0 if not who else TUNE if TRACK[nm] in who else UNDER)
            t.notes.append(miditoolkit.Note(int(max(12, min(127, round(v)))), n.pitch, n.start, n.end))
        t.control_changes += [c for c in i.control_changes if c.number == 64]
    for t in tracks.values():
        t.notes.sort(key=lambda n: (n.start, n.pitch))
        t.control_changes.sort(key=lambda c: c.time)
        out.instruments.append(t)
        v = [n.velocity for n in t.notes]
        print(f"  {t.name:9} {len(t.notes):5} notes  velocity {min(v)}-{max(v)}")
    out.dump(str(P / "chamber_export.mid"))
    print("wrote", P / "chamber_export.mid", f"(bar {first} begins at {t0:.2f} s of the song)")


if __name__ == "__main__":
    main()
