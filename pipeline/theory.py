"""Corrections of the vocal line from what music tells us, not from listening harder (used by pipeline/score.py).

repeat_vote: a song sings the same melody several times (verses, choruses). Bars that repeat are found from the
transcription itself: two stretches of at least MIN_BARS bars whose notes agree in most slots. Where the repeats
have a note in the same place but a semitone apart, at most one of them is what the melody is - the other is a
recognition error (a scoop, a flat note). The pitch most repeats have wins; in a tie the one in the key wins;
if that does not decide either, both stay.
"""
import collections

import numpy as np

MIN_BARS = 4   # shortest stretch that counts as a repeat
AGREE = 0.6    # share of sounding slots with the same pitch for two bars to count as the same music
MAJOR, MINOR = (0, 2, 4, 5, 7, 9, 11), (0, 2, 3, 5, 7, 8, 10, 11)


def repeat_vote(q, S, nb, key):
    """q [(slot, pitch, length)], S slots per bar, nb bars, key {tonic, mode} or None
    -> (q with the semitone disagreements between repeats settled, {"repeat_bars", "changed": [[slot, old, new]]})"""
    a = np.zeros(nb * S, int)
    for s, p, d in q:
        a[s:s + d] = p
    bar = a.reshape(nb, S)

    def same(i, j):
        m = (bar[i] > 0) | (bar[j] > 0)
        return (bar[i][m] == bar[j][m]).mean() if m.sum() >= 4 else None

    group = list(range(nb))  # union-find over bars

    def find(i):
        while group[i] != i:
            group[i] = group[group[i]]
            i = group[i]
        return i

    for d in range(MIN_BARS, nb):
        run = []
        for i in range(nb - d + 1):
            v = same(i, i + d) if i + d < nb else 0
            if v is not None and v >= AGREE:
                run.append(i)
            elif v is not None:  # an empty bar neither continues nor ends a run
                if len(run) >= MIN_BARS:
                    for k in run:
                        group[find(k + d)] = find(k)
                run = []
    classes = collections.defaultdict(list)
    for i in range(nb):
        classes[find(i)].append(i)
    scale = {(key["tonic"] + x) % 12 for x in (MINOR if key["mode"] == "minor" else MAJOR)} if key else set()
    at = {s: k for k, (s, p, d) in enumerate(q)}
    q, changed, n_rep = [list(n) for n in q], [], 0
    for bars in classes.values():
        if len(bars) < 2:
            continue
        n_rep += len(bars)
        for pos in range(S):
            ks = [at[b * S + pos] for b in bars if b * S + pos in at]
            ps = collections.Counter(q[k][1] for k in ks)
            if len(ps) != 2 or max(ps) - min(ps) != 1:
                continue
            (p1, c1), (p2, c2) = ps.most_common()
            if c1 == c2:
                if (p1 % 12 in scale) == (p2 % 12 in scale):
                    continue
                p1 = p1 if p1 % 12 in scale else p2
            for k in ks:
                if q[k][1] != p1:
                    changed.append([q[k][0], q[k][1], p1])
                    q[k][1] = p1
    return [tuple(n) for n in q], dict(repeat_bars=n_rep, changed=sorted(changed))
