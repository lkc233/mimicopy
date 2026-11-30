"""Make a written string part sound bowed: what a player does without being told, added to the MIDI before rendering.

bowed(m) changes every track of a miditoolkit file whose name is a bowed instrument (violin, viola, cello, string):
  loudness  one continuous controller curve (CC1; render.py sends it as expression) instead of one level per note:
            the level of each note from its written dynamic (its velocity); between two notes, when the first is
            held up to the second and their levels differ, a ramp (the hairpin continues through the long note);
            on a long note at one level a small swell and fall (the bow's breath); notes above the line around
            them a little stronger, notes below it a little weaker
  legato    a note followed at once by a note of another pitch overlaps it by 45 ms, so no gap is heard at the
            change of note
  ensemble  each part's onsets a few milliseconds off (a random part and a slowly drifting part, fixed seed); a note
            never runs into the next note of its own pitch
Velocities are left as written (in a General MIDI SoundFont they colour the tone).

bowed(m, perf=True) is for a sample library whose sustained patch takes its loudness (and the blend of soft and loud
samples) from CC1 and its attack from the velocity (Virtual Playing Orchestra "PERF" patches):
  loudness  the curve uses the library's own scale (CC1_STR per written dynamic)
  attack    the velocity says how the note begins: soft inside a legato line, softer still for a long note that
            begins a quiet phrase, firmer for a detached note, hard for an accented one
  short     notes shorter than 0.14 s go to a track of their own, "<name> stac", for the staccato patch
Tracks whose name ends in " pizz" or " stac" are left alone (plucked notes: the caller puts them there).
"""
import bisect
import zlib

import miditoolkit
import numpy as np

BOWED = ("violin", "viola", "cello", "string")
OVERLAP = 0.045      # s
JITTER, DRIFT = 3.5, 4.0   # ms


# the velocity LilyPond writes for a dynamic mark (ppp pp p mp mf f ff fff, with one step below and sf above) -> CC1
DYN_V = [43, 53, 62, 69, 77, 86, 95, 101, 107, 127]
CC1_STR = [18, 28, 40, 52, 64, 76, 92, 106, 118, 127]


def balance(m, role, bar_ticks, perf=False, tune=8, under=None, piano=12):
    """The part that sings is heard: role(track name, bar index from 0) is "tune", "under" (somebody else has the tune)
    or None (nobody sings). The loudness curve (CC1) of a bowed track is raised by `tune` in its tune bars and
    lowered by `under` in the bars where it accompanies the tune; the velocities of a piano track (and of plucked
    notes) are lowered by `piano` where it accompanies. Call after bowed()."""
    under = (16 if perf else 22) if under is None else under
    for inst in m.instruments:
        nm = (inst.name or "").lower()
        base = nm[:-5] if nm.endswith((" pizz", " stac")) else nm
        off = lambda t: {"tune": tune, "under": -under}.get(role(base, int(t // bar_ticks)), 0)
        if any(k in nm for k in BOWED):
            for c in inst.control_changes:
                if c.number == 1:
                    c.value = int(max(1, min(127, c.value + off(c.time))))
        if not any(k in nm for k in BOWED) or nm.endswith(" pizz") or not perf:
            for n in inst.notes:
                if off(n.start) < 0:
                    n.velocity = int(max(15, n.velocity - piano))


def level(v, perf=False):
    return float(np.interp(v, DYN_V, CC1_STR)) if perf else 70 + (v - 57) * 0.8


def bowed(m, perf=False):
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

    for inst in list(m.instruments):
        nm = (inst.name or "").lower()
        if inst.is_drum or not any(k in nm for k in BOWED) or nm.endswith((" pizz", " stac")):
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
            val.append(level(base[i], perf) + c + (6 if v[i] != base[i] else 0))
        ev = []
        for i, t in enumerate(ons):
            a = val[i]
            ev.append((t, a))
            if i + 1 >= len(ons):
                continue
            b, t1 = level(base[i + 1], perf), ons[i + 1]
            a0 = level(base[i], perf)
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
            x = int(round(max(1 if perf else 30, min(127, x))))
            if x != last:
                cc.append(miditoolkit.ControlChange(1, x, int(t)))
                last = x
        inst.control_changes = [c for c in inst.control_changes if c.number != 1] + cc
        inst.control_changes.sort(key=lambda c: c.time)
        # legato: overlap into the next note of another pitch
        ends = {}
        for n in notes:
            ends.setdefault(n.end, set()).add(n.pitch)
        en = sorted(ends)
        b_of = dict(zip(ons, base))
        starts = {}
        for n in notes:
            starts.setdefault(n.start, set()).add(n.pitch)
        st = sorted(starts)
        tol = tpb // 32
        stac = []
        for n in notes:
            dur = sec(n.end) - sec(n.start)
            j = bisect.bisect_left(st, n.end - tol)
            out = any(q != n.pitch for k in st[j:bisect.bisect_right(st, n.end + tol)] for q in starts[k])
            if perf:
                b = b_of[n.start]
                accent = n.velocity - b >= 12
                if dur < 0.14:
                    n.velocity = 115 if accent else 76 if b <= 69 else 90
                    stac.append(n)
                    continue
                i = bisect.bisect_left(en, n.start - tol)
                into = any(q != n.pitch for k in en[i:bisect.bisect_right(en, n.start + tol)] for q in ends[k])
                n.velocity = 108 if accent else (60 if dur >= 0.5 else 67) if into else (50 if b <= 69 else 62) if dur >= 0.9 else 74
                if dur < 0.30:
                    n.velocity = max(n.velocity, 80)
            if out:
                n.end = max(n.end, tick(sec(n.end) + OVERLAP))
        if stac:
            inst.notes = [n for n in inst.notes if not any(n is x for x in stac)]
            extra = miditoolkit.Instrument(program=inst.program, name=f"{inst.name} stac")
            extra.notes = stac
            extra.control_changes = [miditoolkit.ControlChange(c.number, c.value, c.time) for c in inst.control_changes]
            m.instruments.append(extra)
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
        # a note that now runs into the next note of its own pitch ends where that one begins: in MIDI the first
        # note's note-off would otherwise end the second (a short second note is then not heard at all)
        for track in (inst, extra) if stac else (inst,):
            last = {}
            for n in sorted(track.notes, key=lambda n: (n.start, n.pitch)):
                p = last.get(n.pitch)
                if p is not None and p.end > n.start:
                    p.end = max(p.start + 1, n.start)
                last[n.pitch] = n
    return m
