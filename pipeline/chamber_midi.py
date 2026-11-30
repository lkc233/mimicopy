"""A plain MIDI file of the chamber arrangement for other programs (a DAW, a notation program, an audio model).

Usage: .venv-mir/bin/python pipeline/chamber_midi.py work/<name>
Run pipeline/chamber_build.py first. Reads chamber/chamber.midi (the notes as written), chamber/chamber_sync.mid (the
song's bar times) and chamber/tune.json (who carries the tune). Writes chamber/chamber_export.mid: one track per
instrument (the piano's two staves together, plucked notes in their instrument's track), General MIDI programs, the
first bar at the start of the file, the song's tempo bar by bar, the pedal, and note velocities from the written
dynamics (ppp 30 ... fff 118) with the part that sings a little above the others. No controller curves, no split
tracks, no shifted onsets: those belong to this project's own rendering.
"""
import json
import sys
from pathlib import Path

import miditoolkit
import numpy as np

P = Path(sys.argv[1]).resolve() / "chamber"
DYN_V = [77, 81, 85, 88, 92, 96, 100, 102, 105, 127]      # LilyPond's velocities (pipeline/bow.py)
VEL = [22, 30, 42, 54, 66, 78, 92, 106, 118, 127]
NAME = {"vn": ("Violin", 40), "vn1": ("Violin 1", 40), "vn2": ("Violin 2", 40), "va": ("Viola", 41),
        "vc": ("Cello", 42), "rh": ("Piano", 0), "lh": ("Piano", 0)}
TRACK = {"Violin": "violin", "Violin 1": "violin 1", "Violin 2": "violin 2", "Viola": "viola", "Cello": "cello", "Piano": "piano"}
TUNE, UNDER = 8, -8


def main():
    raw = miditoolkit.MidiFile(str(P / "chamber.midi"))
    syn = miditoolkit.MidiFile(str(P / "chamber_sync.mid"))
    tune = {int(b): set(v) for b, v in json.loads((P / "tune.json").read_text()).items()} if (P / "tune.json").exists() else {}
    tc = sorted(syn.tempo_changes, key=lambda c: c.time)
    shift = tc[1].time if len(tc) > 1 and tc[0].tempo > 400 else 0
    k = raw.ticks_per_beat / syn.ticks_per_beat
    out = miditoolkit.MidiFile(ticks_per_beat=raw.ticks_per_beat)
    out.tempo_changes = [miditoolkit.TempoChange(round(c.tempo, 3), int(round((c.time - shift) * k))) for c in tc if c.time >= shift]
    out.time_signature_changes = raw.time_signature_changes or [miditoolkit.TimeSignature(4, 4, 0)]
    out.key_signature_changes = raw.key_signature_changes
    ts = out.time_signature_changes[0]
    bar = raw.ticks_per_beat * 4 * ts.numerator // ts.denominator
    first = int(__import__("re").search(r"currentBarNumber = #(\d+)", (P / "chamber.ly").read_text(encoding="utf-8")).group(1))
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
    print("wrote", P / "chamber_export.mid")


if __name__ == "__main__":
    main()
