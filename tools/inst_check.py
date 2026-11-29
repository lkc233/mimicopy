"""Check an instrument passage written by the transcriber against the evidence: format, what was invented, what the
note model's runs agreed on and was dropped, possible vocal leak, range and idiom.

Usage: .venv-mir/bin/python tools/inst_check.py work/<name> <part> <file.json>     one passage file
       .venv-mir/bin/python tools/inst_check.py work/<name> <part> --all           every file in notes/<part>_llm/
       add --quiet to print only the summary and the problems

A passage file is notes/<part>_llm/<first>-<last>.json (bars zero-padded to 3 digits):
    {"bars": [first, last],
     "notes": [[bar, slot, length, "B2 F#3", certain], ...],     pitches struck together in one row, sharps only
     "remarks": "..."}
A note on the vocal's pitch is reported with the energy at that pitch in the part's stem against the lead vocal stem
(leak left by the separation is 10-30 dB weaker than the voice; a real instrument note is about as strong or stronger).
It decides nothing: every report can be right (a note the stem hides under the vocal, a real unison with the voice).
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import inst_sheet as X  # noqa: E402  (reads sys.argv[1] = work dir)

PC = {n: i for i, n in enumerate(X.NAMES)}
RANGE = {"bass": (23, 67), "guitar": (38, 88)}   # 5-string bass B0-G4; guitar drop-D D2 to E6
MAXN = {"bass": 2, "guitar": 6}


def midi(p):
    m = re.fullmatch(r"([A-G]#?)(-?\d)", p)
    return PC[m.group(1)] + 12 * (int(m.group(2)) + 1) if m and m.group(1) in PC else None


def load(f):
    d = json.load(open(f))
    a, b = d["bars"]
    rows, bad = [], []
    for r in d["notes"]:
        try:
            bar, slot, n, ps, ok = r[:5]
            ms = [midi(p) for p in str(ps).split()]
            if None in ms or not (a <= bar <= b) or not (0 <= slot < X.S) or n < 1 or not ms:
                raise ValueError
            rows += [((bar - 1) * X.S + slot, m, int(n), bool(ok)) for m in ms]
        except (ValueError, TypeError):
            bad.append(r)
    return a, b, rows, bad, d.get("remarks", "")


def check(part, files, quiet):
    R = X.runs(part)
    C = X.candidates(R)
    wav = W / f"sep/sw/{X.stem_name(part)}.wav"
    st = X.Stem(wav) if wav.exists() else None
    voc = {}
    for a, p, d in X.D["parts"].get("vocal", []):
        voc[a] = p
    t = X.slot_t
    leak = None
    sup = lambda i, p, n: st is None or st.supported(t[i], t[min(i + n, len(t) - 1)], p)
    tot = dict(notes=0, runs_none=0, invented=0, consensus=0, consensus_kept=0, leak=0, leak_weak=0, problems=0)
    for f in files:
        a, b, rows, bad, _ = load(f)
        written = {(i, p) for i, p, n, ok in rows}
        near = lambda i, p, S=written: any((i + e, p) in S for e in (-1, 0, 1))
        if bad:
            print(f"{f.name}: BAD ROWS (fix the format): {bad[:5]}")
            tot["problems"] += len(bad)
        lo, hi = RANGE.get(X.base(part), (21, 108))
        for k in range(a - 1, b):
            out = []
            mine = [(i, p, n) for i, p, n, ok in rows if k * X.S <= i < (k + 1) * X.S]
            tot["notes"] += len(mine)
            for i, p, n in mine:
                inrun = any(p == q and abs(i - j) <= 1 for j in range(i - 1, i + 2) for q, _, _ in C.get(j, []))
                if not inrun:
                    tot["runs_none"] += 1
                    if not sup(i, p, n):
                        tot["invented"] += 1
                        out.append(f"no evidence {i % X.S}:{X.pname(p)} (no run has it, no energy at that pitch in the stem)")
                if not lo <= p <= hi:
                    out.append(f"range {i % X.S}:{X.pname(p)}")
                v = next((voc[j] for j in (i - 1, i, i + 1) if j in voc), None)
                if v == p:
                    tot["leak"] += 1
                    leak = leak or X.Leak(part)
                    db, r = leak(i, p, n)
                    tot["leak_weak"] += db < -10 and r > 0.5
                    out.append(f"vocal? {i % X.S}:{X.pname(p)} starts with the same vocal note; at that pitch the stem is "
                               f"{db:+.0f} dB against the lead vocal, envelope r={r:.2f}"
                               + (" (weak and following the voice: leak likely)" if db < -10 and r > 0.5 else
                                  " (weak, but not following the voice: a quiet instrument note?)" if db < -10 else " (as strong as the voice: an instrument note)" if db > -5 else ""))
            for s in range(X.S):
                i = k * X.S + s
                for p, n, tags in C.get(i, []):
                    if len(tags) == 3 and sup(i, p, n):
                        tot["consensus"] += 1
                        if near(i, p):
                            tot["consensus_kept"] += 1
                        else:
                            out.append(f"dropped {s}:{X.pname(p)}/{n} (all three runs and the stem have it)")
                same = sorted(p for j, p, n in mine if j == i)
                if len(same) > MAXN.get(X.base(part), 10):
                    out.append(f"idiom {s}: {len(same)} notes struck at once")
                if X.base(part) == "bass" and len(same) == 2 and same[1] - same[0] not in (7, 12):
                    out.append(f"idiom {s}: bass double stop {' '.join(map(X.pname, same))} (not a fifth or an octave)")
            tot["problems"] += sum(not o.startswith("dropped") for o in out)
            if out or not quiet:
                print(f"bar {k + 1}: {len(mine)} notes" + ("".join(f"\n   {o}" for o in out) if out else ""))
    c = tot["consensus"]
    print(f"SUMMARY {part}: {tot['notes']} notes; consensus notes kept {tot['consensus_kept']}/{c}"
          f" ({100 * tot['consensus_kept'] / max(1, c):.0f}%); not in any run {tot['runs_none']} (no evidence {tot['invented']});"
          f" same as the vocal {tot['leak']} (weaker than the voice by >10 dB and following it: {tot['leak_weak']}); problems {tot['problems']}")


if __name__ == "__main__":
    W = X.W
    part = sys.argv[2]
    quiet = "--quiet" in sys.argv
    files = sorted((W / f"notes/{part}_llm").glob("*.json")) if sys.argv[3] == "--all" else [Path(sys.argv[3])]
    check(part, files, quiet)
