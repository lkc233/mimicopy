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


# the velocity LilyPond writes for a dynamic mark (ppp pp p mp mf f ff fff, with one step below and sf above) with
# midiMinimumVolume 0.45 and midiMaximumVolume 0.9 (the \midi block of tools/chamber_check.py and duo_check.py;
# an accent adds about 20) -> CC1 of a "PERF" patch, or CC11 of a General MIDI SoundFont
DYN_V = [77, 81, 85, 88, 92, 96, 100, 102, 105, 127]
CC1_STR = [18, 28, 40, 52, 64, 76, 92, 106, 118, 127]
CC11_GM = [59, 67, 74, 80, 86, 93, 100, 105, 110, 126]
P_V = DYN_V[3]    # p


def curve(inst, f, step, floor=1):
    """Add f(tick) to the loudness curve (CC1) of a track, the curve sampled every `step` ticks over its notes. A
    level is not lowered below `floor` (one already under it stays)."""
    cc = sorted((c for c in inst.control_changes if c.number == 1), key=lambda c: c.time)
    if not cc:
        return
    times, vals = [c.time for c in cc], [c.value for c in cc]
    end = max((n.end for n in inst.notes), default=times[-1])
    out, last = [], None
    for t in sorted(set(times) | set(range(times[0], end, step))):
        v = vals[bisect.bisect_right(times, t) - 1]
        x = int(round(max(1, min(v, floor), min(127, v + f(t)))))
        if x != last:
            out.append(miditoolkit.ControlChange(1, x, t))
            last = x
    inst.control_changes = [c for c in inst.control_changes if c.number != 1] + out
    inst.control_changes.sort(key=lambda c: c.time)


def balance(m, role, bar_ticks, perf=False, tune=6, under=None, piano=10, floor=42):
    """The part that sings is heard: role(track name, bar index from 0) is "tune", "under" (somebody else has the tune)
    or None (nobody sings). The loudness curve (CC1) of a bowed track is raised by `tune` in its tune bars and
    lowered by `under` in the bars where it accompanies the tune, the change spread over a beat around the bar line
    (a player gives way, he does not switch) and an accompanying part never pushed under `floor` (it is still heard);
    the velocities of a piano track (and of plucked notes) are lowered by
    `piano` where it accompanies. Call after bowed()."""
    under = (12 if perf else 16) if under is None else under
    tpb = m.ticks_per_beat
    for inst in m.instruments:
        nm = (inst.name or "").lower()
        base = nm[:-5] if nm.endswith((" pizz", " stac")) else nm
        off = lambda t: {"tune": tune, "under": -under}.get(role(base, int(max(0, t) // bar_ticks)), 0)
        if any(k in nm for k in BOWED):
            curve(inst, lambda t: sum(off(t + (k - 3.5) * tpb / 8) for k in range(8)) / 8, tpb // 8, floor)
        if not any(k in nm for k in BOWED) or nm.endswith(" pizz") or not perf:
            for n in inst.notes:
                if off(n.start) < 0:
                    n.velocity = int(max(15, n.velocity - piano))


def tune_line(m, role, bar_ticks):
    """The tune as [(start, end)] ticks: the top note at each onset of the tracks that carry it in that bar (role, as
    for balance). For a song without a sung line to take the phrases from."""
    on = {}
    for inst in m.instruments:
        nm = (inst.name or "").lower()
        base = nm[:-5] if nm.endswith((" pizz", " stac")) else nm
        for n in inst.notes:
            if role(base, n.start // bar_ticks) == "tune" and (n.start not in on or n.pitch > on[n.start].pitch):
                on[n.start] = n
    return [(t, on[t].end) for t in sorted(on)]


def phrase_ends(line, tpb, bar_ticks):
    """Phrases of a tune given as [(start, end)] ticks: [(onset of the first note, onset of the last note, onset of
    the next phrase or None)]. A phrase ends at a note followed by a rest of a beat, or of half a beat when the next
    onset is two beats away, or by three beats without a new note; a phrase spans at least a bar."""
    line = sorted(line)
    if not line:
        return []
    out, s = [], line[0][0]
    for (a, e), nxt in zip(line, line[1:] + [None]):
        b = nxt[0] if nxt else None
        gap = b - e if b is not None else 0
        if b is None or gap >= tpb or (gap >= tpb // 2 and b - a >= 2 * tpb) or b - a >= 3 * tpb:
            if b is None or a - s >= bar_ticks or not out:
                out.append([s, a, b])
            else:
                out[-1][1:] = [a, b]   # too short: it belongs to the phrase before
            s = b
    out[-1][2] = None
    return out


def hold_ends(m, phrases, role, bar_ticks, breath=0.25):
    """A bowed or played tune does not stop where the singer takes breath: the last note of each phrase, in the
    tracks that carry the tune there (role, as for balance), is held up to `breath` beats before the next phrase (at
    most a bar more, and never into the track's own next note). Call before bowed()."""
    tpb = m.ticks_per_beat
    for inst in m.instruments:
        nm = (inst.name or "").lower()
        if inst.is_drum or nm.endswith(" pizz"):
            continue
        base = nm[:-5] if nm.endswith(" stac") else nm
        st = sorted({n.start for n in inst.notes})
        for s, a, b in phrases:
            if role(base, a // bar_ticks) != "tune":
                continue
            last = [n for n in inst.notes if abs(n.start - a) <= tpb // 8]
            if not last:
                continue
            k = bisect.bisect_right(st, max(n.start for n in last))
            nxt = st[k] if k < len(st) else None
            to = (b if b is not None else a + 2 * tpb) - int(breath * tpb)
            to = min(to, a + bar_ticks + tpb, *([nxt - tpb // 16] if nxt is not None else []))
            for n in last:
                n.end = max(n.end, to)


RIT, RIT_SECTION, RIT_END = 0.95, 0.88, 0.8


def rubato(m, phrases, strong=()):
    """The tempo breathes with the phrases: a ritardando over the two beats before a phrase's last note, that note
    and the breath after it slower, the tempo back over the last beat before the next phrase (more where a section
    begins, at a tick in `strong`, and at the very end). Notes and controllers stay on their ticks, so every part
    follows. Call before bowed()."""
    tpb = m.ticks_per_beat
    reg = []   # (from, to, factor at from, factor at to)
    for s, a, b in phrases:
        r = RIT_END if b is None else RIT_SECTION if any(a < x <= b + tpb for x in strong) else RIT
        reg.append((a - 2 * tpb, a, 1.0, r))
        if b is None:
            reg.append((a, a + 8 * tpb, r, r))
            continue
        back = max(a + tpb // 2, b - tpb)
        reg += [(a, back, r, r), (back, b, r, 1.0)] if back < b else []

    def f(t):
        return min([1.0] + [x + (y - x) * (t - u) / (v - u) for u, v, x, y in reg if u <= t < v])
    tc = sorted(m.tempo_changes, key=lambda c: c.time)
    tk = [c.time for c in tc]
    grid = set(tk)
    step = tpb // 4
    for u, v, _, _ in reg:
        grid |= set(range(max(0, u - u % step), v + step, step))
    out, last = [], None
    for t in sorted(grid):
        q = tc[max(0, bisect.bisect_right(tk, t) - 1)].tempo * f(t + step / 2)
        if last is None or abs(q - last) > 1e-6:
            out.append(miditoolkit.TempoChange(q, t))
            last = q
    m.tempo_changes = out
    return m


def shape(m, phrases, depth=6.0, piano=0.5):
    """Each phrase is an arch: from a little under its level, up to a little over it two thirds of the way in, down
    at its last note (depth in CC1 steps; piano velocities move by `piano` of that). For every track, so the
    accompaniment breathes with the tune. Call after balance()."""
    knots = ([0.0, 0.65, 1.0], [-0.6, 0.6, -1.0])
    tpb = m.ticks_per_beat
    st = [s for s, _, _ in phrases]

    def f(t):   # the last note (held on by hold_ends) stays down until the next phrase
        k = bisect.bisect_right(st, t) - 1
        if k < 0:
            return 0.0
        s, a, b = phrases[k]
        if t >= (b if b is not None else a + 2 * m.ticks_per_beat * 4):
            return 0.0
        return depth * float(np.interp((t - s) / max(1, a - s), *knots))
    for inst in m.instruments:
        nm = (inst.name or "").lower()
        if any(k in nm for k in BOWED):
            curve(inst, f, tpb // 4)
        else:
            for n in inst.notes:
                n.velocity = int(max(15, min(127, round(n.velocity + piano * f(n.start)))))


def level(v, perf=False):
    return float(np.interp(v, DYN_V, CC1_STR if perf else CC11_GM))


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
                    n.velocity = 115 if accent else 76 if b <= P_V else 90
                    stac.append(n)
                    continue
                i = bisect.bisect_left(en, n.start - tol)
                into = any(q != n.pitch for k in en[i:bisect.bisect_right(en, n.start + tol)] for q in ends[k])
                n.velocity = 108 if accent else (60 if dur >= 0.5 else 67) if into else (50 if b <= P_V else 62) if dur >= 0.9 else 74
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
