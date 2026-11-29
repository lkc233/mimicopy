"""Check an instrumentation inventory (work/<name>/inventory.json) against its schema, the measurement, the ear checks
and the previous inventory; print one report line per problem and a SUMMARY line (docs/INVENTORY.md section 6).

Usage: .venv-mir/bin/python tools/inv_check.py work/<name> [file] [--txt] [--quiet]
         [--inventory PATH] [--measure PATH] [--ear PATH] [--prev PATH]
  file / --inventory  the inventory to check (default work/<name>/inventory.json; e.g. inventory/draft.json)
  --measure / --ear / --prev   other files than work/<name>/inventory/measure.json, work/<name>/ear_checks.md,
                      work/<name>/inventory/prev.json (for tests)
  --txt               write work/<name>/inventory.txt (the Chinese summary for people) when there is no ERR; for an
                      inventory outside work/<name> it goes next to that file instead
  --quiet             print only the ERR lines and the SUMMARY line
Reads besides: pipeline/inventory_vocab.json (through pipeline/instruments.py), the "## 配器" section of
work/<name>/ear_checks.md and work/<name>/inventory/prev.json (the inventory before this run, when there is one).

Report lines: "ERR <code> <where>: <message>" or "WARN <code> <where>: <message>". Codes:
  ERR  format    not JSON, or the schema of docs/INVENTORY.md section 5 does not hold (types, enums, required fields,
                 bar ranges sorted, disjoint and inside 1..nb, unique ids, count, bars = union of the sources' bars,
                 nearest iff unlisted, listen iff confidence != high, model transkun only for acoustic_piano on the
                 piano stem, split_by_bars given for every claimed stereo stem and covering every claimed bar there)
  ERR  vocab     vocab is not a vocabulary key nor "unlisted"; nearest / absent key unknown; a muscriptor name is not
                 an MT3 group
  ERR  pair      pair does not name an existing track that names this track back
  ERR  cover     (one line per source) a source (not mix, not inst) is loud in a section (section peak_db > -40 and active > 0.5) and no
                 track, residue entry or the vocals claims it there (src LR claims src, src.L, src.R; src L claims
                 src.L and src; a claim counts in a section when its bars overlap the section)
  ERR  ear       a "## 配器" line does not hold, or cannot be parsed (a track's channels on a stem are the union of its
                 sources there: entries ch L and ch R on the same bars hold for "LR")
  ERR  heard     a track prev.json marks heard: true is gone or changed (only its aliases may grow)
  ERR  ids       an id of prev.json is gone and no track lists it in aliases
  WARN stale     measure_sha is not the sha1 of the current measure.json (or measure.json is missing: cover and
                 quiet are then not checked), or a note-model run changed, appeared or went since measure.json
  WARN quiet     a track plays in bars where its main source's bar db < -50
  WARN gap       a source is loud and active in GAP_BARS or more bars in a row (bar peak_db > -40, active > 0.5) that
                 no claim covers (cover only asks for one claimed bar per section)
  WARN kind      split_by_bars disagrees with the tracks (two: no L track and R track in a claimed bar; stereo_one / one:
                 a track takes only one channel; mixed: fewer than two tracks), a track's stereo with its main ch, or a
                 kind with the section's lrW / lrC by a wide margin (one: lrW < KIND_ONE_LRW; two: lrW and lrC
                 > KIND_TWO_HIGH; stereo_one: lrC < KIND_WIDE_LRC), in sections where the stem is loud
  WARN twoinone  two tracks share a source channel in some bars where that stereo stem's split_by_bars kind is not
                 mixed, or (otherwise) neither track's why names the other
Last line, always:
  SUMMARY inventory <file>: OK|FAIL errors=<E> warnings=<W> tracks=<n> cover=<claimed>/<loud> ear=<held>/<lines> pea=ok|未用
    cover   (source, section) cells that are loud, and how many of them are claimed
    ear     "## 配器" lines that hold, of all lines (an unparsable line counts as a line that does not hold)
    pea     whether measure.json had PE-A tags
Exit code 1 when there is at least one ERR. It decides nothing.
"""
import hashlib
import json
import re
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "pipeline"))
import instruments as I  # noqa: E402

STEMS = ("vocals", "drums", "bass", "guitar", "piano", "other")   # the SW stems a track may name
LOUD_DB = -40      # section peak_db above this: the source sounds there (the contract's ACTIVE level)
LOUD_ACTIVE = 0.5  # ... and sounds for over half the section: someone must own it
QUIET_DB = -50     # a bar this quiet in the main source cannot hold the track
GAP_BARS = 2       # loud unclaimed bars in a row reported as gap
KIND_ONE_LRW = 0.5     # kind one (centred) but the channels' waveforms correlate less than this
KIND_TWO_HIGH = 0.95   # kind two but both lrW and lrC above this (near mono)
KIND_WIDE_LRC = 0.5    # kind stereo_one but the channels' chroma correlate less than this
CHS = ("LR", "L", "R")
STEREO = ("wide", "left", "right", "center")
SHARES = ("main", "also")
MODELS = ("muscriptor", "transkun", "none")
CONF = ("high", "medium", "low")
ID_RE = re.compile(r"[a-z0-9_]+?(_[LR])?")   # [a-z0-9_]+, and the contract's "vocab key + _L/_R" suffix

argv = sys.argv[1:]


def opt(name):
    if name in argv:
        i = argv.index(name)
        v = argv[i + 1]
        del argv[i:i + 2]
        return v
    return None


inv_opt, meas_opt, ear_opt, prev_opt = opt("--inventory"), opt("--measure"), opt("--ear"), opt("--prev")
TXT, QUIET = "--txt" in argv, "--quiet" in argv
pos = [a for a in argv if a not in ("--txt", "--quiet")]
W = Path(pos[0]).resolve()
FILE = Path(inv_opt or (pos[1] if len(pos) > 1 else W / "inventory.json")).resolve()
MEAS = Path(meas_opt).resolve() if meas_opt else W / "inventory/measure.json"
PREV = Path(prev_opt).resolve() if prev_opt else W / "inventory/prev.json"
EARF = Path(ear_opt).resolve() if ear_opt else W / "ear_checks.md"
errs, warns, out = [], [], []


def err(code, where, msg):
    errs.append(f"ERR {code} {where}: {msg}")


def warn(code, where, msg):
    warns.append(f"WARN {code} {where}: {msg}")


def sha(p):
    return hashlib.sha1(Path(p).read_bytes()).hexdigest()


def fmt_r(r):
    return ",".join(f"{a}-{b}" if a != b else f"{a}" for a, b in r) if r else "-"


def rset(r):
    return I.ranges_to_set(r) if r else set()


def to_ranges(s):
    return I.set_to_ranges(sorted(s)) if s else []


def chans(ch):     # the channels a ch value covers
    return {"L", "R"} if ch == "LR" else {ch}


# ---- measurement (nb, sections, which stems are stereo, per-source records) ----
M = None
if MEAS.exists():
    M = json.load(open(MEAS))
    nb, SECS = M["grid"]["nb"], M["sections"]
    STEREO_STEMS = {s["stem"] for s in M["sources"] if s.get("stereo")}
else:
    g = I.grid(W)
    nb = len(g["bars"]) - 1
    SECS = I.sections(W, g["bars"])
    STEREO_STEMS = {s["stem"] for s in I.sources(W) if s.get("ch") in ("L", "R")}
PEA = "ok" if M and M.get("pea") else "未用"


def ranges_ok(r, where):
    """A list of ranges: [[a, b], ...] ints, a <= b, sorted, disjoint, inside 1..nb."""
    if not isinstance(r, list) or not all(isinstance(x, list) and len(x) == 2 and all(type(v) is int for v in x) for x in r):
        err("format", where, f"bars must be [[a, b], ...] of ints, got {json.dumps(r, ensure_ascii=False)[:80]}")
        return False
    prev = 0
    for a, b in r:
        if not (1 <= a <= b <= nb):
            err("format", where, f"range {a}-{b} not inside 1..{nb}")
            return False
        if a <= prev:
            err("format", where, f"ranges not sorted / overlapping at {a}-{b}")
            return False
        prev = b
    return True


def need(d, key, types, where, enum=None, opt=False):
    if key not in d:
        if not opt:
            err("format", where, f"missing field {key}")
        return False
    v = d[key]
    if not isinstance(v, types) or isinstance(v, bool) and types is not bool:
        err("format", where, f"{key} has type {type(v).__name__}")
        return False
    if enum and v not in enum:
        err("format", where, f"{key}={v!r} not one of {' '.join(enum)}")
        return False
    return True


def claim_ok(c, where, residue=False):
    ok = need(c, "src", str, where, STEMS) & need(c, "ch", str, where, CHS) & need(c, "bars", list, where)
    ok = ok and ranges_ok(c["bars"], where)
    if residue:
        need(c, "what", str, where)
    else:
        need(c, "share", str, where, SHARES, opt=True)
    return ok


# ---- load ----
try:
    INV = json.load(open(FILE))
    if not isinstance(INV, dict):
        raise ValueError("top level is not an object")
except Exception as e:   # noqa: BLE001
    INV = None
    err("format", FILE.name, f"not readable JSON: {e}")

VOC = I.vocab()
tracks, good, claimers = [], [], []   # claimers: valid sources (their claims count for cover)
if INV is not None:
    need(INV, "version", int, "top")
    need(INV, "measure_sha", str, "top")
    need(INV, "count", int, "top")
    if need(INV, "vocals", list, "top") and not all(isinstance(v, str) for v in INV["vocals"]):
        err("format", "top", "vocals must be a list of strings")
    for k, t in (("sources", dict), ("residue", list), ("absent", list), ("uncertain", list)):
        if k in INV and not isinstance(INV[k], t):
            err("format", "top", f"{k} has type {type(INV[k]).__name__}")
            INV[k] = t()
    if need(INV, "tracks", list, "top"):
        tracks = [t for t in INV["tracks"] if isinstance(t, dict)]
        if len(tracks) != len(INV["tracks"]):
            err("format", "tracks", "every track must be an object")
    if isinstance(INV.get("count"), int) and INV["count"] != len(tracks):
        err("format", "top", f"count={INV['count']} but {len(tracks)} tracks")
    ids = [t.get("id") for t in tracks]
    for i in {i for i in ids if ids.count(i) > 1}:
        err("format", f"track {i}", "id is not unique")
    for n, t in enumerate(tracks):
        w = f"track {t.get('id', '#' + str(n + 1))}"
        if need(t, "id", str, w) and not ID_RE.fullmatch(t["id"]):
            err("format", w, "id must match [a-z0-9_]+ (optionally ending _L / _R)")
        if need(t, "vocab", str, w):
            if t["vocab"] != "unlisted" and t["vocab"] not in VOC:
                err("vocab", w, f"vocab {t['vocab']!r} is not a vocabulary key nor unlisted")
            if t["vocab"] == "unlisted":
                if not need(t, "nearest", str, w):
                    pass
                elif t["nearest"] not in VOC:
                    err("vocab", w, f"nearest {t['nearest']!r} is not a vocabulary key")
            elif "nearest" in t:
                err("format", w, "nearest is only for vocab unlisted")
        need(t, "name", str, w)
        need(t, "role", str, w, I.ROLES)
        need(t, "stereo", str, w, STEREO, opt=True)
        need(t, "pair", str, w, opt=True)
        srcs_ok = need(t, "sources", list, w)
        if srcs_ok and not t["sources"]:
            srcs_ok = err("format", w, "sources must not be empty")
        if srcs_ok:
            srcs_ok = all(isinstance(c, dict) and claim_ok(c, f"{w} source {c.get('src')} {c.get('ch')}")
                          for c in t["sources"])
        bars_ok = need(t, "bars", list, w) and ranges_ok(t["bars"], w)
        if srcs_ok and bars_ok:
            u = set().union(*(rset(c["bars"]) for c in t["sources"]))
            if u != rset(t["bars"]):
                err("format", w, f"bars {fmt_r(t['bars'])} != union of its sources' bars {fmt_r(to_ranges(u))}")
        if need(t, "muscriptor", list, w):
            for m in t["muscriptor"]:
                if m not in I.MT3_GROUPS:
                    err("vocab", w, f"muscriptor name {m!r} is not an MT3 group")
        if need(t, "model", str, w, MODELS) and t["model"] == "transkun" and not (
                t.get("vocab") == "acoustic_piano" and srcs_ok and all(c["src"] == "piano" for c in t["sources"])):
            err("format", w, "model transkun only for vocab acoustic_piano with every source on the piano stem")
        if need(t, "aliases", list, w) and not all(isinstance(a, str) for a in t["aliases"]):
            err("format", w, "aliases must be strings")
        need(t, "confidence", str, w, CONF)
        need(t, "why", str, w)
        if t.get("confidence") in ("medium", "low") and not (isinstance(t.get("listen"), str) and t["listen"].strip()):
            err("format", w, f"confidence {t['confidence']} needs a listen question")
        need(t, "listen", str, w, opt=True)
        need(t, "heard", bool, w)
        if srcs_ok and isinstance(t.get("id"), str):
            claimers.append(t)
            if bars_ok:
                good.append(t)
    for n, r in enumerate(INV.get("residue", [])):
        if not (isinstance(r, dict) and claim_ok(r, f"residue #{n + 1}", residue=True)):
            INV["residue"][n] = None
    INV["residue"] = [r for r in INV.get("residue", []) if r]
    for n, a in enumerate(INV.get("absent", [])):
        w = f"absent #{n + 1}"
        if isinstance(a, dict) and need(a, "vocab", str, w) and a["vocab"] not in VOC:
            err("vocab", w, f"{a['vocab']!r} is not a vocabulary key")
        if isinstance(a, dict):
            need(a, "why", str, w)
        else:
            err("format", w, "must be an object")
    # split_by_bars: given for every claimed stereo stem, covering every bar claimed there
    SBB = {}
    for s, v in INV.get("sources", {}).items():
        w = f"sources {s}"
        if s not in STEMS:
            err("format", w, "not an SW stem")
            continue
        if not (isinstance(v, dict) and isinstance(v.get("split_by_bars"), dict)):
            err("format", w, "needs split_by_bars {kind: [[a, b], ...]}")
            continue
        SBB[s] = {}
        for kind, r in v["split_by_bars"].items():
            if kind not in I.KINDS:
                err("format", w, f"kind {kind!r} not one of {' '.join(I.KINDS)}")
            elif ranges_ok(r, f"{w} {kind}"):
                SBB[s][kind] = rset(r)
        ks = list(SBB[s])
        for i in range(len(ks)):
            for j in range(i + 1, len(ks)):
                if SBB[s][ks[i]] & SBB[s][ks[j]]:
                    err("format", w, f"{ks[i]} and {ks[j]} overlap in b{fmt_r(to_ranges(SBB[s][ks[i]] & SBB[s][ks[j]]))}")
    for s in sorted(STEREO_STEMS):
        claimed = set().union(set(), *(rset(c["bars"]) for t in good for c in t["sources"] if c["src"] == s))
        if not claimed:
            continue
        if s not in SBB:
            err("format", f"sources {s}", f"stereo stem claimed in b{fmt_r(to_ranges(claimed))} needs split_by_bars")
            continue
        miss = claimed - set().union(set(), *SBB[s].values())
        if miss:
            err("format", f"sources {s}", f"split_by_bars does not cover claimed bars b{fmt_r(to_ranges(miss))}")
else:
    SBB = {}

BYID = {t["id"]: t for t in good}

# ---- pair ----
for t in good:
    p = t.get("pair")
    if p is not None:
        if p not in BYID:
            err("pair", f"track {t['id']}", f"pair {p!r} is no track")
        elif BYID[p].get("pair") != t["id"]:
            err("pair", f"track {t['id']}", f"pair {p} does not point back (its pair is {BYID[p].get('pair')!r})")

# ---- cover ----
CLAIMS = [(c["src"], c["ch"], rset(c["bars"]), t["id"]) for t in claimers for c in t["sources"]]
CLAIMS += [(r["src"], r["ch"], rset(r["bars"]), "residue") for r in (INV or {}).get("residue", [])]
VOCALS = bool(INV and INV.get("vocals"))


def claims_of(sid):
    """the claims that cover source id sid (stem 'other' or channel 'other.L')"""
    stem, _, ch = sid.partition(".")
    if stem == "vocals" and VOCALS:
        return [("vocals", "LR", set(range(1, nb + 1)), "vocals")]
    return [c for c in CLAIMS if c[0] == stem and (not ch or c[1] == "LR" or c[1] == ch)]


n_loud = n_claimed = 0
if M and INV is not None:
    for s in M["sources"]:
        sid = s["id"]
        if sid in ("mix", "inst"):
            continue
        miss = []
        for i, sec in enumerate(SECS):
            r = M["sec"].get(sid, [None] * len(SECS))[i]
            if not r or r.get("peak_db") is None or r["peak_db"] <= LOUD_DB or (r.get("active") or 0) <= LOUD_ACTIVE:
                continue
            n_loud += 1
            bs = set(range(sec["bars"][0], sec["bars"][1] + 1))
            if any(c[2] & bs for c in claims_of(sid)):
                n_claimed += 1
            else:
                miss.append(f"{sec['name']} b{sec['bars'][0]}-{sec['bars'][1]} (pk {r['peak_db']:.0f} act {r['active']:.2f})")
        if miss:   # one line per source
            err("cover", sid, f"loud and claimed by no track or residue in {len(miss)} sections: {', '.join(miss)}")

# ---- ear: the "## 配器" lines of ear_checks.md, parsed by instruments.ear_lines ----
def ear_lines():
    """(rules, parse errors 'line n: ...') of EARF; a file other than W/ear_checks.md is read through a temp dir"""
    if EARF == W / "ear_checks.md":
        return I.ear_lines(W)
    with tempfile.TemporaryDirectory() as d:
        if EARF.exists():
            shutil.copy(EARF, Path(d) / "ear_checks.md")
        return I.ear_lines(d)


def match(x):
    return [t for t in good if t["id"] == x or t.get("vocab") == x]


def holds(r):
    """'' when the rule holds, else why not"""
    ts = match(r.get("x", ""))
    if r["op"] == "+":
        r = dict(r, bars=rset(r["bars"]))
        for t in ts:
            if all(chans(r["ch"]) <= set().union(set(), *(chans(c["ch"]) for c in t["sources"]
                                                          if c["src"] == r["src"] and k in rset(c["bars"])))
                   for k in r["bars"]):
                return ""
        return f"no track {r['x']} has {r['src']} {r['ch']} in all of b{fmt_r(to_ranges(r['bars']))}"
    if r["op"] == "-" and r.get("bars") is None:
        return f"track(s) {', '.join(t['id'] for t in ts)} present" if ts else ""
    if r["op"] == "-":
        bad = {t["id"]: rset(t["bars"]) & rset(r["bars"]) for t in ts}
        bad = {k: v for k, v in bad.items() if v}
        return "; ".join(f"{k} plays in b{fmt_r(to_ranges(v))}" for k, v in bad.items())
    if r["op"] == "=":
        r = dict(r, srcs=[(c["src"], c["ch"]) for c in r["sources"]])
        for t in ts:
            have = {}
            for c in t["sources"]:
                have.setdefault(c["src"], set()).update(chans(c["ch"]))
            if not all(chans(ch) <= have.get(s, set()) for s, ch in r["srcs"]):
                continue
            if r["kind"]:
                miss = [f"{s} b{fmt_r(to_ranges(b - SBB.get(s, {}).get(r['kind'], set())))}"
                        for s in {s for s, _ in r["srcs"] if s in STEREO_STEMS}
                        for b in [set().union(set(), *(rset(c["bars"]) for c in t["sources"] if c["src"] == s))]
                        if b - SBB.get(s, {}).get(r["kind"], set())]
                if miss:
                    return f"{t['id']}: split_by_bars {r['kind']} does not cover {'; '.join(miss)}"
            return ""
        return f"no single track {r['x']} has all of {' + '.join(f'{s} {c}' for s, c in r['srcs'])}"
    miss = rset(r["bars"]) - SBB.get(r["src"], {}).get(r["kind"], set())
    return f"sources {r['src']} split_by_bars {r['kind']} misses b{fmt_r(to_ranges(miss))}" if miss else ""


RULES, EAR_ERRS = ear_lines()
n_ear, n_held = len(RULES) + len(EAR_ERRS), 0
for e in EAR_ERRS:
    err("ear", EARF.name, f"cannot parse {e}")
for r in RULES:
    if INV is not None and (why := holds(r)):
        err("ear", f"{EARF.name} line {r['line']}", f"{r['text']!r} does not hold: {why}")
    elif INV is not None:
        n_held += 1

# ---- heard / ids against prev.json ----
if PREV.exists() and INV is not None and PREV.resolve() != FILE:
    try:
        prev = json.load(open(PREV))
    except ValueError as e:
        prev = {}
        err("ids", PREV.name, f"not readable JSON, ids and heard not checked: {e}")
    allal = {a for t in tracks for a in (t.get("aliases") or []) if isinstance(a, str)}
    ALL = {t["id"]: t for t in tracks if isinstance(t.get("id"), str)}
    for p in prev.get("tracks", []):
        pid = p.get("id")
        if p.get("heard") is True:
            t = ALL.get(pid)
            if t is None:
                err("heard", f"track {pid}", "heard in prev.json but gone")
            else:
                diff = sorted(k for k in set(p) | set(t) if k != "aliases" and p.get(k) != t.get(k))
                if diff:
                    err("heard", f"track {pid}", f"heard in prev.json but changed: {', '.join(diff)}")
                if not set(p.get("aliases", [])) <= set(t.get("aliases", [])):
                    err("heard", f"track {pid}", "aliases may only grow")
        if pid not in ALL and pid not in allal:
            err("ids", f"track {pid}", "id of prev.json is gone and no track lists it in aliases")

# ---- warnings ----
if not M:
    warn("stale", MEAS.name, "measure.json missing: cover and quiet not checked")
elif INV is not None and INV.get("measure_sha") != sha(MEAS):
    warn("stale", "top", f"measure_sha {str(INV.get('measure_sha'))[:10]} != sha of measure.json {sha(MEAS)[:10]}")


def main_src(t):
    c = next((c for c in t["sources"] if c.get("share", "main") == "main"), t["sources"][0])
    sid = c["src"] if c["ch"] == "LR" else f"{c['src']}.{c['ch']}"
    return c, sid


if M:
    for t in good:
        c, sid = main_src(t)
        rec = M["bars"].get(sid) or M["bars"].get(c["src"])
        if rec:
            q = {k for k in rset(t["bars"]) if rec[k - 1] and rec[k - 1].get("db") is not None and rec[k - 1]["db"] < QUIET_DB}
            if q:
                warn("quiet", f"track {t['id']}", f"plays in b{fmt_r(to_ranges(q))} where {sid} bar db < {QUIET_DB}")
if M and INV is not None:
    try:   # the note-model runs measure.json read: changed, gone, or new since
        now = {x["id"]: x["run"] for x in I.sources(W)}
        old_runs = (M.get("inputs") or {}).get("runs")
        for x in M["sources"]:
            f, f0 = now.get(x["id"]), x.get("run")
            if (f and not f0) or (f0 and not f) or (f and f0 and Path(f).name != Path(f0).name):
                warn("stale", x["id"], f"note-model run is now {Path(f).name if f else 'none'}, measure.json read "
                     f"{Path(f0).name if f0 else 'none'}: rerun tools/inv_measure.py")
            elif f and old_runs is not None and old_runs.get(x["id"]) != sha(f):
                warn("stale", x["id"], f"{Path(f).name} changed since measure.json: rerun tools/inv_measure.py")
    except Exception as e:   # noqa: BLE001
        warn("stale", "runs", f"could not compare the note-model runs: {e}")


# ---- gap: loud bars no claim covers ----
if M and INV is not None:
    for x in M["sources"]:
        sid = x["id"]
        if sid in ("mix", "inst"):
            continue
        cov = set().union(set(), *(c[2] for c in claims_of(sid)))
        loud = {k for k, r in enumerate(M["bars"].get(sid, []), 1) if r and r.get("peak_db") is not None
                and r["peak_db"] > LOUD_DB and (r.get("active") or 0) > LOUD_ACTIVE}
        runs = [g for g in to_ranges(loud - cov) if g[1] - g[0] + 1 >= GAP_BARS]
        if runs:
            warn("gap", sid, f"loud in b{fmt_r(runs)} and no claim covers those bars")

# ---- kind: split_by_bars against the tracks and the stereo measures ----
if INV is not None:
    for st, kinds in SBB.items():
        on = [(t, c) for t in good for c in t["sources"] if c["src"] == st]
        for kind, kb in kinds.items():
            claimed = kb & set().union(set(), *(rset(c["bars"]) for _, c in on))
            if kind == "two":
                bad = {k for k in claimed if not any(k in rset(c["bars"]) and c["ch"] == "L" for _, c in on)
                       or not any(k in rset(c["bars"]) and c["ch"] == "R" for _, c in on)
                       or len({t["id"] for t, c in on if k in rset(c["bars"]) and c["ch"] != "LR"}) < 2}
                why = "needs one track on L and another on R"
            elif kind in ("stereo_one", "one"):
                tch = lambda t, k: set().union(set(), *(chans(c["ch"]) for u, c in on if u is t and k in rset(c["bars"])))  # noqa: E731
                bad = {k for k in claimed if any(tch(t, k) and tch(t, k) != {"L", "R"} for t, _ in on)}
                why = "one instrument on both channels: its tracks take ch LR"
            else:
                bad = {k for k in claimed if len({t["id"] for t, c in on if k in rset(c["bars"])}) < 2}
                why = "several instruments share the channels: at least two tracks"
            if bad:
                warn("kind", f"sources {st}", f"{kind} in b{fmt_r(to_ranges(bad))}, but the tracks disagree ({why})")
            if not M:
                continue
            for i, sec in enumerate(SECS):
                bs = set(range(sec["bars"][0], sec["bars"][1] + 1))
                r = M["sec"].get(st, [None] * len(SECS))[i]
                if (len(bs & kb) * 2 < len(bs) or not r or r.get("peak_db") is None or r["peak_db"] <= LOUD_DB
                        or (r.get("active") or 0) <= LOUD_ACTIVE or r.get("lr_wave") is None or r.get("lr_chroma") is None):
                    continue
                w, c = r["lr_wave"], r["lr_chroma"]
                if (kind == "one" and w < KIND_ONE_LRW or kind == "two" and min(w, c) > KIND_TWO_HIGH
                        or kind == "stereo_one" and c < KIND_WIDE_LRC):
                    warn("kind", f"sources {st}", f"{kind} in {sec['name']} b{sec['bars'][0]}-{sec['bars'][1]}, "
                         f"but there lrW {w:.2f} lrC {c:.2f}")
    for t in good:
        c, _ = main_src(t)
        want = {"left": "L", "right": "R", "wide": "LR", "center": "LR"}.get(t.get("stereo"))
        have = set().union(*(chans(x["ch"]) for x in t["sources"] if x["src"] == c["src"]))
        if want and c["src"] in STEREO_STEMS and have != chans(want):
            warn("kind", f"track {t['id']}", f"stereo {t['stereo']} but it takes {c['src']} "
                 f"{'LR' if have == {'L', 'R'} else ''.join(sorted(have))}")

# ---- twoinone ----
for i, a in enumerate(good):
    for b in good[i + 1:]:
        both = {}
        for ca in a["sources"]:
            for cb in b["sources"]:
                if ca["src"] == cb["src"] and chans(ca["ch"]) & chans(cb["ch"]):
                    both.setdefault(ca["src"], set()).update(rset(ca["bars"]) & rset(cb["bars"]))
        both = {k: v for k, v in both.items() if v}
        if not both:
            continue
        away = {k: v - SBB.get(k, {}).get("mixed", set()) for k, v in both.items() if k in STEREO_STEMS}
        away = {k: v for k, v in away.items() if v}
        named = any(x and x in (o.get("why") or "") for p, o in ((a, b), (b, a)) for x in (p["id"], p.get("vocab")))
        if away:
            warn("twoinone", f"tracks {a['id']} {b['id']}", "share " + "; ".join(f"{k} b{fmt_r(to_ranges(v))}" for k, v in away.items())
                 + " where split_by_bars is not mixed")
        elif not named:
            warn("twoinone", f"tracks {a['id']} {b['id']}", "share " + "; ".join(f"{k} b{fmt_r(to_ranges(v))}" for k, v in both.items())
                 + " and neither why names the other (say what separates them)")


# ---- inventory.txt ----
def write_txt():
    v = INV.get("vocals") or []
    L = [f"本曲 {len(tracks)} 件乐器 + " + (f"人声（{'、'.join(v)}）" if v else "无人声")]
    for k, t in enumerate(tracks, 1):
        voc = t["vocab"] if t["vocab"] != "unlisted" else f"unlisted≈{t.get('nearest')}"
        name = t.get("name") or VOC.get(t["vocab"], {}).get("zh", t["id"])
        c0, rest = t["sources"][0], t["sources"][1:]
        src = f"{c0['src']} {c0['ch']}" + (f" b{fmt_r(c0['bars'])}" if c0["bars"] != t["bars"] else "")
        src += "".join(f"，{c['src']} {c['ch']} b{fmt_r(c['bars'])}" + ("（also）" if c.get("share") == "also" else "")
                       for c in rest)
        L.append(f"{k}. {name} {t['id']} [{voc}]  {src}  b{fmt_r(t['bars'])}  {t.get('stereo', '-')}  把握 {t['confidence']}")
    L.append("残留：")
    L += [f"  {r['src']} {r['ch']} b{fmt_r(r['bars'])}  {r.get('what', '')}" for r in INV.get("residue", [])] or ["  无"]
    L.append("没有：" + ("、".join(a.get("vocab", "?") for a in INV.get("absent", []) if isinstance(a, dict)) or "无"))
    L.append("待听：")
    q = [t for t in tracks if (t.get("listen") or "").strip()]
    L += [f"Q{n} {t['id']}：{t['listen']}  → inventory/listen.txt Q{n}" for n, t in enumerate(q, 1)] or ["  无"]
    L += [f"  ? {u}" for u in INV.get("uncertain", [])]
    f = (W if FILE.is_relative_to(W) else FILE.parent) / "inventory.txt"
    f.write_text("\n".join(L) + "\n")
    return f


if TXT and not errs and INV is not None:
    out.append(f"wrote {write_txt()}")
for line in errs + ([] if QUIET else warns + out):
    print(line)
print(f"SUMMARY inventory {FILE.relative_to(W) if FILE.is_relative_to(W) else FILE}: {'FAIL' if errs else 'OK'} "
      f"errors={len(errs)} warnings={len(warns)} tracks={len(tracks)} cover={n_claimed}/{n_loud} "
      f"ear={n_held}/{n_ear} pea={PEA}")
sys.exit(1 if errs else 0)
