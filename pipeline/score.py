"""Step 5: bar grid, quantisation, chord merge -> one multi-part symbolic score.

Usage: .venv-mir/bin/python pipeline/score.py work/<name>
Reads   beat/beats.tsv  struct/mix.json  chord/lv.json  notes/*  sep/sw/*.wav   (from pipeline/run.py)
Writes  score/grid.json   bar lines and metre
        score/score.mid   quantised parts, tempo map follows the audio (plays in sync with mix.wav)
        score/score.json  everything: bars, sections, chords from three sources, notes per part,
                          lyrics = [[slot, morae]] for the vocal notes that start a mora;
                          stats.vocal.added_at = slots of the vocal notes that pipeline/vocal.py added for a
                          mora without a note (unchecked guesses, to be reviewed by ear)
        score/score.txt   the same per bar as text, the input for the arrangement step

With an instrumentation inventory (W/inventory.json, docs/INVENTORY.md; display only, the parts do not change):
score.txt gets header lines listing the inventory and the part -> inventory track mapping, a '!' as the first
character of a part's bar line where the part has notes but none of its tracks plays there (leak?), and a line
'~ <part> (no notes; inventory: <id>)' where a track plays but the part has no notes (missed?); score.json gets
"inventory" = inventory.json verbatim. Without inventory.json nothing differs; an inventory.json without the shape
the display needs (instruments.usable_inventory) is ignored with a warning.

Positions are in slots: a bar has bpb beats, a beat has div slots (6/8 -> 12 slots, 4/4 -> 16).
"""
import collections
import difflib
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import miditoolkit
import numpy as np
import pretty_midi
import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parent))
import instruments  # noqa: E402
import theory  # noqa: E402
import vocal  # noqa: E402
from evidence import Stem  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
W = Path(sys.argv[1]).resolve()
OUT = W / "score"
OUT.mkdir(exist_ok=True)
LR_MIN_SHARE = 0.1  # in a channel of the 'other' stem, an instrument label with a smaller share of its notes joins the largest
BACKING_MIN_DB = -20.0   # without a judged backing line, a backing stem this much quieter than the lead holds no backing vocals
MIN_DUR = 0.05   # seconds; shorter pitched notes are transcription debris (not applied to the vocal part)
TPQ = 480
NAMES_SHARP = "C C# D D# E F F# G G# A A# B".split()
NAMES_FLAT = "C Db D Eb E F Gb G Ab A Bb B".split()
PC = {n: i for i, n in enumerate(NAMES_SHARP)} | {n: i for i, n in enumerate(NAMES_FLAT)}


# ---------------------------------------------------------------- grid

def cluster_base(iv, support=0.15, tol=0.08):
    """Smallest interval value that at least `support` of the intervals agree on."""
    iv = np.sort(np.asarray(iv))
    for x in iv:
        near = iv[np.abs(iv - x) < tol * x]
        if len(near) >= support * len(iv):
            return float(np.median(near))
    return float(np.median(iv))


def build_grid(beats_file, duration):
    """Beat This! switches metrical level mid-song and misplaces a few downbeats.
    Take the bar period from the downbeats, seed in the longest regular run, then walk
    outwards one bar at a time, snapping to a detected (down)beat when one is near."""
    b = np.loadtxt(beats_file)
    t, num = b[:, 0], b[:, 1].astype(int)
    db = t[num == 1]
    P = cluster_base(np.diff(db))
    ibi = cluster_base(np.diff(t))
    bpb = int(round(P / ibi))

    reg = np.abs(np.diff(db) - P) < 0.05 * P
    best = cur = start = 0
    for i, r in enumerate(reg):  # longest run of bar-length downbeat intervals
        cur = cur + 1 if r else 0
        if cur > best:
            best, start = cur, i - cur + 1
    seed = db[start + best // 2]

    def walk(direction):
        bars, x, p, snapped = [], seed, P, 0
        while 0 < x < duration:  # so the bars cover the whole file
            pred = x + direction * p
            for cand, tol in ((db, 0.15), (t, 0.08)):
                j = np.argmin(np.abs(cand - pred))
                if abs(cand[j] - pred) < tol * p:
                    p = 0.8 * p + 0.2 * abs(cand[j] - x)
                    pred, snapped = cand[j], snapped + 1
                    break
            bars.append(float(pred))
            x = pred
        return bars, snapped

    back, s1 = walk(-1)
    fwd, s2 = walk(+1)
    bars = back[::-1] + [float(seed)] + fwd
    compound = bpb in (6, 9, 12) and ibi < 0.45
    unit, div = (8, 2) if compound else (4, 4)
    return dict(bars=bars, bpb=bpb, unit=unit, div=div, period=P, beat_period=ibi,
                snapped=(s1 + s2 + 1) / len(bars), cell=(3 * div if compound else div))


# ---------------------------------------------------------------- notes

def family(inst):
    """Which part an instrument track belongs to. Guitars and basses are merged per kind:
    the model's clean/distorted label changes from run to run, the stem does not."""
    if inst.is_drum:
        return "drums"
    name = (inst.name or pretty_midi.program_to_instrument_name(inst.program)).lower()
    for key, fam in (("bass", "bass"), ("guitar", "guitar"), ("piano", "piano"), ("voice", "vocal"), ("sing", "vocal"), ("choir", "vocal")):
        if key in name:
            return fam
    return name.replace(" ", "_")


def read_midi(f, only=None):
    """{part: [(start, end, pitch)]} in seconds; only= puts every pitched note into that part."""
    parts = collections.defaultdict(list)
    for inst in pretty_midi.PrettyMIDI(str(f)).instruments:
        name = family(inst) if only is None else ("drums" if inst.is_drum else only)
        parts[name] += [(n.start, n.end, n.pitch) for n in inst.notes]
    return parts


def to_slots(notes, slot_t, drum=False):
    """[(start, end, pitch)] in seconds -> sorted [(slot, pitch, length)], one note per slot and pitch."""
    idx = np.arange(len(slot_t))
    kept = [n for n in sorted(notes) if drum or n[1] - n[0] >= MIN_DUR]
    if not kept:
        return []
    on = np.rint(np.interp([n[0] for n in kept], slot_t, idx)).astype(int)
    off = np.rint(np.interp([n[1] for n in kept], slot_t, idx)).astype(int)
    best = {}
    for (s, e, p), a, z in zip(kept, on, off):
        best[(a, p)] = max(best.get((a, p), 0), 1 if drum else max(1, z - a))  # same slot and pitch: keep the longest
    return cut_overlaps(sorted((a, p, d) for (a, p), d in best.items()))


def onset_bias(notes, slot_t):
    """A note-model run's systematic onset offset in seconds (0 when small): the median distance of the onsets from
    the nearest even slot line. A model that reports a slow attack early or late by a constant amount would otherwise
    put a share of the notes one slot off the beat; the caller subtracts the offset before to_slots."""
    grid = slot_t[::2]
    if len(notes) < 50 or len(grid) < 3:
        return 0.0
    on = np.array([n[0] for n in notes])
    k = np.clip(np.searchsorted(grid, on), 1, len(grid) - 1)
    d = np.where(on - grid[k - 1] < grid[k] - on, on - grid[k - 1], on - grid[k])
    med = float(np.median(d))
    return med if abs(med) > 0.25 * float(np.median(np.diff(slot_t))) else 0.0


def attack_lag(notes, stem, window):
    """Per note of a note-model run [(start, end, pitch)]: how much later than the model's onset the stem's energy
    at that pitch rises, in seconds - the median over the notes with a clear rise (> 10 dB, A3 and up, where the
    spectrogram is sharp in time) that start within `window` seconds, or over the whole run where those are fewer
    than 6. A model reports a slow attack (bowed strings, pads) at its very start, earlier in a legato passage than
    in a marked one; the caller adds the lag before to_slots so the note lands where it is heard."""
    R = [(n[0], stem.rise(n[0], n[2])) for n in notes if n[2] >= 57]
    R = [(s, r[0]) for s, r in R if r and r[1] > 10]
    if len(R) < 12:
        return [0.0] * len(notes)
    on, lag = np.array([s for s, _ in R]), np.array([d for _, d in R])
    whole = float(np.median(lag))
    out = []
    for n in notes:
        m = np.abs(on - n[0]) <= window
        out.append(float(np.median(lag[m])) if m.sum() >= 6 else whole)
    return out


def cut_overlaps(q):
    last = {}
    for i, (a, p, d) in enumerate(q):  # a re-struck pitch ends the previous note
        if p in last and q[last[p]][0] + q[last[p]][2] > a:
            j = last[p]
            q[j] = (q[j][0], q[j][1], a - q[j][0])
        last[p] = i
    return q


def union(primary, others):
    """Add the notes that other runs of the model found and the primary run missed.
    A note is new only if its pitch is not already sounding there and has no onset within a slot:
    the runs differ by tens of milliseconds, which must not turn one note into two."""
    out, added = list(primary), 0
    for q in others:
        sounding, onsets = set(), set()
        for a, p, d in out:
            onsets.update(((a - 1, p), (a, p), (a + 1, p)))
            sounding.update((i, p) for i in range(a, a + d))
        new = [(a, p, d) for a, p, d in q if (a, p) not in onsets and (a, p) not in sounding]
        out, added = sorted(out + new), added + len(new)
    return cut_overlaps(out), added


def vocal_part(slot_t):
    """The vocal line from pipeline/vocal.py on the slot grid -> notes, [(slot, morae)], stats.
    One note at a time: of two notes that start in the same slot the longer stays (and gets both texts),
    and a note ends where the next one starts."""
    nd = W / "notes"
    if (nd / "vocal_llm.json").exists():  # decided by a language model from the evidence sheet (tools/evidence_sheet.py)
        S, pc = (len(slot_t) - 1) // (len(json.load(open(OUT / "grid.json"))["bars"]) - 1), {n: i for i, n in enumerate(NAMES_SHARP)}
        d = json.load(open(nd / "vocal_llm.json"))
        rows = sorted(((b - 1) * S + s, pc[p[:-1]] + 12 * (int(p[-1]) + 1), n, text, ok) for b, s, n, p, text, ok in d["notes"])
        q = [(a, p, max(1, min(n, nxt[0] - a))) for (a, p, n, _, _), nxt in zip(rows, rows[1:] + [(len(slot_t),)]) if nxt[0] > a]
        return q, [(r[0], r[3]) for r in rows if r[3]], dict(
            source="language model over GAME, f0 and lyrics", doubtful=[r[0] for r in rows if not r[4]], added_at=[])
    lead = (nd / "lead_game.mid").exists()  # older work dirs have SOME on the whole vocal stem instead
    f0 = nd / ("lead_f0.npy" if lead else "vocal_f0.npy")
    al = nd / "lyrics_align.json"
    notes, st = vocal.refine(vocal.load_notes(nd / ("lead_game.mid" if lead else "vocal_some.mid")),
                             np.load(f0) if f0.exists() else np.zeros(1), vocal.load_morae(al) if al.exists() else ())
    idx, best = np.arange(len(slot_t)), {}
    for a, b, p, text in notes:
        s, e = (int(round(np.interp(t, slot_t, idx))) for t in (a, b))
        if s >= len(slot_t) - 1:
            continue
        old = best.get(s)
        if old is None or b - a > old[0]:
            best[s] = (b - a, p, e, (old[3] if old else "") + text)
        else:
            best[s] = old[:3] + (old[3] + text,)
    starts = sorted(best) + [len(slot_t)]
    q = [(s, best[s][1], max(1, min(best[s][2], nxt) - s)) for s, nxt in zip(starts, starts[1:])]
    lyrics = [(s, best[s][3]) for s in starts[:-1] if best[s][3]]
    st["added_at"] = [int(round(np.interp(t, slot_t, idx))) for t in st["added_at"]]
    return q, lyrics, dict(source="GAME on the lead vocal" if lead else "SOME", **st, same_slot=len(notes) - len(q),
                           with_lyrics=len(lyrics))


def backing_part(slot_t):
    """The backing vocals (sep/backing.wav) as one line: a language model's decision (notes/backing_llm.json, same
    format as vocal_llm.json plus a role) when there is one, else the note model's notes on the slot grid.
    Notes whose role is "unison" (the backing singer doubling the lead's own notes) are left out: the vocal part has them."""
    nd = W / "notes"
    if (nd / "backing_llm.json").exists():
        S, pc = (len(slot_t) - 1) // (len(json.load(open(OUT / "grid.json"))["bars"]) - 1), {n: i for i, n in enumerate(NAMES_SHARP)}
        rows = sorted(((r[0] - 1) * S + r[1], pc[r[3][:-1]] + 12 * (int(r[3][-1]) + 1), r[2], r[4])
                      for r in json.load(open(nd / "backing_llm.json"))["notes"] if (r[6:] or [""])[0] != "unison")
        q = [(a, p, max(1, min(n, nxt[0] - a))) for (a, p, n, _), nxt in zip(rows, rows[1:] + [(len(slot_t),)]) if nxt[0] > a]
        starts = {a for a, _, _ in q}
        return q, dict(source="language model over GAME and f0 of the backing vocals"), \
            [(a, t) for a, _, _, t in rows if t and a in starts]
    return to_slots(read_midi(nd / "backing_game.mid", only="vocal")["vocal"], slot_t), dict(source="GAME on the backing vocals"), []


def hira(s):
    return "".join(chr(ord(c) - 0x60) if "ァ" <= c <= "ヶ" else c for c in s)


def is_kana(c):
    return "ぁ" <= c <= "ゖ" or "ァ" <= c <= "ヺ" or c in "ーゝゞ"


def lyric_text(lyrics, backing=False):
    """The lyrics as written (kanji and kana) per vocal note: [(slot, text, ruby)].
    The notes carry kana (one or more morae each); notes/lyrics_align.json keeps, for every mora, the word of the
    original lyrics it belongs to (e.g. 叫ん for さ け ん). Each word's kanji runs are matched to their reading
    (叫ん = さけん -> 叫 reads さけ, ん is kana); a kanji run is printed on the note of its first mora (text),
    the following notes of the run print nothing (the score draws an extender), and ruby is the reading of the
    kanji sung on that note (furigana). Kana are printed as they are."""
    al = W / "notes/lyrics_align.json"
    if not al.exists() or not lyrics:
        return []
    morae = json.load(open(al, encoding="utf-8"))["morae"]
    bal = W / "notes/backing_lyrics_align.json"   # the backing singers' own lines (lyrics in brackets)
    if backing and bal.exists():
        extra = [dict(m, seg=f"b{m['seg']}") for m in json.load(open(bal, encoding="utf-8"))["morae"] if m.get("start") is not None]
        morae = sorted([m for m in morae if m.get("start") is not None] + extra, key=lambda m: m["start"])
    words, cur = [], None             # consecutive morae of the same word (split repeated kana words by their length)
    for m in morae:
        same = cur and cur["text"] == m["text"] and cur["seg"] == m["seg"] and \
            not (all(map(is_kana, m["text"])) and hira("".join(cur["kana"])) == hira(m["text"]))
        if same:
            cur["kana"].append(m["kana"])
        else:
            cur = dict(text=m["text"], seg=m["seg"], kana=[m["kana"]])
            words.append(cur)
    def fits(text, reading):
        runs = re.findall(r"[^ぁ-ゖァ-ヺーゝゞ]+|[ぁ-ゖァ-ヺーゝゞ]", text)
        return runs, re.fullmatch("".join("(.+?)" if not is_kana(r[0]) else re.escape(hira(r)) for r in runs), reading)

    split = []                         # the same word sung twice in a row (遠く遠く) came out as one group: cut it
    for w in words:
        n, kana = 1, w["kana"]
        for r in (2, 3):
            if len(kana) % r == 0 and all(kana[i::len(kana) // r] for i in range(1)) and \
                    all(kana[j * len(kana) // r:(j + 1) * len(kana) // r] == kana[:len(kana) // r] for j in range(r)) and \
                    fits(w["text"], hira("".join(kana[:len(kana) // r])))[1]:
                n = r
                break
        split += [dict(w, kana=kana[j * len(kana) // n:(j + 1) * len(kana) // n]) for j in range(n)]
    words = split
    roles = []                         # per kana character of the aligned morae: (run id or None, run text)
    spelt = {}                         # aligned char index -> how the lyrics spell it, where that differs
    for w in words:
        reading = hira("".join(w["kana"]))
        runs, m = fits(w["text"], reading)
        spans, g = [], 1
        if m:
            for r in runs:
                if is_kana(r[0]):
                    spans.append((None, len(r)))
                else:
                    spans.append((r, len(m.group(g))))
                    g += 1
        elif all(map(is_kana, w["text"])):   # kana spelt otherwise than read (ねぇ read ねー): print as spelt
            if len(w["text"]) == len(reading):
                spelt.update({len(roles) + i: c for i, c in enumerate(w["text"])})
            spans = [(None, len(reading))]
        else:                          # reading does not fit the spelling: the whole word as one run
            spans = [(w["text"], len(reading))]
        for run, n in spans:
            rid = len(roles)
            roles += [(rid if run else None, run) for _ in range(n)]
    al_chars = hira("".join("".join(w["kana"]) for w in words))
    note_chars = [(k, c) for k, (_, t) in enumerate(lyrics) for c in hira(t)]
    sm = difflib.SequenceMatcher(None, "".join(c for _, c in note_chars), al_chars, autojunk=False)
    match = {}
    for x, y, n in sm.get_matching_blocks():
        for i in range(n):
            match[x + i] = y + i
    out = [["", ""] for _ in lyrics]
    shown, last, last_k = set(), None, None   # kanji runs already printed; the aligned char and note matched last
    for i, (k, c) in enumerate(note_chars):
        j = match.get(i)
        gap = range(last + 1, j) if j is not None and last is not None else range(0)
        if 0 < len(gap) <= 2 and all(roles[jj][0] is None and al_chars[jj] in "っーん" for jj in gap):  # merged っ, ー, ん
            out[last_k][0] += "".join(spelt.get(jj, al_chars[jj]) for jj in gap)
        rid, run = roles[j] if j is not None else (None, None)
        if rid is None:
            out[k][0] += spelt.get(j, c)
        else:
            if rid not in shown:
                out[k][0] += run
                shown.add(rid)
            out[k][1] += c
        if j is not None:
            last, last_k = j, k
    return [(s, t, r) for (s, _), (t, r) in zip(lyrics, out)]


def inst_llm(name, q, nslots, st):
    """An instrument part decided by a language model (pipeline/llm/inst_transcribe.js): notes/<name>_llm/*.json,
    rows [bar, slot, length, "P1 P2", certain]. Bars the files cover take its notes; other bars keep the machine's."""
    files = sorted((W / "notes" / f"{name}_llm").glob("*.json"))
    if not files:
        return q
    pc = {n: i for i, n in enumerate(NAMES_SHARP)}
    S = nslots // (len(json.load(open(OUT / "grid.json"))["bars"]) - 1)
    covered, new, doubt = set(), [], 0
    for f in files:
        d = json.load(open(f))
        covered.update(range(d["bars"][0] - 1, d["bars"][1]))
        for bar, slot, n, ps, ok, *_ in d["notes"]:
            for p in str(ps).split():
                new.append(((bar - 1) * S + slot, pc[p[:-1]] + 12 * (int(p[-1]) + 1), max(1, int(n))))
            doubt += not ok
    kept = [n for n in q if n[0] // S not in covered]
    st.update(source=f"language model over MuScriptor runs and the stem ({len(covered)} bars)", machine_notes_kept=len(kept),
              not_certain_rows=doubt)
    return cut_overlaps(sorted(set(kept + new)))


def part_fix(name, q, S, st):
    """Corrections from a review of the finished part (pipeline/llm/part_review.js, tools/part_review.py --apply):
    notes/<name>_fix.json, edits ["del", bar, slot, "C#4"] and ["add", bar, slot, length, "C#4"] (bars 1-based, slots
    0-based within the bar). A "del" that matches no note (the part was rebuilt since the review) is counted, not
    applied."""
    f = W / "notes" / f"{name}_fix.json"
    if not f.exists():
        return q
    notes, gone, added, missed = {(a, p): d for a, p, d in q}, 0, 0, 0
    for e in json.load(open(f))["edits"]:
        k = ((e[1] - 1) * S + e[2], PC[e[-1][:-1]] + 12 * (int(e[-1][-1]) + 1))
        if e[0] == "del":
            if notes.pop(k, None) is None:
                missed += 1
            else:
                gone += 1
        else:
            notes[k] = max(1, int(e[3]))
            added += 1
    st["review"] = f"{gone} notes removed, {added} added" + (f", {missed} edits no longer match" if missed else "")
    return cut_overlaps(sorted((a, p, d) for (a, p), d in notes.items()))


BACKING_LYRICS = []   # [(slot, kana)] of the backing vocal notes, filled by build_parts


def build_parts(slot_t, bar_t=None):
    """All parts on the slot grid, and what was done to each.
    vocal   pipeline/vocal.py: the note model on the lead vocal, plus notes for morae it left without one
    piano   Transkun on the piano stem (when the song has one)
    others  MuScriptor: the whole-mix run decides which parts exist; its runs on the instrumental
            and on the matching stem add the notes the first run missed; a note with no energy at
            its pitch in the stem is dropped"""
    nd, parts, stats, lyrics = W / "notes", {}, {}, []
    if (nd / "lead_game.mid").exists() or (nd / "vocal_some.mid").exists():
        parts["vocal"], lyrics, stats["vocal"] = vocal_part(slot_t)
    def level(f):   # mean power in dB
        y = sf.read(f, dtype="float32")[0]
        return 10 * np.log10((y ** 2).mean() + 1e-12)
    if (nd / "backing_llm.json").exists():
        parts["backing vocal"], stats["backing vocal"], BACKING_LYRICS[:] = backing_part(slot_t)
    elif (nd / "backing_game.mid").exists():
        # the note model finds notes in any leftover (the lead's reverb and bleed): only a real backing stem counts
        gap = level(W / "sep/backing.wav") - level(W / "sep/lead.wav") if (W / "sep/backing.wav").exists() else 0.0
        if gap >= BACKING_MIN_DB:
            parts["backing vocal"], stats["backing vocal"], BACKING_LYRICS[:] = backing_part(slot_t)
        else:
            print(f"backing vocal left out: sep/backing.wav is {-gap:.0f} dB below the lead and no backing_llm.json")
    if (nd / "piano_transkun.mid").exists():
        parts["piano"] = to_slots(read_midi(nd / "piano_transkun.mid", only="piano")["piano"], slot_t)
        stats["piano"] = dict(source="Transkun")
    mix = read_midi(nd / "mix_muscriptor.mid")
    inst = read_midi(nd / "inst_muscriptor.mid") if (nd / "inst_muscriptor.mid").exists() else {}
    for name, notes in mix.items():
        if name in parts or name == "vocal" and "vocal" in parts:
            continue
        q = to_slots(notes, slot_t, drum=name == "drums")
        stats[name] = dict(source="MuScriptor", mix_run=len(q))
        if name != "drums":
            stem_name = name if name in ("guitar", "bass", "piano") else "other"
            extra = [to_slots(inst[name], slot_t)] if name in inst else []
            f = nd / f"stem_{stem_name}_muscriptor.mid"
            if f.exists():
                run = read_midi(f, only=name) if stem_name != "other" else read_midi(f)
                extra += [to_slots(run[name], slot_t)] if name in run else []
            q, added = union(q, extra)
            stats[name].update(runs=1 + len(extra), added_by_other_runs=added)
            wav = W / f"sep/sw/{stem_name}.wav"
            if wav.exists():
                stem = Stem(wav)
                if not stem.silent:
                    keep = [n for n in q if stem.supported(slot_t[n[0]], slot_t[min(n[0] + n[2], len(slot_t) - 1)], n[1])]
                    stats[name]["dropped_no_energy_in_stem"] = len(q) - len(keep)
                    q = keep
            q = inst_llm(name, q, len(slot_t) - 1, stats[name])
        parts[name] = q
    # a stem whose channels hold two instruments (pipeline/run.py multi_lr) becomes parts per channel, each from the run
    # on its own channel with notes without energy in that channel dropped; the merged parts go. Guitar, bass and piano
    # give one part per channel (<stem>_L, <stem>_R). The 'other' stem collects every remaining instrument, so a channel
    # can still hold several: there the model's instrument labels split the channel (other_<label>_L ...), a label
    # with less than LR_MIN_SHARE of the channel's notes joining the largest; a channel left with one label is other_L.
    lr_made = set()   # parts made here: the 'other' stem must not drop the guitar_L, bass_R ... of the stems before it
    for s in ("guitar", "bass", "piano", "other"):
        lr = [nd / f"stem_{s}_{c}_muscriptor.mid" for c in "LR"]
        if not all(f.exists() for f in lr):
            continue
        drop = [s] if s != "other" else [k for k in parts if k not in ("vocal", "backing vocal", "drums", "guitar",
                                                                       "bass", "piano") and k not in lr_made]
        for c, f in zip("LR", lr):
            run = read_midi(f, only=s if s != "other" else None)
            groups = {k: v for k, v in run.items() if k not in ("drums", "vocal") and v}
            if s == "other" and len(groups) > 1:
                total, big = sum(map(len, groups.values())), max(groups, key=lambda k: len(groups[k]))
                merged = {}
                for k, v in groups.items():
                    merged.setdefault(k if len(v) >= LR_MIN_SHARE * total else big, []).extend(v)
                groups = {f"{s}_{k}_{c}": v for k, v in merged.items()} if len(merged) > 1 else {f"{s}_{c}": merged[big]}
            else:
                groups = {f"{s}_{c}": [n for v in groups.values() for n in v]}
            stem = Stem(W / f"sep/sw/{s}_{c}.wav")
            for name, notes in groups.items():
                q = to_slots(notes, slot_t)
                stats[name] = dict(source=f"MuScriptor on the {'left' if c == 'L' else 'right'} channel of the {s} stem",
                                   run=len(q))
                keep = [n for n in q if stem.supported(slot_t[n[0]], slot_t[min(n[0] + n[2], len(slot_t) - 1)], n[1])]
                stats[name]["dropped_no_energy_in_stem"] = len(q) - len(keep)
                parts[name] = inst_llm(name, keep, len(slot_t) - 1, stats[name])
                lr_made.add(name)
        for fam in drop:
            parts.pop(fam, None)
            stats.pop(fam, None)
    # with an inventory (instruments.inventory_parts) the instrument parts are its tracks, or the staves a track is
    # split into, instead of the parts found above; the vocal parts stay. Drums keep the note model's notes
    inv, _ = instruments.usable_inventory(W)
    ips = instruments.inventory_parts(inv) if inv and bar_t is not None else []
    if ips:
        for name in [k for k in parts if k not in ("vocal", "backing vocal")]:
            parts.pop(name)
            stats.pop(name, None)
        for ip in ips:
            if ip["drums"]:   # the score, MIDI, engraving and rendering know a drum part by the name "drums"
                ip = dict(ip, id="drums")
            raw = instruments.part_notes(W, ip, bar_t)
            # the stem of a part with one source: its attacks are placed where the stem's energy rises
            src = ip["sources"][0]["src"] if len(ip["sources"]) == 1 and ip["model"] != "transkun" else None
            wav = W / f"sep/sw/{src}.wav" if src else None
            if ip["drums"] or not raw:
                bias, shift = 0.0, [0.0] * len(raw)
            elif wav and wav.exists():
                lag = attack_lag(raw, Stem(wav), 2 * float(np.median(np.diff(bar_t))))
                bias, shift = -float(np.median(lag)), lag
            else:
                bias = onset_bias(raw, slot_t)
                shift = [-bias] * len(raw)
            q = to_slots([(a + d, z + d, p) for (a, z, p), d in zip(raw, shift)], slot_t, drum=ip["drums"])
            stats[ip["id"]] = dict(source=f"inventory track {ip['track']}"
                                   + (f", pitches {ip['range'][0]}-{ip['range'][1]}" if ip["range"] else "")
                                   + (f", onsets shifted {-bias * 1000:+.0f} ms (median)" if bias else ""), run=len(q))
            parts[ip["id"]] = q if ip["drums"] else inst_llm(ip["id"], q, len(slot_t) - 1, stats[ip["id"]])
    if bar_t is not None:
        for name in [k for k in parts if k not in ("vocal", "backing vocal", "drums")]:
            parts[name] = part_fix(name, parts[name], (len(slot_t) - 1) // (len(bar_t) - 1), stats[name])
    for name, q in parts.items():
        stats[name]["notes"] = len(q)
    return parts, stats, lyrics


def write_midi(parts, grid, path, drums=True):
    S, bars = grid["bpb"] * grid["div"], grid["bars"]
    st = TPQ * 4 // grid["unit"] // grid["div"]  # ticks per slot
    m = miditoolkit.MidiFile(ticks_per_beat=TPQ)
    m.time_signature_changes.append(miditoolkit.TimeSignature(grid["bpb"], grid["unit"], 0))
    bar_q = S * st / TPQ  # quarter notes per bar
    for k in range(len(bars) - 1):
        m.tempo_changes.append(miditoolkit.TempoChange(60 * bar_q / (bars[k + 1] - bars[k]), k * S * st))
    if bars[0] < 0:
        # MIDI time cannot be negative: squeeze the part of bar 1 that lies before the audio
        # starts, so that tick time and audio time agree from the first slot at or after 0 s
        dur = (bars[1] - bars[0]) / S
        z0 = int(np.ceil(-bars[0] / dur))
        lead = max(bars[0] + z0 * dur, 1e-3)
        m.tempo_changes[0] = miditoolkit.TempoChange(60 * (z0 * st / TPQ) / lead, 0)
        m.tempo_changes.insert(1, miditoolkit.TempoChange(60 * bar_q / (bars[1] - bars[0]), z0 * st))
    for name, q in parts.items():
        if name == "drums" and not drums:
            continue
        prog = {"vocal": 52, "backing vocal": 53, "piano": 0}.get(name, 33 if "bass" in name else 26 if "guitar" in name else 48)
        inst = miditoolkit.Instrument(program=prog, is_drum=name == "drums", name=name)
        inst.notes = [miditoolkit.Note(90, max(21, min(108, p)) if name != "drums" else p, a * st, (a + d) * st) for a, p, d in q]
        m.instruments.append(inst)
    m.dump(str(path))
    return st


# ---------------------------------------------------------------- harmony

TEMPLATES = {"": (0, 4, 7), "m": (0, 3, 7), "7": (0, 4, 7, 10), "maj7": (0, 4, 7, 11), "m7": (0, 3, 7, 10),
             "sus4": (0, 5, 7), "sus2": (0, 2, 7), "dim": (0, 3, 6), "5": (0, 7)}
KS_MAJ = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
KS_MIN = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])


def pc_hist(parts, a, z):
    """Duration-weighted pitch-class histogram over slots [a, z); also the lowest sounding pitch class."""
    h, low = np.zeros(12), (999, None)
    for name, q in parts.items():
        if name == "drums":
            continue
        for s, p, d in q:
            ov = min(z, s + d) - max(a, s)
            if ov > 0:
                h[p % 12] += ov * (2 if "bass" in name else 1)
                low = min(low, (p, p % 12))
    return h, low[1]


def chord_from_notes(h, low):
    if h.sum() == 0:
        return None
    h = h / h.sum()
    best = (-9, None)
    for root in range(12):
        for qual, tones in TEMPLATES.items():
            inside = sum(h[(root + i) % 12] for i in tones)
            score = inside - (1 - inside) - 0.04 * len(tones) + (0.1 if root == low else 0) + 0.3 * h[root]
            best = max(best, (score, (root, qual)))
    return best[1]


def parse_lv(label):
    """'F#:min7/b3' -> (root pc, quality, bass pc)."""
    if label in ("N", "X"):
        return None
    root, _, rest = label.partition(":")
    qual, _, bass = rest.partition("/")
    q = {"maj": "", "min": "m", "min7": "m7", "maj7": "maj7", "7": "7"}.get(qual, qual)
    deg = {"1": 0, "b2": 1, "2": 2, "b3": 3, "3": 4, "4": 5, "b5": 6, "5": 7, "#5": 8, "6": 9, "b7": 10, "7": 11, "9": 2}
    return PC[root], q, (PC[root] + deg.get(bass, 0)) % 12


def parse_bachi(label):
    """'F#_D7_E' -> (root pc, quality, bass pc)."""
    root, qual, bass = label.split("_")
    if root == "N":
        return None
    q = {"M": "", "m": "m", "D7": "7", "M7": "maj7", "m7": "m7"}.get(qual, qual)
    return PC[root], q, PC.get(bass, PC[root])


def run_bachi(midi):
    out = OUT / "bachi"
    gpu = max((l.split(", ") for l in subprocess.run(
        ["nvidia-smi", "--query-gpu=index,memory.free", "--format=csv,noheader,nounits"],
        capture_output=True, text=True).stdout.strip().splitlines()), key=lambda x: int(x[1]))[0]
    r = subprocess.run([sys.executable, "inference.py", "--input", str(midi), "--output", str(out),
                        "--checkpoint_dir", str(ROOT / "models/weights/bachi/pop909_film_kdec")],
                       cwd=ROOT / "models/BACHI", env=dict(os.environ, CUDA_VISIBLE_DEVICES=gpu),
                       capture_output=True, text=True)
    f = out / (midi.stem + ".txt")
    if r.returncode or not f.exists():
        sys.exit("BACHI failed:\n" + r.stderr[-2000:])
    return [(float(l.split()[0]), l.split()[1]) for l in f.read_text().splitlines() if l.strip()]


def estimate_key(h):
    if h.sum() == 0:
        return None
    best = max((np.corrcoef(np.roll(prof, k), h)[0, 1], k, mode)
               for k in range(12) for prof, mode in ((KS_MAJ, "major"), (KS_MIN, "minor")))
    return dict(tonic=best[1], mode=best[2], r=round(float(best[0]), 2))


# ---------------------------------------------------------------- output

def main():
    info = sf.info(str(W / "mix.wav"))
    grid = build_grid(W / "beat/beats.tsv", info.duration)
    bars = np.array(grid["bars"])
    S, nb = grid["bpb"] * grid["div"], len(bars) - 1
    slot_t = np.concatenate([np.linspace(bars[k], bars[k + 1], S, endpoint=False) for k in range(nb)] + [bars[-1:]])
    json.dump(grid, open(OUT / "grid.json", "w"), indent=1)
    print(f"grid: {nb} bars of {grid['bpb']}/{grid['unit']}, bar {grid['period']:.3f}s, {S} slots/bar, "
          f"{100 * grid['snapped']:.0f}% of bar lines on a detected beat, first bar line {bars[0]:.2f}s")

    parts, stats, lyrics = build_parts(slot_t, np.asarray(bars))
    if "vocal" in parts and "doubtful" not in stats["vocal"]:  # rule-based part: the same melody sung again is the same notes
        parts["vocal"], stats["vocal"]["repeats"] = theory.repeat_vote(
            parts["vocal"], S, nb, estimate_key(pc_hist(parts, 0, nb * S)[0]))
    for name, s in stats.items():
        print(f"  {name:10} {s}")
    st = write_midi(parts, grid, OUT / "score.mid")
    write_midi(parts, grid, OUT / "pitched.mid", drums=False)
    slots_per_q = TPQ / st

    # chords per cell (a beat in simple metre, a dotted-quarter in compound) from three sources
    cell, ncell = grid["cell"], nb * S // grid["cell"]
    lv = json.load(open(W / "chord/lv.json"))
    bachi = run_bachi(OUT / "pitched.mid")
    b_slot = np.array([q * slots_per_q for q, _ in bachi])
    cells = []
    for c in range(ncell):
        a, z = c * cell, (c + 1) * cell
        t0, t1 = slot_t[a], slot_t[z]
        ov = collections.Counter()
        for seg in lv:
            o = min(t1, seg["end_time"]) - max(t0, seg["start_time"])
            if o > 0:
                ov[seg["chord"]] += o
        c_lv = parse_lv(ov.most_common(1)[0][0]) if ov else None
        ovb = collections.Counter()
        for i, (_, lab) in enumerate(bachi):
            o = min(z, b_slot[i + 1] if i + 1 < len(bachi) else nb * S) - max(a, b_slot[i])
            if o > 0:
                ovb[lab] += o
        c_b = parse_bachi(ovb.most_common(1)[0][0]) if ovb else None
        c_n = chord_from_notes(*pc_hist(parts, a, z))
        roots = [x[0] for x in (c_lv, c_b, c_n) if x]
        top = collections.Counter(roots).most_common(1)[0] if roots else (None, 0)
        cells.append(dict(lv=c_lv, bachi=c_b, notes=c_n, agree=top[1], root=top[0]))

    key = estimate_key(pc_hist(parts, 0, nb * S)[0])
    flat = key and ((key["tonic"] + (3 if key["mode"] == "minor" else 0)) % 12) in (5, 10, 3, 8, 1)
    NAMES = NAMES_FLAT if flat else NAMES_SHARP

    def cname(c):
        if not c:
            return "N"
        return NAMES[c[0]] + c[1] + (f"/{NAMES[c[2]]}" if len(c) > 2 and c[2] != c[0] else "")

    for c in cells:  # the chord to print: a source that has the majority root, BACHI first
        c["main"] = (c["bachi"] if c["bachi"] and c["bachi"][0] == c["root"] else
                     c["lv"] if c["lv"] and c["lv"][0] == c["root"] else c["notes"])

    def pname(p):
        return f"{NAMES[p % 12]}{p // 12 - 1}"

    sections = []
    for s in json.load(open(W / "struct/mix.json")):
        k = int(np.argmin(np.abs(bars[:-1] - s["start"])))
        if sections and sections[-1]["bar"] == k:
            sections.pop()  # shorter than a bar
        sections.append(dict(label=s["label"], bar=k))
    for i, s in enumerate(sections):
        a = s["bar"] * S
        z = (sections[i + 1]["bar"] if i + 1 < len(sections) else nb) * S
        s["key"] = estimate_key(pc_hist(parts, a, z)[0]) if z > a else None

    by_bar = {name: collections.defaultdict(list) for name in parts}
    for name, q in parts.items():
        for a, p, d in q:
            by_bar[name][a // S].append((a % S, p, d))

    DR = {35: "K", 36: "K", 38: "S", 40: "S", 37: "S", 42: "H", 44: "H", 46: "O", 49: "C", 57: "C", 51: "R", 59: "R", 53: "R"}
    kname = lambda k: f"{NAMES[k['tonic']]} {k['mode']}" if k else "?"
    lines = [f"# {W.name}: {nb} bars, {grid['bpb']}/{grid['unit']}, {S} slots per bar, key {kname(key)}",
             "# note = slot:pitch/length-in-slots; [..] = struck together; chords per "
             f"{cell} slots; (?) = the three chord sources disagree, alternatives follow",
             "# drums: K kick, S snare, H closed hat, O open hat, C crash, R ride, T tom/other",
             "# lyrics = slot:morae sung from the vocal note that starts in that slot",
             "# vocal notes added for a mora the note model gave no note (unchecked, bar:slot): "
             + " ".join(f"{a // S + 1}:{a % S}" for a in stats.get("vocal", {}).get("added_at", []))]
    inv, bad = instruments.usable_inventory(W)   # a malformed inventory.json is ignored here, never fatal
    if bad:
        print(f"WARNING {bad}: score.txt is written without the inventory (fix it with tools/inv_check.py)")
    tp, plays = {}, {}   # part -> track ids; track id -> bars (1-based) it plays in
    if inv:
        tracks = inv.get("tracks", [])
        mf = W / "inventory/measure.json"
        fresh = mf.exists() and inv.get("measure_sha") == hashlib.sha1(mf.read_bytes()).hexdigest()
        rtxt = lambda r: ",".join(f"{x}-{y}" if x != y else f"{x}" for x, y in r or [])  # noqa: E731
        tp = instruments.track_parts(inv, list(parts))
        plays = {t["id"]: instruments.ranges_to_set(t.get("bars")) for t in tracks}
        groups = collections.defaultdict(list)
        for p_, ids in tp.items():
            if ids:
                groups[tuple(ids)].append(p_)
        unmapped = [p_ for p_, ids in tp.items() if not ids and p_ not in instruments.VOCAL_PARTS]
        lines += [f"# inventory: {inv.get('count', len(tracks))} instruments + vocals "
                  f"(inventory.json; measure {'ok' if fresh else 'STALE'})"]
        lines += [f"#   {t['id']} {t.get('vocab')} " + ", ".join(f"{x['src']} {x.get('ch', 'LR')}" for x in t.get("sources", []))
                  + f" b{rtxt(t.get('bars'))} {t.get('confidence')}" for t in tracks]
        lines += ["#   parts -> inventory: " + "; ".join(f"{', '.join(ps)} -> {', '.join(ids)}" for ids, ps in groups.items())
                  + f"   unmapped: {', '.join(unmapped) or '-'}",
                  "# marks: '!' = notes in a bar where the inventory says this instrument is silent (leak?);",
                  "#        '~' = the inventory says it plays here but the part has no notes (missed?)"]
    lines.append("")
    sec_at = {s["bar"]: s for s in sections}
    cpb = S // cell
    for k in range(nb):
        if k in sec_at:
            lines += [f"=== {sec_at[k]['label']} (key {kname(sec_at[k]['key'])}) ===", ""]
        cs = []
        for c in cells[k * cpb:(k + 1) * cpb]:
            main = c["main"]
            alts = sorted({cname(x) for x in (c["lv"], c["bachi"], c["notes"]) if x} - {cname(main)})
            cs.append(cname(main) + (f" (? {' '.join(alts)})" if c["agree"] < 2 and alts else ""))
        lines.append(f"bar {k + 1}  t={bars[k]:.2f}s  chords: " + " | ".join(cs))
        for name in parts:
            ev = sorted(by_bar[name].get(k, []))
            on = [i for i in tp.get(name, []) if k + 1 in plays.get(i, ())]   # mapped tracks playing in this bar
            if not ev:
                if on:
                    lines.append(f"~ {name:10} (no notes; inventory: {', '.join(on)})")
                continue
            if name == "drums":
                d = collections.defaultdict(list)
                for a, p, _ in ev:
                    d[DR.get(p, "T")].append(a)
                txt = "  ".join(f"{h} {' '.join(map(str, sorted(set(v))))}" for h, v in sorted(d.items()))
            else:
                grp = collections.defaultdict(list)
                for a, p, dur in ev:
                    grp[(a, dur)].append(p)
                txt = "  ".join(f"{a}:" + (pname(ps[0]) if len(ps) == 1 else "[" + " ".join(pname(p) for p in sorted(ps)) + "]") + f"/{dur}"
                                for (a, dur), ps in sorted(grp.items()))
            lines.append(("!" if tp.get(name) and not on else " ") + f" {name:10} {txt}")
            ly_ = lyrics if name == "vocal" else BACKING_LYRICS if name == "backing vocal" else []
            if any(a // S == k for a, _ in ly_):
                lines.append(f"  {'lyrics':10} " + "  ".join(f"{a % S}:{t}" for a, t in ly_ if a // S == k))
        lines.append("")
    (OUT / "score.txt").write_text("\n".join(lines))

    json.dump(dict(grid=grid, key=key, sections=sections, stats=stats,
                   chords=[{k: (cname(v) if k in ("lv", "bachi", "notes", "main") else v) for k, v in c.items()} for c in cells],
                   parts={n: [list(map(int, x)) for x in q] for n, q in parts.items()}, lyrics=lyrics,
                   backing_lyrics=BACKING_LYRICS,
                   lyrics_text={"vocal": lyric_text(lyrics), "backing vocal": lyric_text(BACKING_LYRICS, backing=True)},
                   **({"inventory": inv} if inv else {})),
              open(OUT / "score.json", "w"), ensure_ascii=False)
    agree = collections.Counter(c["agree"] for c in cells)
    print(f"key {kname(key)}; sections {[(s['label'], s['bar'] + 1, kname(s['key'])) for s in sections]}")
    print(f"chord cells {ncell}: all three sources agree on the root {agree[3]}, two agree {agree[2]}, none {agree[1] + agree[0]}")
    print("wrote", OUT)


if __name__ == "__main__":
    main()
