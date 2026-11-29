"""The violin's slurs (bowing) in a violin-and-piano section: check them, or rewrite them from the lyrics.

Usage: .venv-mir/bin/python tools/duo_bowing.py work/<name> <section.ly> [...]          report
       .venv-mir/bin/python tools/duo_bowing.py work/<name> --fix <section.ly> [...]    rewrite the slurs, in place

The rule (pipeline/llm/duo_guide.md): the violin bows like the singer sings — one syllable, one bow. A slur joins
only the notes sung on ONE syllable (a melisma: a turn, a run on one vowel). So, where the voice sings:
  - a slur over notes of two or more syllables is wrong (the violin would not re-articulate the words);
  - a slur over a rest, or through the singer's breath, is wrong;
  - the notes the violin plays on one syllable (two or more) belong under one slur.
Where nobody sings (a lead line of the record), slurs are free, but not over a rest, not longer than a bow (3 s),
and not over the same pitch struck again (that sounds tied).
--fix removes every slur in the sung bars (and every faulty one elsewhere) and writes one slur per melisma.
LilyPond itself reports where each note, rest, tie and slur is (an engraver in the check score), so the slurs
are found and placed by their position in the file, not by guessing at the text.
"""
import json
import re
import subprocess
import sys
import tempfile
from fractions import Fraction
from pathlib import Path

from piano_check import LILYPOND, name

LOGGER = r"""
#(define (log-ev kind)
  (lambda (engraver ev)
    (let* ((ctx (ly:translator-context engraver))
           (loc (ly:input-file-line-char-column (ly:event-property ev 'origin)))
           (m (ly:context-property ctx 'measurePosition))
           (p (ly:event-property ev 'pitch #f))
           (d (ly:event-property ev 'duration #f)))
      (ly:message "EV ~a ~a ~a ~a ~a ~a ~a ~a ~a" kind (car loc) (cadr loc) (caddr loc)
        (ly:context-property ctx 'currentBarNumber) (ly:moment-main m) (ly:moment-grace m)
        (if p (+ 60 (ly:pitch-semitones p)) (ly:event-property ev 'span-direction 0))
        (if d (ly:moment-main (ly:duration->moment d)) 0)))))
#(define (bowing-logger context)
  (make-engraver
    (listeners
      ((note-event engraver ev) ((log-ev 'note) engraver ev))
      ((slur-event engraver ev) ((log-ev 'slur) engraver ev))
      ((tie-event engraver ev) ((log-ev 'tie) engraver ev))
      ((rest-event engraver ev) ((log-ev 'rest) engraver ev))
      ((multi-measure-rest-event engraver ev) ((log-ev 'rest) engraver ev)))))
"""
MAX_BOW = 3.0  # seconds


def events(vn, D, first):
    """every note / rest / tie / slur of the violin block: dict(kind, line, col, slot, grace, pitch|dir, dur)"""
    from duo_check import glob
    G = D["grid"]
    tmp = Path(tempfile.mkdtemp())
    (tmp / "vn.ily").write_text(vn + "\n", encoding="utf-8")
    (tmp / "x.ly").write_text(f"""\\version "2.24.0"
{LOGGER}
\\score {{ \\new Staff {{ {glob(D, first)} \\include "vn.ily" }}
  \\layout {{ \\context {{ \\Voice \\consists #bowing-logger }} }} }}
""", encoding="utf-8")
    r = subprocess.run([str(LILYPOND), "-dno-print-pages", "-o", str(tmp / "x"), str(tmp / "x.ly")],
                       capture_output=True, text=True)
    per_whole = G["div"] * G["unit"]
    S = G["bpb"] * G["div"]
    out = []
    for l in r.stderr.splitlines():
        if not l.startswith("EV ") or "vn.ily" not in l:
            continue
        k, f, line, col, bar, pos, grace, p, d = [re.sub(r"\[.*\]$", "", x) for x in l.split()[1:]]
        out.append(dict(kind=k, line=int(line), col=int(col),
                        slot=float((int(bar) - 1) * S + Fraction(pos) * per_whole),
                        grace=Fraction(grace) != 0, val=int(p), dur=float(Fraction(d) * per_whole)))
    return out


def analyse(ev, D, rng):
    """onsets of the violin, its slurs, the syllables sung, and what is wrong with the slurs"""
    G = D["grid"]
    S = G["bpb"] * G["div"]
    sec = G["period"] / S
    lo, hi = (rng[0] - 1) * S, rng[1] * S
    tied = {round(e["slot"], 3) for e in ev if e["kind"] == "tie"}
    on = {}
    for e in ev:
        if e["kind"] == "note" and not e["grace"]:
            o = on.setdefault(round(e["slot"], 3), dict(slot=e["slot"], end=e["slot"] + e["dur"], pitches=[], toks=[]))
            o["pitches"].append(e["val"])
            o["toks"].append((e["line"], e["col"]))
    ons = [on[k] for k in sorted(on)]
    for i, o in enumerate(ons):   # a note tied from the previous one is not a new bow stroke
        prev = ons[i - 1] if i else None
        o["cont"] = bool(prev and round(prev["slot"], 3) in tied and set(prev["pitches"]) == set(o["pitches"]))
    # syllables: a mora's note and the melisma notes after it; it lasts until its last note ends
    starts = sorted(s for s, _ in D.get("lyrics", []))
    voc = sorted(n for n in D["parts"].get("vocal", []) if lo - S <= n[0] < hi + S)
    syl = []
    for v in voc:
        if v[0] in starts or not syl:
            syl.append([v[0], v[0] + v[2]])
        else:
            syl[-1][1] = max(syl[-1][1], v[0] + v[2])
    sung = lambda t: any(a - 0.01 <= t < b - 0.01 for a, b in syl)
    which = lambda t: next((i for i, (a, b) in enumerate(syl) if a - 0.01 <= t < b - 0.01), None)
    # slurs: start/stop events in order
    slurs, stack = [], []
    for e in sorted((e for e in ev if e["kind"] == "slur"), key=lambda e: (e["slot"], e["val"] > 0)):
        if e["val"] < 0:
            stack.append(e)
        elif stack:
            s = stack.pop()
            slurs.append(dict(start=s, stop=e, a=s["slot"], b=e["slot"]))
    issues = []
    for sl in slurs:
        inside = [o for o in ons if sl["a"] - 0.01 <= o["slot"] <= sl["b"] + 0.01]
        sl["notes"] = inside
        bar = int(sl["a"]) // S + 1
        probs = []
        gaps = [x for x, y in zip(inside, inside[1:]) if y["slot"] - x["end"] > 0.05]
        if gaps:
            probs.append("over a rest")
        in_sung = sung(sl["a"]) or sung(sl["b"]) or any(sung(o["slot"]) for o in inside)
        if in_sung:
            sy = {which(o["slot"]) for o in inside if not o["cont"]}
            if len(sy) > 1:
                probs.append(f"over {len(sy - {None})} syllables{' and an unsung gap' if None in sy else ''}")
        else:
            if (sl["b"] - sl["a"]) * sec > MAX_BOW:
                probs.append(f"longer than a bow ({(sl['b'] - sl['a']) * sec:.1f} s)")
            if any(not y["cont"] and set(x["pitches"]) == set(y["pitches"]) for x, y in zip(inside, inside[1:])):
                probs.append("the same pitch struck again under it (sounds tied)")
        sl["sung"], sl["bad"] = in_sung, probs
        if probs:
            issues.append((bar, f"bowing slur {inside[0]['slot'] % S:g}:{name(inside[0]['pitches'][0])}-"
                                f"{inside[-1]['slot'] % S:g}:{name(inside[-1]['pitches'][0])} " + ", ".join(probs) +
                           (": one syllable per bow, a slur only over one syllable's notes" if in_sung else "")))
    # melismas: two or more violin strokes inside one syllable, without a rest between them
    want = []
    for a, b in syl:
        if not (lo <= a < hi):
            continue
        g = [o for o in ons if a - 0.01 <= o["slot"] < b - 0.01]
        strokes = [o for o in g if not o["cont"]]
        if len(strokes) < 2 or any(y["slot"] - x["end"] > 0.05 for x, y in zip(g, g[1:])):
            continue
        want.append((strokes[0], g[-1]))
        if not any(sl["a"] - 0.01 <= strokes[0]["slot"] and g[-1]["slot"] <= sl["b"] + 0.01 for sl in slurs):
            issues.append((int(a) // S + 1, f"bowing {len(strokes)} notes on one syllable at {a % S:g} "
                                             f"({'-'.join(name(o['pitches'][0]) for o in strokes)}): slur them (one bow)"))
    return ons, slurs, want, issues


def offset(lines, line, col):
    return sum(len(l) + 1 for l in lines[:line - 1]) + col


def token_end(text, i):
    """the end of the note or chord (with its duration) that starts at i"""
    k = text.rfind("<", 0, i)
    if k >= 0 and text[k + 1:k + 2] != "<" and ">" not in text[k:i]:   # inside a chord
        i = text.index(">", i) + 1
    else:
        i = re.compile(r"[a-g][a-z]*[',]*[!?]?").match(text, i).end()
    return re.compile(r"(\d+\.*)?(\*\d+(/\d+)?)?").match(text, i).end()


def fix(vn, D, first, last):
    ev = events(vn, D, first)
    ons, slurs, want, _ = analyse(ev, D, (first, last))
    lines = vn.split("\n")
    edits = []  # (position, delete n chars, insert text)
    for sl in slurs:
        if sl["sung"] or sl["bad"]:
            for e, ch in ((sl["start"], "("), (sl["stop"], ")")):
                p = offset(lines, e["line"], e["col"])
                if vn[p] != ch:
                    sys.exit(f"slur at line {e['line']} col {e['col']} is not at a '{ch}' (got {vn[p:p + 10]!r})")
                edits.append((p, 1, ""))
    for a, b in want:
        for o, ch in ((a, "("), (b, ")")):
            line, col = max(o["toks"])
            edits.append((token_end(vn, offset(lines, line, col)), 0, ch))
    for p, n, s in sorted(edits, key=lambda x: (x[0], x[2] == ""), reverse=True):
        vn = vn[:p] + s + vn[p + n:]
    return vn, len([s for s in slurs if s["sung"] or s["bad"]]), len(want)


def main():
    from duo_check import blocks
    W = Path(sys.argv[1]).resolve()
    D = json.load(open(W / "score/score.json"))
    do_fix = "--fix" in sys.argv
    for f in [Path(a) for a in sys.argv[2:] if a != "--fix"]:
        text = f.read_text(encoding="utf-8")
        m = re.search(r"%%\s*bars\s+(\d+)\s*-\s*(\d+)", text)
        first, last = int(m.group(1)), int(m.group(2))
        vn = blocks(text)[0]
        if do_fix:
            new, removed, added = fix(vn, D, first, last)
            f.write_text(text.replace(vn, new, 1), encoding="utf-8")
            print(f"{f.name}: removed {removed} slurs, wrote {added} (one per melisma)")
            vn = new
        _, slurs, want, issues = analyse(events(vn, D, first), D, (first, last))
        print(f"{f.name}: {len(slurs)} slurs, {len(want)} melismas, {len(issues)} bowing problems")
        for bar, msg in issues:
            print(f"  bar {bar}: {msg}")


if __name__ == "__main__":
    main()
