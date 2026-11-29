"""The instrument vocabulary (pipeline/inventory_vocab.json) and the shared helpers of the instrumentation inventory
(docs/INVENTORY.md sections 0, 1, 5 and 9): sources, bar grid, sections, bar ranges, the inventory file, the
"## 配器" lines of ear_checks.md and the part -> inventory track mapping.

Usage: import instruments  (sys.path holds pipeline/)                         from any venv: the standard library only at
                                                                              import time; numpy / soundfile are imported
                                                                              inside grid(), sections() and sources()
       .venv-mir/bin/python pipeline/instruments.py                          validate the vocabulary, one line per entry
       .venv-mir/bin/python pipeline/instruments.py <key> ...                 the full entries (a wrong key names the 3 closest)
       .venv-mir/bin/python pipeline/instruments.py --ear work/<name>         the parsed "## 配器" lines and their errors
       .venv-mir/bin/python pipeline/instruments.py --sources work/<name>     the sources with their files and note-model runs

Vocabulary entry fields: family role_hint gm muscriptor approx panns pea render clef range max_poly confusable engrave zh
(meaning in docs/INVENTORY.md section 1). The vocabulary is generic: no entry, range or prompt is tied to a song.
validate() checks every field, and checks the MuScriptor names against the installed muscriptor/tokenizer/mt3.py and
the PANNs labels against models/panns/class_labels_indices.csv when those files exist.

Source ids, in this order: mix, inst, the SW stems (vocals drums bass guitar piano other), then <s>.L / <s>.R for each
SW stem file with 2 channels (cut in memory by the tools; sep/sw/*_L.wav are never read). A source dict is
{"id", "stem", "ch", "file", "run", "nch"}: stem is None for mix and inst; ch is "LR" for a whole file, "L" or "R".
It decides nothing.
"""
import ast
import copy
import difflib
import functools
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VOCAB_FILE = ROOT / "pipeline/inventory_vocab.json"
PANNS_CSV = ROOT / "models/panns/class_labels_indices.csv"
SCORE_PY = ROOT / "pipeline/score.py"
RENDER_PY = ROOT / "pipeline/render.py"
MT3_PY = next(iter(sorted(ROOT.glob(".venv-mus/lib/python*/site-packages/muscriptor/tokenizer/mt3.py"))), None)

# the names of muscriptor/tokenizer/mt3.py MT3_FULL_PLUS_GROUP_NAMES, in order: the labels a run's tracks carry
# (track name with '_' for ' ') and the only names its --instruments option takes; "drums" is the drum track's label
MT3_GROUPS = ("acoustic_piano", "electric_piano", "chromatic_percussion", "organ", "acoustic_guitar",
              "clean_electric_guitar", "distorted_electric_guitar", "acoustic_bass", "electric_bass", "violin", "viola",
              "cello", "contrabass", "orchestral_harp", "timpani", "string_ensemble", "synth_strings", "voice",
              "orchestra_hit", "trumpet", "trombone", "tuba", "french_horn", "brass_section", "soprano_and_alto_sax",
              "tenor_sax", "baritone_sax", "oboe", "english_horn", "bassoon", "clarinet", "flutes", "synth_lead",
              "synth_pad", "drums")
FAMILIES = ("vocal", "winds", "brass", "keys", "organ", "synth", "guitar", "plucked", "strings", "bass", "perc", "drums")
ROLES = ("melody", "solo", "counter", "chords", "pad", "rhythm", "riff", "arp", "bass", "perc", "fx")
KINDS = ("stereo_one", "two", "one", "mixed")
SW_STEMS = ("vocals", "drums", "bass", "guitar", "piano", "other")   # pipeline/run.py SW_STEMS
CHANNELS = ("LR", "L", "R")
CLEFS = ("treble", "bass", "treble_8", "grand", "perc")
RENDER_KEYS = ("drums", "bass", "guitar", "piano", "vocal", "violin", "string")   # pipeline/render.py LIB keys
REQUIRED = ("family", "role_hint", "gm", "muscriptor", "panns", "pea", "render", "clef", "range", "max_poly",
            "engrave", "zh")
DEFAULTS = {"approx": False, "confusable": None}
DRUM_RANGE = [35, 81]   # GM drum notes the drum-family entries cover
KEY_RE = re.compile(r"[a-z0-9_]+$")
ID_RE = re.compile(r"[a-z0-9_]+?(_[LR])?$")   # track ids: [a-z0-9_]+ plus the "vocab key + _L/_R" suffix (as inv_check)
VOCAL_PARTS = ("vocal", "backing vocal")   # score.py parts that are not inventory tracks


# ---------------------------------------------------------------- vocabulary

@functools.lru_cache(maxsize=1)
def _raw():
    return json.loads(VOCAB_FILE.read_text())


def vocab():
    """All entries, in file order, with the defaults filled in (a copy: callers may change it)."""
    return {k: {**DEFAULTS, **copy.deepcopy(e)} for k, e in _raw()["instruments"].items()}


def entry(key):
    v = vocab()
    if key not in v:
        raise KeyError(f"{key!r} is not in the vocabulary; closest: {', '.join(difflib.get_close_matches(key, v, 3, 0))}")
    return v[key]


def confusable(key):
    """The other keys of key's confusable group, in file order ([] when it has none)."""
    g = entry(key)["confusable"]
    return [k for k, e in vocab().items() if g and k != key and e["confusable"] == g]


def by_muscriptor(label):
    """The keys whose muscriptor list holds this run label (e.g. 'organ', 'distorted_electric_guitar')."""
    return [k for k, e in vocab().items() if label in e["muscriptor"]]


def panns_classes():
    """Sorted union of every entry's panns labels and panns_extra: the instrument subset the sheet shows."""
    return sorted({c for e in vocab().values() for c in e["panns"]} | set(_raw()["panns_extra"]))


def pea_prompts():
    """(key, prompt) for every PE-A prompt, keys sorted, prompts in entry order."""
    v = vocab()
    return [(k, p) for k in sorted(v) for p in v[k]["pea"]]


def vocab_sha():
    return hashlib.sha1(VOCAB_FILE.read_bytes()).hexdigest()


def _mt3_names():
    """MT3_FULL_PLUS_GROUP_NAMES keys from the installed muscriptor, read with ast (None when it is not there)."""
    if not MT3_PY:
        return None
    for n in ast.walk(ast.parse(MT3_PY.read_text())):
        t = n.target if isinstance(n, ast.AnnAssign) else n.targets[0] if isinstance(n, ast.Assign) else None
        if isinstance(t, ast.Name) and t.id == "MT3_FULL_PLUS_GROUP_NAMES" and isinstance(n.value, ast.Dict):
            return tuple(k.value for k in n.value.keys)
    return None


def _render_keys():
    """The first element of each pipeline/render.py LIB tuple, read with ast (RENDER_KEYS when it cannot be read)."""
    try:
        for n in ast.parse(RENDER_PY.read_text()).body:
            if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "LIB":
                return tuple(e.elts[0].value for e in n.value.elts if e.elts[0].value)
    except (OSError, SyntaxError, AttributeError):
        pass
    return RENDER_KEYS


def validate(csv=None):
    """Problems in the vocabulary file, one string each ([] = ok). csv: an AudioSet class_labels_indices.csv to check
    the PANNs labels against (default models/panns/...; the check is skipped when the file is missing)."""
    err = []
    try:
        raw = json.loads(VOCAB_FILE.read_text())
    except (OSError, ValueError) as e:
        return [f"{VOCAB_FILE.name}: {e}"]
    if set(raw) != {"version", "panns_extra", "instruments"}:
        err.append(f"top-level keys {sorted(raw)} != ['instruments', 'panns_extra', 'version']")
    mt3 = _mt3_names()
    if mt3 is not None and mt3 != MT3_GROUPS:
        err.append(f"MT3_GROUPS differs from {MT3_PY}: {mt3}")
    csv = Path(csv) if csv else PANNS_CSV
    labels = None
    if csv.exists():
        import csv as _csv
        labels = {r["display_name"] for r in _csv.DictReader(open(csv, newline=""))}
        err += [f"panns_extra: {c!r} is not an AudioSet label" for c in raw.get("panns_extra", []) if c not in labels]
    rk = set(_render_keys()) | {"gm"}
    groups = {}
    for k, e in raw.get("instruments", {}).items():
        p = lambda m: err.append(f"{k}: {m}")  # noqa: E731
        if not KEY_RE.match(k) or k == "unlisted":
            p("bad key (must be [a-z0-9_]+ and not 'unlisted')")
        for f in REQUIRED:
            if f not in e:
                p(f"missing field {f}")
        for f in set(e) - set(REQUIRED) - set(DEFAULTS):
            p(f"unknown field {f}")
        e = {**DEFAULTS, **e}
        drum = e.get("family") == "drums"
        if e.get("family") not in FAMILIES:
            p(f"family {e.get('family')!r} not in {FAMILIES}")
        if e.get("role_hint") not in ROLES:
            p(f"role_hint {e.get('role_hint')!r} not in {ROLES}")
        gm = e.get("gm")
        if not isinstance(gm, int) or not 0 <= gm <= 127 or (drum and gm != 0):
            p(f"gm {gm!r}: an int 0-127, 0 for the drums family")
        ms = e.get("muscriptor", [])
        if not isinstance(ms, list) or (not ms and not drum):
            p("muscriptor must be a list, empty only for the drums family")
        else:
            p_bad = [m for m in ms if m not in MT3_GROUPS]
            if p_bad:
                p(f"muscriptor {p_bad} not in MT3_GROUPS")
        if not isinstance(e["approx"], bool):
            p("approx must be a bool")
        pn = e.get("panns", [])
        if not isinstance(pn, list):
            p("panns must be a list")
        elif labels is not None and [c for c in pn if c not in labels]:
            p(f"panns {[c for c in pn if c not in labels]} are not AudioSet labels")
        pea = e.get("pea", [])
        if not (isinstance(pea, list) and 2 <= len(pea) <= 3 and all(isinstance(x, str) and x for x in pea)):
            p("pea must be 2-3 prompts")
        if e.get("render") not in rk:
            p(f"render {e.get('render')!r} not in {sorted(rk)}")
        if e.get("clef") not in CLEFS:
            p(f"clef {e.get('clef')!r} not in {CLEFS}")
        r = e.get("range")
        if not (isinstance(r, list) and len(r) == 2 and all(isinstance(x, int) for x in r) and 0 <= r[0] < r[1] <= 127):
            p(f"range {r!r}: [lo, hi] MIDI pitches, lo < hi")
        elif drum and r != DRUM_RANGE:
            p(f"range of a drums-family entry must be {DRUM_RANGE}")
        if not isinstance(e.get("max_poly"), int) or e.get("max_poly", 0) < 1:
            p("max_poly must be an int >= 1")
        c = e["confusable"]
        if c is not None and not (isinstance(c, str) and KEY_RE.match(c)):
            p(f"confusable {c!r}: a group name [a-z0-9_]+ or null")
        elif c:
            groups.setdefault(c, []).append(k)
        en = e.get("engrave")
        if not (isinstance(en, list) and len(en) == 2 and all(isinstance(x, str) and x for x in en)):
            p("engrave must be [full name, abbreviation]")
        if not (isinstance(e.get("zh"), str) and e.get("zh")):
            p("zh must be a non-empty string")
    err += [f"confusable group {g!r} has only {ks[0]}" for g, ks in groups.items() if len(ks) < 2]
    return err


# ---------------------------------------------------------------- sources, grid, sections

def _run(W, name):
    f = W / f"notes/{name}_muscriptor.mid"
    return f if f.exists() else None


def sources(W):
    """The analysed sources of work dir W, in the fixed order (module docstring). A missing file leaves its source out."""
    import soundfile as sf
    W = Path(W)
    out = []
    for sid, f in (("mix", W / "mix.wav"), ("inst", W / "sep/instrumental.wav")):
        if f.exists():
            out.append(dict(id=sid, stem=None, ch="LR", file=f, run=_run(W, sid), nch=sf.info(str(f)).channels))
    stereo = []
    for s in SW_STEMS:
        f = W / f"sep/sw/{s}.wav"
        if not f.exists():
            continue
        run = _run(W, f"stem_{s}")
        if s == "piano" and run is None:   # the run.py piano-stem probe (never named stem_piano_*: build_parts reads those)
            run = _run(W, "probe_piano")
        n = sf.info(str(f)).channels
        out.append(dict(id=s, stem=s, ch="LR", file=f, run=run, nch=n))
        if n == 2:
            stereo.append((s, f))
    for s, f in stereo:
        for ch in "LR":
            out.append(dict(id=f"{s}.{ch}", stem=s, ch=ch, file=f, run=_run(W, f"stem_{s}_{ch}"), nch=2))
    return out


@functools.lru_cache(maxsize=1)
def _grid_ns():
    """cluster_base and build_grid from pipeline/score.py, exec'd alone (importing score.py reads sys.argv and makes
    directories), so the bars are exactly the ones score.py makes."""
    import numpy as np
    tree = ast.parse(SCORE_PY.read_text())
    fns = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in ("cluster_base", "build_grid")]
    ns = {"np": np}
    exec(compile(ast.Module(body=fns, type_ignores=[]), str(SCORE_PY), "exec"), ns)
    return ns


def grid(W):
    """score.py's bar grid for W: build_grid(beat/beats.tsv, duration of mix.wav). Keys as build_grid returns them."""
    import soundfile as sf
    W = Path(W)
    return _grid_ns()["build_grid"](W / "beat/beats.tsv", sf.info(str(W / "mix.wav")).duration)


def sections(W, bars):
    """struct/mix.json sections on the bars, by score.py main()'s rule: a section starts at the bar line nearest its
    start; of two that land on the same bar the earlier is dropped. [{"i", "label", "n", "name", "bars": [a, b]}]."""
    import numpy as np
    b = np.asarray(bars, float)
    nb = len(b) - 1
    ks = []
    for s in json.load(open(Path(W) / "struct/mix.json")):
        k = int(np.argmin(np.abs(b[:-1] - s["start"])))
        if ks and ks[-1][1] == k:
            ks.pop()
        ks.append((s["label"], k))
    out, seen = [], {}
    for i, (lab, k) in enumerate(ks):
        seen[lab] = seen.get(lab, 0) + 1
        z = ks[i + 1][1] if i + 1 < len(ks) else nb
        out.append(dict(i=i, label=lab, n=seen[lab], name=f"{lab} {seen[lab]}", bars=[k + 1, z]))
    return out


# ---------------------------------------------------------------- bar ranges, inventory, ear lines

def ranges_to_set(r):
    return {k for a, b in (r or []) for k in range(a, b + 1)}


def set_to_ranges(s):
    out = []
    for k in sorted(s):
        if out and k == out[-1][1] + 1:
            out[-1][1] = k
        else:
            out.append([k, k])
    return out


def load_inventory(W):
    f = Path(W) / "inventory.json"
    return json.loads(f.read_text()) if f.exists() else None


def _rng_ok(r):
    return isinstance(r, list) and all(isinstance(x, list) and len(x) == 2 and all(type(v) is int for v in x) for x in r)


def usable_inventory(W):
    """(inventory, None) when W/inventory.json is absent (None, None) or has the shape the display needs (tracks with
    a str id, bar ranges [[a, b], ...] of ints, sources with src / ch / bars), else (None, why): a reader that only
    shows the inventory (score.py) then ignores it instead of failing. It is not inv_check: the content is not judged."""
    try:
        inv = load_inventory(W)
    except (OSError, ValueError) as e:
        return None, f"inventory.json is not readable JSON: {e}"
    if inv is None:
        return None, None
    if not isinstance(inv, dict) or not isinstance(inv.get("tracks"), list):
        return None, "inventory.json has no tracks list"
    for n, t in enumerate(inv["tracks"], 1):
        if not (isinstance(t, dict) and isinstance(t.get("id"), str) and _rng_ok(t.get("bars"))
                and isinstance(t.get("sources"), list) and isinstance(t.get("aliases", []), list)
                and isinstance(t.get("muscriptor", []), list)):
            return None, f"inventory.json track #{n} lacks a str id, bars [[a, b], ...], sources, aliases or muscriptor"
        for c in t["sources"]:
            if not (isinstance(c, dict) and c.get("src") in SW_STEMS and c.get("ch", "LR") in CHANNELS
                    and _rng_ok(c.get("bars", []))):
                return None, f"inventory.json track {t['id']}: a source without a valid src / ch / bars"
    return inv, None


def _bars(s):
    """'a-b[,a-b...]' (a single 'a' = 'a-a') -> sorted, merged ranges; ValueError on anything else."""
    rs = set()
    for p in s.split(","):
        m = re.fullmatch(r"\s*(\d+)\s*(?:-\s*(\d+))?\s*", p)
        if not m:
            raise ValueError(f"bad bars {s!r} (a-b[,a-b...])")
        a, b = int(m[1]), int(m[2] or m[1])
        if a < 1 or b < a:
            raise ValueError(f"bad bar range {p.strip()!r}")
        rs |= set(range(a, b + 1))
    return set_to_ranges(rs)


def _ch(c):
    c = c.upper().replace("L+R", "LR")
    if c not in CHANNELS:
        raise ValueError(f"bad channel {c!r} (L, R, LR or L+R)")
    return c


def _src(s):
    if s not in SW_STEMS:
        raise ValueError(f"bad source {s!r} (one of {' '.join(SW_STEMS)})")
    return s


def _x(x):
    if not ID_RE.match(x):
        raise ValueError(f"bad track id / vocab key {x!r}")
    return x


def _ear_line(t):
    """One "## 配器" line -> rule dict (op: + - = split); ValueError when it does not parse."""
    if t[0] in "+-=":
        op, rest = t[0], t[1:].strip()
        x, _, arg = rest.partition(":")
        x, arg = _x(x.strip()), arg.strip()
        if op == "+":
            w = arg.split()
            if len(w) != 3:
                raise ValueError("'+ x: src ch bars' expected")
            return dict(op="+", x=x, src=_src(w[0]), ch=_ch(w[1]), bars=_bars(w[2]))
        if op == "-":
            return dict(op="-", x=x, bars=_bars(arg) if arg else None)
        arg = re.sub(r"\bL\s*\+\s*R\b", "LR", arg)
        w = arg.split()
        kind = w.pop() if w and w[-1] in KINDS else None
        srcs = []
        for piece in " ".join(w).split("+"):
            pw = piece.split()
            if len(pw) != 2:
                raise ValueError("'= x: src ch[+src ch...] [kind]' expected")
            srcs.append(dict(src=_src(pw[0]), ch=_ch(pw[1])))
        return dict(op="=", x=x, sources=srcs, kind=kind)
    m = re.fullmatch(r"(\S+)\s+(\S+)\s*:\s*(\S+)", t)
    if not m or m[3] not in KINDS:
        raise ValueError(f"unknown line (+ / - / = / '<src> <bars>: {'|'.join(KINDS)}')")
    return dict(op="split", src=_src(m[1]), bars=_bars(m[2]), kind=m[3])


def ear_lines(W):
    """The rules of the "## 配器" section of W/ear_checks.md (heading to the next '## '; blank lines skipped, '#' starts
    a comment) and the parse errors as 'line n: ...'. Each rule has op, line (1-based line in the file), text, and
    + : x src ch bars | - : x bars (None = the whole song) | = : x sources [{src, ch}] kind | split : src bars kind."""
    f = Path(W) / "ear_checks.md"
    rules, errs = [], []
    if not f.exists():
        return rules, errs
    on = False
    for n, line in enumerate(f.read_text().splitlines(), 1):
        if line.startswith("## "):
            on = line[3:].strip() == "配器"
            continue
        t = line.split("#", 1)[0].strip()
        if not on or not t:
            continue
        try:
            rules.append(dict(_ear_line(t), line=n, text=t))
        except ValueError as e:
            errs.append(f"line {n}: {e}: {t}")
    return rules, errs


# ---------------------------------------------------------------- parts -> tracks (score.py display)

def _overlap(a, b):
    return a == "LR" or b == "LR" or a == b


def track_parts(inv, parts):
    """part name -> inventory track ids (docs/INVENTORY.md section 9): vocal parts map to nothing; a part named in a
    track's aliases maps to those tracks; otherwise by stem and channel (drums -> stem drums; <base>[_L|_R] -> stem
    <base> for guitar/bass/piano, else other; no suffix = LR), narrowed to the tracks whose muscriptor holds the part's
    label. The label is the base, except for the per-label channel parts of a split 'other' stem (score.py build_parts:
    other_<label>_L / other_<label>_R), whose label is <label>. A label that is a score.py family name (guitar, bass,
    piano: score.py merges the MuScriptor labels holding it) matches every muscriptor name that holds it."""
    tracks = (inv or {}).get("tracks", [])
    out = {}
    for p in parts:
        if p in VOCAL_PARTS:
            out[p] = []
            continue
        ids = [t["id"] for t in tracks if p in t.get("aliases", [])]
        if not ids:
            m = re.fullmatch(r"(.+)_([LR])", p)
            base, ch = (m[1], m[2]) if m else (p, "LR")
            stem = "drums" if p == "drums" else base if base in ("guitar", "bass", "piano") else "other"
            label = base[len("other_"):] if stem == "other" and m and base.startswith("other_") else base
            cand = [t for t in tracks if any(s["src"] == stem and _overlap(s.get("ch", "LR"), ch)
                                             for s in t.get("sources", []))]
            fam = label in ("guitar", "bass", "piano")
            named = [t for t in cand if any(x == label or fam and label in x for x in t.get("muscriptor", []))]
            ids = [t["id"] for t in (named or cand)]
        out[p] = ids
    return out


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["--ear"]:
        rules, errs = ear_lines(a[1])
        for r in rules:
            print(r)
        for e in errs:
            print("ERR", e)
    elif a[:1] == ["--sources"]:
        for s in sources(a[1]):
            print(f"{s['id']:10} {s['nch']}ch  {s['file'].relative_to(Path(a[1]))}  run "
                  f"{s['run'].name if s['run'] else '-'}")
    elif a:
        for k in a:
            try:
                print(k, json.dumps(entry(k), ensure_ascii=False))
            except KeyError as e:
                print("ERR", e.args[0])
                continue
            print("  confusable:", " ".join(confusable(k)) or "-")
    else:
        v = vocab()
        for k, e in v.items():
            print(f"{k:26} {e['family']:8} {e['role_hint']:7} gm {e['gm']:3} {e['clef']:8} {e['range']} poly {e['max_poly']}"
                  f"  {'~' if e['approx'] else ' '}{','.join(e['muscriptor'])}  [{e['confusable'] or '-'}] {e['zh']}")
        errs = validate()
        for e in errs:
            print("ERR", e)
        print(f"vocab {len(v)} entries, {len(panns_classes())} PANNs classes, {len(pea_prompts())} PE-A prompts, "
              f"sha {vocab_sha()[:12]}: {'OK' if not errs else f'{len(errs)} errors'}"
              f"{'' if PANNS_CSV.exists() else ' (PANNs labels unchecked: no csv)'}")


# ---------------------------------------------------------------- score parts from the inventory (phase 2)

def inventory_parts(inv):
    """The score parts an inventory asks for: one per track whose model is not 'none', or the track's own "parts"
    list when it has one ([{"id": "violin", "range": [55, 103]}, {"id": "cello", "range": [36, 76]}]: one staff per
    entry, the track's notes split between them; range is a MIDI pitch window, overlaps allowed, the judge decides).
    Each: {id, track, sources, bars, range, drums, model}."""
    v, out = vocab(), []
    for t in inv["tracks"]:
        if t.get("model", "muscriptor") == "none":
            continue
        drums = v.get(t.get("vocab"), {}).get("family") == "drums"
        for p in t.get("parts") or [{"id": t["id"]}]:
            out.append(dict(id=p["id"], track=t["id"], sources=t["sources"], bars=t["bars"], range=p.get("range"),
                            drums=drums, model=t.get("model", "muscriptor")))
    return out


def part_notes(W, ip, bar_t):
    """[(start, end, pitch)] in seconds for an inventory part: its track's note-model runs on its sources (the
    whole-stem run for 'LR', a channel run for 'L' / 'R'), drum notes for a drums track and pitched ones otherwise,
    inside the part's pitch range and the track's bars (one bar of margin). bar_t: bar line times."""
    import numpy as np
    import pretty_midi   # only the score tools need these
    nd = Path(W) / "notes"
    files = []
    if ip["model"] == "transkun":
        files = [nd / "piano_transkun.mid"]
    else:
        for c in ip["sources"]:
            s, ch = c["src"], c.get("ch", "LR")
            whole = nd / f"stem_{s}_muscriptor.mid"
            lr = [nd / f"stem_{s}_{x}_muscriptor.mid" for x in "LR"]
            # both channels: the run on the whole stem (the two channel runs of one instrument repeat each other's
            # notes a slot apart); the channel runs only when there is no whole-stem run
            files += ([nd / f"stem_{s}_{ch}_muscriptor.mid"] if ch in ("L", "R")
                      else [whole] if whole.exists() else lr)
    keep = ranges_to_set(ip["bars"])
    keep |= {b - 1 for b in keep} | {b + 1 for b in keep}
    lo, hi = ip["range"] or (0, 127)
    out = []
    for f in files:
        if not f.exists():
            continue
        for inst in pretty_midi.PrettyMIDI(str(f)).instruments:
            if inst.is_drum != ip["drums"]:
                continue
            for n in inst.notes:
                bar = int(np.searchsorted(bar_t, n.start, side="right"))   # 1-based bar of the onset
                if bar in keep and (ip["drums"] or lo <= n.pitch <= hi):
                    out.append((n.start, n.end, n.pitch))
    return sorted(set(out))
