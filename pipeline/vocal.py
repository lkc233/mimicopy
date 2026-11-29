"""Vocal stage: note model output + f0 curve + lyric alignment -> final vocal notes with their morae.

Usage: .venv-mir/bin/python pipeline/vocal.py <notes.mid> <f0.npy> [lyrics_align.json] [-o out.json]
  notes.mid          GAME (or SOME) on the lead vocal stem
  f0.npy             RMVPE f0 of the same stem, one value per 10 ms, 0 = unvoiced (tools/vocal_f0.py)
  lyrics_align.json  mora start times (tools/lyric_align.py); without it only the lyric-free rules run
  out.json           [[onset_sec, offset_sec, midi_pitch, mora], ...]; printed as a table without -o
pipeline/score.py calls refine() directly.

The note model decides segmentation and pitch. Each rule below was tried on the GTSinger dev split
(tools/vocal_ablate.py, numbers in docs/MODELS.md); RULES holds the outcome, the others stay as switches
so that the table can be reproduced: refine(..., rules=dict(RULES, split=True)).
  add    ON   a mora that starts outside every note gets one, from its start to the next mora or note.
              Pitch: the median f0 where the stretch is voiced; a whispered mora takes the pitch of the
              following note (else the preceding one). Not when the following note starts within EARLY and
              has no mora: then that note is this mora's and only the text is attached. Not in a lyric line
              where fewer than LINE_OK of the morae sit on a note onset: there the alignment is wrong (a
              misplaced alignment reaches about 0.3, a real one 0.9), and the stage falls back to the model.
              Too rare on dev to measure; kept because whispered morae are real notes of the melody.
              The added notes are unchecked guesses: their onsets are listed in the stats ("added_at").
  split  ON   cut a note at the start of a second, third... mora (not at っ or ー, not in an untrusted line):
              after the consonant's unvoiced frames when there are any, else at the mora start. Each piece
              takes the pitch it holds longest. On for fast passages, where the model merges syllables
              (judged by ear on the test song; on GTSinger dev only 16% of plain cuts hit a labelled onset).
  glue   ON   slides written out as notes: a short note without a syllable that holds no pitch of its own,
              or that only reaches the next syllable's pitch early, joins the note before it; a short
              unsteady note followed by a syllable-less note up to two semitones higher is a scoop and
              joins that note. Judged by ear on the test song.
  snap   off  move a note onset to the start of its mora: no gain on dev.
  drop   off  remove a note without a mora and (almost) without voiced f0: 21 notes on dev, no gain.
  pitch  "model" keeps the model's pitch. "mode" (most frequent rounded f0 value of the note) gains 0.009
              COnP F1 on dev but lowers notes that a singer scoops into or sings flat, so it is off.
A sound the aligner puts no mora on (a breath) gets no note; several notes inside one mora (melisma) are
left alone. The text of a note is the morae that start in it, or up to SNAP before it, in time order; a mora
that starts outside every note and gets none is left out of the lyrics.
"""
import collections
import json
import sys

import numpy as np

RULES = dict(add=True, split=True, glue=True, snap=False, drop=False, pitch="model")
SNAP = 0.08        # s; a mora start this close to a note onset belongs to that onset
MIN_PIECE = 0.06   # s; no cut that leaves a shorter piece, no shorter added note
MAX_ADD = 0.4      # s; longest added note (a mora at the end of a line has no known end)
PHRASE_GAP = 0.3   # s; a whispered mora borrows the pitch of a note at most this far away
EARLY = 0.2        # s; a mora this close before a note that has no mora belongs to that note
LINE_OK = 0.6      # share of a line's morae on a note onset (within SNAP) below which the line is not trusted
DROP_VOICED = 0.2  # a note without a mora needs this share of voiced frames to stay
SHORT = 0.2        # s; only notes up to this long can be slide debris
JOIN = 0.03        # s; notes closer than this are sung in one breath
NO_NOTE = "っー"    # morae that are a stop or a held vowel: never a note of their own


def load_notes(path):
    import pretty_midi
    return sorted((n.start, n.end, n.pitch) for i in pretty_midi.PrettyMIDI(str(path)).instruments for n in i.notes)


def load_morae(path):
    """-> [(start, kana, lyric line)] sorted; morae the aligner could not place are left out"""
    return sorted((m["start"], m["kana"], m.get("seg", 0)) for m in json.load(open(path))["morae"] if m.get("start") is not None)


def refine(notes, f0, morae=(), rules=RULES):
    """notes [(onset, offset, pitch)] in seconds, f0 in Hz per 10 ms, morae [(start, kana[, lyric line])]
    -> ([[onset, offset, pitch, morae or ""]], {what was done: number of notes, "added_at": [onsets of added notes]})"""
    mp = np.where(f0 > 0, 69 + 12 * np.log2(np.maximum(f0, 1e-6) / 440), np.nan)
    st = collections.Counter()

    def voiced(a, b):
        """voiced f0 values (as MIDI pitch) between a and b, and their share of the frames"""
        i = int(round(a * 100))
        v = mp[i:max(int(round(b * 100)), i + 1)]
        ok = v[~np.isnan(v)]
        return ok, len(ok) / max(len(v), 1)

    stable = np.zeros(len(mp), bool)  # frames where the pitch stays within 0.35 semitones for 50 ms
    for i in range(len(mp) - 5):
        w = mp[i:i + 6]
        if not np.isnan(w).any() and w.max() - w.min() < 0.35:
            stable[i:i + 6] = True

    def held(a, b, default=None):
        """the pitch held longest between a and b (stable frames only), and its share of the frames"""
        i, j = int(round(a * 100)), max(int(round(b * 100)), int(round(a * 100)) + 1)
        v = np.rint(mp[i:j][stable[i:j]]).astype(int)
        if not len(v):
            return default, 0.0
        p, c = collections.Counter(v).most_common(1)[0]
        return int(p), c / (j - i)

    def share_at(a, b, p):
        i, j = int(round(a * 100)), max(int(round(b * 100)), int(round(a * 100)) + 1)
        return float(np.mean(stable[i:j] & (np.rint(np.nan_to_num(mp[i:j])) == p)))

    def mode(a, b, default):
        v = voiced(a, b)[0]
        return collections.Counter(np.rint(v).astype(int)).most_common(1)[0][0] if len(v) else default

    N = []  # [onset, offset, pitch, indices of the note's morae]
    for a, b, p in sorted(notes):
        if N and N[-1][1] > a:
            N[-1][1] = a  # one voice: a new note ends the previous one
        N.append([a, b, int(round(p)), []])
    N = [n for n in N if n[1] > n[0]]
    morae = sorted(morae)
    mt, kana = np.array([m[0] for m in morae]), [m[1] for m in morae]
    line = [m[2] if len(m) > 2 else 0 for m in morae]

    if rules["drop"]:
        keep = [n for n in N if np.any((mt >= n[0] - SNAP) & (mt < n[1])) or voiced(n[0], n[1])[1] >= DROP_VOICED]
        st["dropped"], N = len(N) - len(keep), keep

    # which mora starts which note: the mora nearest to the onset, within SNAP
    owner, on, near = {}, np.array([n[0] for n in N]), collections.defaultdict(list)
    for k, t in enumerate(mt):
        if not N:
            break
        j = int(np.argmin(np.abs(on - t)))
        if kana[k] not in NO_NOTE:
            near[line[k]].append(abs(on[j] - t) <= SNAP)
        if abs(on[j] - t) <= SNAP and (j not in owner or abs(on[j] - t) < abs(on[j] - mt[owner[j]])):
            owner[j] = k
    bad = {l for l, v in near.items() if np.mean(v) < LINE_OK}  # lines whose alignment does not fit the notes
    placed, added = set(owner.values()), []
    for j, k in owner.items():
        N[j][3] = [k]
        if rules["snap"] and (j == 0 or N[j - 1][1] <= min(N[j][0], mt[k])) and mt[k] < N[j][1] - MIN_PIECE:
            st["snapped"] += N[j][0] != mt[k]
            N[j][0] = float(mt[k])

    # the other morae, last to first, so that a mora can lean on the note just made for the next one
    for k in range(len(morae) - 1, -1, -1):
        t = float(mt[k])
        if k in placed or kana[k] in NO_NOTE:
            continue
        j = next((j for j, n in enumerate(N) if n[0] < t < n[1]), None)
        if j is not None:  # inside a note: cut the note here, or leave it
            if rules["split"] and line[k] not in bad:
                i = int(round(t * 100))  # a consonant shows as unvoiced frames: the new note starts after them
                gap = [x for x in range(max(i - 8, 0), min(i + 9, len(mp))) if np.isnan(mp[x])]
                c = (gap[-1] + 1) / 100 if gap else t
                if gap and N[j][1] - c < 0.1:  # too little left after the consonant: start the note with it
                    c = gap[0] / 100
                if min(c - N[j][0], N[j][1] - c) >= MIN_PIECE:
                    left, right = held(N[j][0], c, N[j][2])[0], held(c, N[j][1], N[j][2])[0]
                    if left != N[j][2] and right != N[j][2]:  # the model's pitch belongs to the longer piece
                        left, right = (N[j][2], right) if c - N[j][0] >= N[j][1] - c else (left, N[j][2])
                    if right - left == 1:  # a semitone below what follows is how this singer slides into a note
                        left = right
                    N.insert(j + 1, [c, N[j][1], right, [k]])
                    N[j][1], N[j][2] = c, left
                    st["split"] += 1
                    placed.add(k)
            continue
        if not rules["add"] or line[k] in bad:
            continue
        j = next((j for j, n in enumerate(N) if n[0] > t), None)
        after = N[j][0] if j is not None else t + MAX_ADD
        if j is not None and not N[j][3] and after - t <= EARLY:  # the aligner is early: that note is this mora's
            N[j][3] = [k]
            st["given_next_note"] += 1
            placed.add(k)
            continue
        end = min(mt[k + 1] if k + 1 < len(mt) else t + MAX_ADD, after, t + MAX_ADD)
        if end - t < MIN_PIECE or after - t <= SNAP:
            continue
        v, share = voiced(t, end)
        if share >= 0.5:
            p, kind = int(round(float(np.median(v)))), "added_voiced"
        else:  # whispered: no pitch of its own
            fol = [n for n in N if 0 <= n[0] - end <= PHRASE_GAP]
            pre = [n for n in N if 0 <= t - n[1] <= PHRASE_GAP]
            if not (fol or pre):
                continue
            p, kind = (fol[0] if fol else pre[-1])[2], "added_whispered"
        N.append([t, float(end), p, [k]])
        N.sort()
        st[kind] += 1
        placed.add(k)
        added.append(t)
    for k in range(len(morae)):  # morae without a note of their own: shown with the note sounding there
        j = None if k in placed else next((j for j, n in enumerate(N) if n[0] - SNAP <= mt[k] < n[1]), None)
        if j is not None:
            N[j][3].append(k)
    for n in N:
        n[3] = "".join(kana[k] for k in sorted(n[3]))

    if rules["glue"]:  # slides the note model wrote out as short notes of their own
        out, k = [], 0
        for k, n in enumerate(N):
            nx = N[k + 1] if k + 1 < len(N) and N[k + 1][0] - n[1] < JOIN else None
            pv = out[-1] if out and n[0] - out[-1][1] < JOIN else None
            loose = n[1] - n[0] <= SHORT and share_at(n[0], n[1], n[2]) < 0.5
            if n[1] - n[0] <= SHORT and not n[3] and pv and abs(pv[2] - n[2]) <= 2 and (loose or (nx and nx[3] and nx[2] == n[2])):
                pv[1] = n[1]  # the way out of a note, or the next note's pitch reached before its syllable
                st["glued_to_previous"] += 1
            elif loose and nx and not nx[3] and 0 < nx[2] - n[2] <= 2:
                nx[0], nx[3] = n[0], n[3]  # a scoop: the note is the pitch it arrives at
                st["scoop_merged"] += 1
            else:
                out.append(n)
        N = out

    if rules["pitch"] == "mode":
        for n in N:
            p = mode(n[0], n[1], n[2])
            st["repitched"] += p != n[2]
            n[2] = p
    if bad:
        st["lines_not_trusted"] = len(bad)
    return N, dict({k: int(v) for k, v in st.items()}, added_at=sorted(added))


def main():
    out = sys.argv[sys.argv.index("-o") + 1] if "-o" in sys.argv else None
    args = [a for a in sys.argv[1:] if a not in ("-o", out)]
    notes, st = refine(load_notes(args[0]), np.load(args[1]), load_morae(args[2]) if len(args) > 2 else ())
    print(len(notes), "notes", st, file=sys.stderr)
    if out:
        json.dump(notes, open(out, "w"), ensure_ascii=False)
    else:
        for a, b, p, k in notes:
            print(f"{a:8.2f} {b:8.2f} {p:3d} {k}" + ("  (added)" if a in st["added_at"] else ""))


if __name__ == "__main__":
    main()
