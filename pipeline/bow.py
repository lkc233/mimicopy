"""Make a written string part sound bowed: what a player does without being told, added to the MIDI before rendering.

bowed(m) changes every track of a miditoolkit file whose name is a bowed instrument (violin, viola, cello, string):
  loudness  one continuous controller curve (CC1; render.py sends it as expression) instead of one level per note:
            the level of each note from its written dynamic (its velocity); between two notes, when the first is
            held up to the second and their levels differ, a ramp (the hairpin continues through the long note);
            on a long note at one level a small swell and fall (the bow's breath); notes above the line around
            them a little stronger, notes below it a little weaker
  legato    a note followed at once by a note of another pitch overlaps it by 45 ms, so no gap is heard at the
            change of note
  ensemble  each part's onsets a few milliseconds off (a random part and a slowly drifting part, fixed seed)
Velocities are left as written (in a General MIDI SoundFont they colour the tone).
"""
import bisect
import zlib

import miditoolkit
import numpy as np

BOWED = ("violin", "viola", "cello", "string")
OVERLAP = 0.045      # s
JITTER, DRIFT = 3.5, 4.0   # ms


def level(v):
    return 70 + (v - 57) * 0.8


def bowed(m):
    tpb = m.ticks_per_beat
    tc = sorted(m.tempo_changes, key=lambda c: c.time) or [miditoolkit.TempoChange(120, 0)]
    tk = [c.time for c in tc]
    spt = [60.0 / c.tempo / tpb for c in tc]       # seconds per tick from each tempo change on
    at = [0.0]
    for k in range(1, len(tc)):
        at.append(at[-1] + (tk[k] - tk[k - 1]) * spt[k - 1])

    def sec(t):
        k = max(0, bisect.bisect_right(tk, t) - 1)
        return at[k] + (t - tk[k]) * spt[k]

    def tick(s):
        k = max(0, bisect.bisect_right(at, s) - 1)
        return int(round(tk[k] + (s - at[k]) / spt[k]))

    for inst in m.instruments:
        if inst.is_drum or not any(k in (inst.name or "").lower() for k in BOWED):
            continue
        notes = sorted(inst.notes, key=lambda n: (n.start, n.pitch))
        by = {}
        for n in notes:
            by.setdefault(n.start, []).append(n)
        ons = sorted(by)
        v = [min(n.velocity for n in by[t]) for t in ons]
        top = [max(n.pitch for n in by[t]) for t in ons]
        base = v[:]
        for i in range(len(ons)):   # a note well above both neighbours carries an accent mark: not a level
            nb = [v[j] for j in (i - 1, i + 1) if 0 <= j < len(ons) and abs(ons[j] - ons[i]) <= 3 * tpb]
            if nb and v[i] - max(nb) >= 12:
                base[i] = max(nb)
        val = []
        for i, t in enumerate(ons):
            lo, hi = bisect.bisect_left(ons, t - 3 * tpb), bisect.bisect_right(ons, t + 3 * tpb)
            c = max(-4.0, min(4.0, 0.5 * (top[i] - sum(top[lo:hi]) / (hi - lo)))) if hi - lo >= 3 else 0.0
            val.append(level(base[i]) + c + (6 if v[i] != base[i] else 0))
        ev = []
        for i, t in enumerate(ons):
            a = val[i]
            ev.append((t, a))
            if i + 1 >= len(ons):
                continue
            b, t1 = level(base[i + 1]), ons[i + 1]
            a0 = level(base[i])
            held = max(n.end for n in by[t]) >= t1 - tpb // 6
            if not held or t1 - t <= tpb // 2:
                continue
            if abs(b - a0) >= 1.0:
                knots = [(0.0, a), (1.0, b)]
            elif sec(t1) - sec(t) >= 1.3:
                knots = [(0.0, a), (0.35, a + 3.0), (0.95, a - 2.0)]
            else:
                continue
            steps = max(2, min(96, (t1 - t) // (tpb // 8)))
            for k in range(1, steps):
                ev.append((t + (t1 - t) * k // steps, float(np.interp(k / steps, [x for x, _ in knots], [y for _, y in knots]))))
        cc, last = [], None
        for t, x in ev:
            x = int(round(max(30, min(127, x))))
            if x != last:
                cc.append(miditoolkit.ControlChange(1, x, int(t)))
                last = x
        inst.control_changes = [c for c in inst.control_changes if c.number != 1] + cc
        inst.control_changes.sort(key=lambda c: c.time)
        # legato: overlap into the next note of another pitch
        starts = {}
        for n in notes:
            starts.setdefault(n.start, set()).add(n.pitch)
        st = sorted(starts)
        tol = tpb // 32
        for n in notes:
            j = bisect.bisect_left(st, n.end - tol)
            if any(q != n.pitch for k in st[j:bisect.bisect_right(st, n.end + tol)] for q in starts[k]):
                n.end = max(n.end, tick(sec(n.end) + OVERLAP))
        # ensemble: onsets a little off
        rng = np.random.default_rng(zlib.crc32((inst.name or "").encode()))
        drift, last = rng.normal(0, DRIFT), None
        for t in ons:
            s = sec(t)
            if last is not None:
                a = np.exp(-(s - last) / 4.0)
                drift = a * drift + np.sqrt(1 - a * a) * rng.normal(0, DRIFT)
            last = s
            d = max(-15.0, min(18.0, drift + rng.normal(0, JITTER))) / 1000.0
            new = max(0, tick(s + d))
            for n in by[t]:
                n.start = min(new, n.end - 1)
    return m
