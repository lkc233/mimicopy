"""Evidence sheet for the instrumentation inventory (docs/INVENTORY.md section 4): inventory/measure.json as text, for
a reader (a language model) who decides how many instruments the song has, which, in which stem and channel, and when.

Usage: .venv-mir/bin/python tools/inv_sheet.py work/<name> [--sec i j] [--all] [--full]   per-section table (default)
       .venv-mir/bin/python tools/inv_sheet.py work/<name> --src <id> [--bars a b]        one line per bar, one source
       .venv-mir/bin/python tools/inv_sheet.py work/<name> --cross [--min 0.7]            cross-source table per section
       .venv-mir/bin/python tools/inv_sheet.py work/<name> --sources                      id, file, run, stereo, song dB
Reads only inventory/measure.json (tools/inv_measure.py).

Default table: one block per section, headed [<name>  b<first>-<last>  s<index>]; a row per source whose section peak
is above ACTIVE_DB (--all: every source; mix and inst always). --sec i j: sections i..j only.
  src     mix, inst, a SW stem (both channels averaged) or <stem>.L / <stem>.R (one channel of a 2-channel stem)
  dB      mean level, dB re the mean power of the whole mix;  pk  the loudest 10 % of the frames;  act  share of frames
          above -40 dB
  lrW     L/R waveform correlation  \   2-channel stems only. low lrW + high lrC: one wide instrument (or a double);
  lrC     L/R chroma correlation     |  both low: two instruments, one per side; both high: one centred instrument
  pan     dB louder on the left (+) or right (-);  side  level of (L-R)/2, dB re the mix   /
  PANNs   top 3 AudioSet instrument labels and mean probability (--full: 5; "Music" and "Musical instrument" are
          never listed)                                                             未用 = no tags.npz
  PE-A(z) top 2 vocabulary keys: z of the text-audio similarity across the keys, within this source (--full: 5):
          which keys the source resembles most                                      未用 = PE-A absent
  MuScriptor  labels of the source's note-model run with >= 5 % of the notes starting here (up to 3, --full: 5),
          and (number of notes); '-' = no run for this source; '=<label> (n)' = the run gave one label to the whole
          song: it names the stem's timbre class and says nothing about what plays in this section
  range poly  (--full) lowest / highest pitched note; 90th percentile of notes sounding at once
  cross:  pairs of sources from two stems (the stem/channel combination that correlates best), over the bars of this
          section where both sound, with chroma, onset or level-envelope r above CROSS_SHOW: c<chroma> o<onset>
          e<envelope> d<dB of b minus a> n<bars>. High c and o and e at a similar level: one instrument split over two
          stems; high e and o with b far below a (d -15 or less): b holds a's leakage. (L ~ R of one stem: lrW / lrC.)
'-' = does not apply or cannot be computed. It decides nothing.
"""
import argparse
import json
import sys
import unicodedata
from pathlib import Path

ACTIVE_DB = -40.0     # rows shown in the default table: section peak above this (as inv_measure ACTIVE_DB)
CROSS_SHOW = 0.7      # cross pairs printed under a section block
MUS_MIN = 0.05        # MuScriptor labels shown: at least this share of the notes


def width(s):
    return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in s)


def pad(s, n, right=False):
    f = " " * max(0, n - width(s))
    return f + s if right else s + f


def table(rows, right):
    """rows: lists of cells; right: set of column indices aligned right"""
    w = [max(width(r[j]) for r in rows) for j in range(len(rows[0]))]
    return [(" " + " ".join(pad(c, w[j], j in right) for j, c in enumerate(r))).rstrip() for r in rows]


def fr(x):
    """a correlation or share as .88 / -.12 / 1.00"""
    if x is None:
        return "-"
    s = f"{x:.2f}"
    return s.replace("0.", ".", 1) if s.startswith(("0.", "-0.")) else s


def fd(x, sign=False):
    if x is None:
        return "-"
    v = int(round(x))
    return f"{v:+d}" if sign and v else str(v)


def tags(v, n, used):
    if not used:
        return "未用"
    if not v:
        return "-"
    return " ".join(f"{k} {fr(p) if abs(p) < 1 else f'{p:.1f}'}" for k, p in v[:n])


def pea(v, n, used):
    if not used:
        return "未用"
    return " ".join(f"{k} {z + 0.0:.1f}".replace(" -0.0", " 0.0") for k, z in v[:n]) if v else "-"


def mus(r, n, one=None):
    if r["mus"] is None:
        return "-"
    if not r["mus_n"]:
        return "(0)"
    if one:
        return f"={one} ({r['mus_n']})"
    lab = [f"{k} {round(100 * v)}%" for k, v in r["mus"].items() if v >= MUS_MIN][:n]
    return " ".join(lab) + f" ({r['mus_n']})"


def cells(D, sid, r, full):
    so = next(s for s in D["sources"] if s["id"] == sid)
    st = so["stereo"]
    c = [fd(r["db"]), fd(r["peak_db"]), fr(r["active"]),
         fr(r["lr_wave"]) if st else "-", fr(r["lr_chroma"]) if st else "-",
         fd(r["pan_db"], True) if st else "-", fd(r["side_db"]) if st else "-",
         tags(r["panns"], 5 if full else 3, D["panns"]), pea(r["pea"], 5 if full else 2, D["pea"]), mus(r, 5 if full else 3, so.get("one_label"))]
    if full:
        c += [f"{r['range'][0]}-{r['range'][1]}" if r["range"] else "-", "-" if r["poly"] is None else f"{r['poly']:g}"]
    return c


HEAD = ["dB", "pk", "act", "lrW", "lrC", "pan", "side", "PANNs", "PE-A(z)", "MuScriptor"]
RIGHT = {1, 2, 3, 4, 5, 6, 7}


def cmax(c):
    return max(c["chroma"] or -1, c["onset"] or -1, c.get("env") or -1)


def sec_tables(D, a, b, show_all, full):
    ids = [s["id"] for s in D["sources"]]
    head = ["src"] + HEAD + (["range", "poly"] if full else [])
    for sc in D["sections"][a:b + 1]:
        i = sc["i"]
        print(f"\n[{sc['name']}  b{sc['bars'][0]}-{sc['bars'][1]}  s{i}]")
        rows = [head]
        for sid in ids:
            r = D["sec"][sid][i]
            if show_all or sid in ("mix", "inst") or (r["peak_db"] is not None and r["peak_db"] > ACTIVE_DB):
                rows.append([sid] + cells(D, sid, r, full))
        for line in table(rows, RIGHT):
            print(line)
        cr = sorted((c for c in D["cross"] if c["sec"] == i and cmax(c) > CROSS_SHOW), key=lambda c: -cmax(c))
        if cr:
            print(" cross: " + "   ".join(f"{c['a']}~{c['b']} c{fr(c['chroma'])} o{fr(c['onset'])} e{fr(c.get('env'))}"
                                          f" d{fd(c.get('ddb'), True)} n{c.get('n', '-')}" for c in cr))


def src_table(D, sid, a, b):
    nb = D["grid"]["nb"]
    first = {sc["bars"][0]: sc["name"] for sc in D["sections"]}
    print(f"[{sid}  b{a}-{b}]")
    rows = [["bar", "sec"] + HEAD + ["range", "poly"]]
    for k in range(max(1, a), min(nb, b) + 1):
        rows.append([str(k), first.get(k, "")] + cells(D, sid, D["bars"][sid][k - 1], False) +
                    cells(D, sid, D["bars"][sid][k - 1], True)[-2:])
    for line in table(rows, {0} | {j + 1 for j in RIGHT}):
        print(line)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("work")
    ap.add_argument("--sec", nargs=2, type=int)
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--full", action="store_true")
    ap.add_argument("--src")
    ap.add_argument("--bars", nargs=2, type=int)
    ap.add_argument("--cross", action="store_true")
    ap.add_argument("--min", type=float, default=CROSS_SHOW)
    ap.add_argument("--sources", action="store_true")
    A = ap.parse_args()
    W = Path(A.work).resolve()
    f = W / "inventory/measure.json"
    if not f.exists():
        sys.exit(f"{f} missing: run tools/inv_measure.py {A.work}")
    D = json.load(open(f))
    nb, K = D["grid"]["nb"], len(D["sections"])
    ids = [s["id"] for s in D["sources"]]
    if A.src:
        if A.src not in ids:
            sys.exit(f"unknown source {A.src}; sources: {' '.join(ids)}")
        a, b = A.bars or (1, nb)
        src_table(D, A.src, a, b)
    elif A.cross:
        print(f"# {D['name']}: cross-source correlation per section, pairs of stems over the bars where both sound "
              f"(chroma, onset or level envelope >= {A.min:g})")
        for sc in D["sections"]:
            cr = [c for c in D["cross"] if c["sec"] == sc["i"] and cmax(c) >= A.min]
            cr.sort(key=lambda c: -cmax(c))
            print(f"[{sc['name']}  b{sc['bars'][0]}-{sc['bars'][1]}  s{sc['i']}]" + ("" if cr else "  -"))
            w = max([width(f"{c['a']} ~ {c['b']}") for c in cr] or [0])
            for c in cr:
                print(f"  {pad(c['a'] + ' ~ ' + c['b'], w)}   chroma {pad(fr(c['chroma']), 4, True)}  onset {pad(fr(c['onset']), 4, True)}"
                      f"  env {pad(fr(c.get('env')), 4, True)}  b-a {pad(fd(c.get('ddb'), True), 3, True)} dB  bars {c.get('n', '-')}")
    elif A.sources:
        rows = [["id", "file", "run", "stereo", "song dB"]]
        for s in D["sources"]:
            rows.append([s["id"], s["file"], s["run"] or "-", "yes" if s["stereo"] else "-", fd(D["song"][s["id"]]["db"])])
        for line in table(rows, {4}):
            print(line)
    else:
        print(f"# {D['name']}: {nb} bars, {K} sections, {len(ids)} sources; PANNs {'ok' if D['panns'] else '未用'}; "
              f"PE-A {'ok' if D['pea'] else '未用'}" + (f" ({D['pea_note']})" if D.get("pea_note") else ""))
        one = [f"{s['id']} {s['one_label']}" for s in D["sources"] if s.get("one_label")]
        if one:
            print("# one label for the whole run (MuScriptor '=<label>': the timbre class, not per-section evidence): "
                  + ", ".join(one))
        a, b = A.sec or (0, K - 1)
        sec_tables(D, a, b, A.all, A.full)


if __name__ == "__main__":
    main()
