"""Measurement for the instrumentation inventory (docs/INVENTORY.md section 3): level, stereo image, tags and note-model
labels of every source, per bar, per section and for the whole song, plus how much the sources move together.

Usage: .venv-mir/bin/python tools/inv_measure.py work/<name>          (CPU only)
Reads  mix.wav  sep/instrumental.wav  sep/sw/<stem>.wav  (the sources of pipeline/instruments.py sources(): mix, inst,
       the six SW stems, and <stem>.L / <stem>.R cut in memory from every 2-channel stem; sep/sw/*_L.wav are not read)
       inventory/tags.npz (optional, tools/inv_tags.py)  notes/*_muscriptor.mid  beat/beats.tsv  struct/mix.json
Writes inventory/measure.json (read by tools/inv_sheet.py, inv_check.py, inv_listen.py and pipeline/llm/inventory.js)

Every record (one per source per bar, per section and for the song; null where it cannot be computed):
  db        mean frame power, dB re the mean power of the whole mix (RMS frames 2048 / hop 512 at 22050 Hz; the frame
            power of a whole file (mix, inst, a stem) is the mean of its channels' frame powers, as P_mix is the mean
            over the mix's channels, so a stem and its .L / .R are on one scale and the mix reads about 0 dB)
  peak_db   mean power of the loudest 10 % of the frames, same reference
  active    share of frames above ACTIVE_DB
  lr_wave   Pearson r of the L and R samples                         \
  lr_chroma Pearson r of the flattened 10 fps chroma_cqt of L and R   | 2-channel stems only: low wave + high chroma =
  pan_db    10 log10(P_L / P_R), + = louder on the left               | one wide instrument, low both = two instruments,
  side_db   power of (L - R) / 2, dB re the mix                      /  both high = one centred instrument
  panns     top 5 [label, mean probability] among instruments.panns_classes() without PANNS_ALWAYS (the labels on
            almost every music frame, which would take the top places everywhere)  (tags.npz; null without it)
  pea       top 5 [vocab key, z]: per prompt the bar mean of the similarity, max over a key's prompts, then z-scored
            across the keys within that source and bar (a zero-shot ranking: which keys this source resembles most
            here); a section or the song is the mean of its bars' z  (null without PE-A)
  mus       {label: share} of the source's MuScriptor run notes that start here (label = MIDI track name, spaces -> _)
  mus_n     number of those notes;  range [lo, hi] of the pitched ones;  poly 90th percentile of pitched notes sounding
            at once, sampled at 20 Hz where at least one sounds
sources[]: id stem ch file run stereo, and one_label: the label when one pitched label holds ONE_LABEL of the run's
pitched notes over the whole song (the run names the stem's timbre class then, not what plays in a section), else null.
inputs.runs: {source id: sha1 of its run file} (tools/inv_check.py warns "stale" when a run changed since).
cross: per section and pair of sources from two different stems (not mix / inst; a stem and its channels are tried,
and only the combination with the highest value is kept per pair of stems), over the bars of the section where both
sources' bar peak_db is above ACTIVE_DB (at least CROSS_BARS of them): the Pearson r of their 10 fps chroma (chroma),
of their onset strength (onset), of their frame level in dB (env), the level of b minus that of a in dB over those
bars (ddb) and the number of bars (n); stored when chroma, onset or env reaches CROSS_KEEP.
It decides nothing.
"""
import concurrent.futures
import hashlib
import json
import math
import sys
import warnings
from pathlib import Path

import librosa
import numpy as np
import pretty_midi
import soundfile as sf

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "pipeline"))
import instruments  # noqa: E402

SR, FRAME, HOP = 22050, 2048, 512   # the level frames of the contract (section 0)
FPS = 10                            # tag / chroma frame rate (contract section 0)
CHROMA_HOP = SR // FPS              # 2205 samples = 10 fps
ACTIVE_DB = -40.0                   # a frame above this is "playing" (contract)
PEAK_SHARE = 0.10                   # peak_db = the loudest 10 % of the frames
DB_FLOOR = -120.0                   # digital silence is printed as this instead of -inf
CROSS_KEEP = 0.5                    # store a cross pair when chroma, onset or env r reaches this (only decides what is stored)
CROSS_BARS = 2                      # bars where both sources sound, at least, for a cross entry
ONE_LABEL = 0.95                    # one pitched label holds this share of a run's notes: the run has one label
ENV_FLOOR = -80.0                   # dB floor of the level envelope correlated in cross (silence is not a shape)
POLY_HZ = 20                        # polyphony sampling rate
POLY_Q = 90                         # polyphony percentile
PANNS_ALWAYS = ("Music", "Musical instrument")   # AudioSet's root music labels: never ranked
TOP = 5                             # top-N tags kept per record
GRID_TOL = 0.001                    # seconds: a bar line further than this from score/grid.json is a warning
WORKERS = 6                         # audio files analysed in parallel (each holds one stem at 22050 Hz)


def sha1(p):
    h = hashlib.sha1()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def r1(x):
    return None if x is None or not np.isfinite(x) else round(float(x), 1)


def r2(x):
    return None if x is None or not np.isfinite(x) else round(float(x), 2)


def to_db(p, pmix):
    return max(DB_FLOOR, 10 * math.log10(p / pmix)) if p > 0 else DB_FLOOR


def pearson(a, b):
    a, b = np.asarray(a, np.float64).ravel(), np.asarray(b, np.float64).ravel()
    if len(a) < 2:
        return None
    a, b = a - a.mean(), b - b.mean()
    d = math.sqrt(float(a @ a) * float(b @ b))
    return float(a @ b) / d if d > 0 else None


def idx(n, rate, t0, t1):
    """indices of the frames j (time j / rate) with t0 <= j / rate < t1, clipped to 0..n"""
    return slice(min(n, max(0, math.ceil(t0 * rate - 1e-9))), min(n, max(0, math.ceil(t1 * rate - 1e-9))))


def power(y):
    """level frame power of a mono signal"""
    return librosa.feature.rms(y=y, frame_length=FRAME, hop_length=HOP)[0].astype(np.float64) ** 2


def features(y):
    """frame power (level frames), 10 fps chroma, onset strength (hop 512) of a mono signal"""
    p = power(y)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        c = librosa.feature.chroma_cqt(y=y, sr=SR, hop_length=CHROMA_HOP).astype(np.float32)
    o = librosa.onset.onset_strength(y=y, sr=SR, hop_length=HOP).astype(np.float32)
    return p, c, o


def level(p, sl, pmix):
    q = p[sl]
    if not len(q):
        return dict(db=None, peak_db=None, active=None)
    top = np.sort(q)[::-1][:max(1, int(round(PEAK_SHARE * len(q))))]
    return dict(db=r1(to_db(q.mean(), pmix)), peak_db=r1(to_db(top.mean(), pmix)),
                active=r2(np.mean(q > pmix * 10 ** (ACTIVE_DB / 10))))


def analyse(job):
    """One audio file: the level / stereo part of the records of every source cut from it, and its chroma + onset."""
    file, ids, spans, pmix = job      # ids: [(source id, "L"|"R"|None, stereo?)]
    y, _ = librosa.load(str(file), sr=SR, mono=False)
    y = np.atleast_2d(y)
    out = {}
    for sid, ch, stereo in ids:
        x = y[0] if ch == "L" else y[-1] if ch == "R" else y.mean(0)
        p, c, o = features(x)
        if ch is None and len(y) > 1:   # a whole file: the mean of the channels' powers (the P_mix convention)
            p = np.mean([power(v) for v in y], 0)
        out[sid] = dict(p=p, chroma=c, onset=o, recs=[level(p, idx(len(p), SR / HOP, t0, t1), pmix) for t0, t1 in spans])
    for sid, ch, stereo in ids:
        recs = out[sid]["recs"]
        for r in recs:
            r.update(lr_wave=None, lr_chroma=None, pan_db=None, side_db=None)
        if not stereo:
            continue
        L, R = y[0].astype(np.float64), y[-1].astype(np.float64)
        cs = {k: np.concatenate([[0.0], np.cumsum(v)]) for k, v in
              dict(l=L, r=R, ll=L * L, rr=R * R, lr=L * R).items()}
        cl, cr = features(y[0])[1], features(y[-1])[1]
        n = len(L)
        for r, (t0, t1) in zip(recs, spans):
            a, b = min(n, max(0, int(t0 * SR))), min(n, max(0, int(t1 * SR)))
            m = b - a
            if m < 2:
                continue
            s = {k: v[b] - v[a] for k, v in cs.items()}
            vl, vr = s["ll"] - s["l"] ** 2 / m, s["rr"] - s["r"] ** 2 / m
            cov = s["lr"] - s["l"] * s["r"] / m
            r["lr_wave"] = r2(cov / math.sqrt(vl * vr)) if vl > 0 and vr > 0 else None
            sl = idx(min(cl.shape[1], cr.shape[1]), FPS, t0, t1)
            r["lr_chroma"] = r2(pearson(cl[:, sl], cr[:, sl]))
            pl, pr = s["ll"] / m, s["rr"] / m
            r["pan_db"] = r1(10 * math.log10(pl / pr)) if pl > 0 and pr > 0 else None
            r["side_db"] = r1(to_db((s["ll"] + s["rr"] - 2 * s["lr"]) / 4 / m, pmix))
    return out


def run_notes(f):
    """[(start, end, pitch, label, drum)] of a MuScriptor run"""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        m = pretty_midi.PrettyMIDI(str(f))
    return [(n.start, n.end, n.pitch, "drums" if i.is_drum else (i.name or "unnamed").replace(" ", "_"), i.is_drum)
            for i in m.instruments for n in i.notes]


def mus_rec(notes, t0, t1):
    here = [n for n in notes if t0 <= n[0] < t1]
    cnt = {}
    for n in here:
        cnt[n[3]] = cnt.get(n[3], 0) + 1
    tot = sum(cnt.values())
    mus = {k: round(v / tot, 2) for k, v in sorted(cnt.items(), key=lambda kv: -kv[1])} if tot else {}
    pit = [n[2] for n in here if not n[4]]
    sound = [n for n in notes if not n[4] and n[0] < t1 and n[1] > t0]
    poly = None
    if sound:
        ts = np.arange(t0, t1, 1 / POLY_HZ)
        st, en = np.array([n[0] for n in sound]), np.array([n[1] for n in sound])
        k = ((st[None] <= ts[:, None]) & (en[None] > ts[:, None])).sum(1)
        k = k[k > 0]
        poly = r2(np.percentile(k, POLY_Q)) if len(k) else None
    return dict(mus=mus, mus_n=len(here), range=[min(pit), max(pit)] if pit else None, poly=poly)


def main():
    W = Path(sys.argv[1]).resolve()
    out_dir = W / "inventory"
    out_dir.mkdir(exist_ok=True)
    G = instruments.grid(W)
    bars = np.asarray(G["bars"], float)
    nb = len(bars) - 1
    gj = W / "score/grid.json"
    if gj.exists():
        ob = np.asarray(json.load(open(gj))["bars"], float)
        if len(ob) != len(bars) or np.max(np.abs(ob - bars)) > GRID_TOL:
            print("WARNING grid differs from score/grid.json")
    secs = instruments.sections(W, bars)
    dur = sf.info(str(W / "mix.wav")).duration
    srcs = instruments.sources(W)
    ids = [s["id"] for s in srcs]
    stereo = {s["id"]: f"{s['id']}.L" in ids and f"{s['id']}.R" in ids for s in srcs}

    bt = [(max(0.0, bars[k]), max(0.0, bars[k + 1])) for k in range(nb)]
    st = [(bt[s["bars"][0] - 1][0], bt[s["bars"][1] - 1][1]) for s in secs]
    spans = bt + st + [(0.0, dur)]
    K = len(secs)

    ym, _ = librosa.load(str(W / "mix.wav"), sr=SR, mono=False)
    pmix = float(np.mean(np.atleast_2d(ym).astype(np.float64) ** 2))
    del ym

    jobs = {}
    for s in srcs:
        ch = s["ch"] if s["ch"] in ("L", "R") else None
        jobs.setdefault(str(s["file"]), []).append((s["id"], ch, stereo[s["id"]]))
    res = {}
    with concurrent.futures.ProcessPoolExecutor(WORKERS) as ex:
        for r in ex.map(analyse, [(f, v, spans, pmix) for f, v in jobs.items()]):
            res.update(r)

    # tags
    tags_file = out_dir / "tags.npz"
    have_panns = have_pea = False
    pea_note = "未用: tags.npz missing"
    tags_sha = None
    if tags_file.exists():
        tags_sha = sha1(tags_file)
        z = np.load(tags_file, allow_pickle=False)
        tsrc = [str(x) for x in z["sources"]]
        fps = float(z["fps"])
        try:
            meta = json.loads(str(z["meta"]))
        except Exception:
            meta = {}
        if meta.get("mix_sha") and meta["mix_sha"] != sha1(W / "mix.wav"):
            print("WARNING tags.npz was made from a different mix.wav")
        keep = set(instruments.panns_classes()) - set(PANNS_ALWAYS)
        pc = [str(x) for x in z["panns_classes"]]
        ci = [i for i, c in enumerate(pc) if c in keep]
        have_panns = "panns" in z.files and bool(ci)
        if have_panns:
            P = z["panns"]
            for s in srcs:
                if s["id"] not in tsrc:
                    for r in res[s["id"]]["recs"]:
                        r["panns"] = None
                    continue
                a = P[tsrc.index(s["id"])][:, ci].astype(np.float32)
                for r, (t0, t1) in zip(res[s["id"]]["recs"], spans):
                    sl = idx(len(a), fps, t0, t1)
                    if sl.stop <= sl.start:
                        r["panns"] = None
                        continue
                    m = a[sl].mean(0)
                    r["panns"] = [[pc[ci[j]], r2(m[j])] for j in np.argsort(-m)[:TOP]]
        if "pea" in z.files:
            have_pea, pea_note = True, ""
            A, pv = z["pea"], [str(x) for x in z["pea_vocab"]]
            keys = sorted(set(pv))
            si = [tsrc.index(s["id"]) if s["id"] in tsrc else None for s in srcs]
            m = np.full((len(srcs), nb, A.shape[2]), np.nan)     # mean similarity per source, bar, prompt
            for i, j in enumerate(si):
                if j is None:
                    continue
                a = A[j].astype(np.float32)
                for k, (t0, t1) in enumerate(bt):
                    sl = idx(len(a), fps, t0, t1)
                    if sl.stop > sl.start:
                        m[i, k] = a[sl].mean(0)
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                # a key = its best prompt; z across the keys of one source and bar. (A z per prompt across sources
                # and bars is not comparable between keys: a prompt with a narrow spread gets high z anywhere.)
                km = np.stack([np.nanmax(m[:, :, [p for p, v in enumerate(pv) if v == key]], 2) for key in keys], 2)
                kz = (km - np.nanmean(km, 2, keepdims=True)) / np.nanstd(km, 2, keepdims=True)

                def top(v):
                    ok = np.isfinite(v)
                    return [[keys[j], r2(v[j])] for j in np.argsort(-np.where(ok, v, -np.inf))[:TOP] if ok[j]] or None
                for i, s in enumerate(srcs):
                    recs = res[s["id"]]["recs"]
                    for k in range(nb):
                        recs[k]["pea"] = top(kz[i, k])
                    for q, sc in enumerate(secs):
                        recs[nb + q]["pea"] = top(np.nanmean(kz[i, sc["bars"][0] - 1:sc["bars"][1]], 0))
                    recs[-1]["pea"] = top(np.nanmean(kz[i], 0))
        else:
            pea_note = "未用: " + (str(z["pea_error"]) if "pea_error" in z.files else "no pea in tags.npz")
    for s in srcs:
        for r in res[s["id"]]["recs"]:
            r.setdefault("panns", None)
            if not have_pea:
                r["pea"] = None

    # note-model runs
    for s in srcs:
        notes = run_notes(s["run"]) if s["run"] else None
        for r, (t0, t1) in zip(res[s["id"]]["recs"], spans):
            r.update(mus_rec(notes, t0, t1) if notes is not None else dict(mus=None, mus_n=None, range=None, poly=None))

    # one label for the whole run
    one = {}
    for s in srcs:
        cnt = {}
        for n in (run_notes(s["run"]) if s["run"] else []):
            if not n[4]:
                cnt[n[3]] = cnt.get(n[3], 0) + 1
        big = max(cnt, key=cnt.get) if cnt else None
        one[s["id"]] = big if big and cnt[big] >= ONE_LABEL * sum(cnt.values()) else None

    # cross: pairs of different stems, over the bars where both sound; per pair of stems the best stem/channel combo
    cross = []
    pool = [s["id"] for s in srcs if s["id"] not in ("mix", "inst")]
    env = {i: np.maximum(ENV_FLOOR, 10 * np.log10(np.maximum(res[i]["p"], 1e-30) / pmix)) for i in pool}
    stem_of = lambda i: i.split(".")[0]  # noqa: E731
    for q, sc in enumerate(secs):
        on = [i for i in pool if (res[i]["recs"][nb + q]["peak_db"] or DB_FLOOR) > ACTIVE_DB]
        best = {}
        for x in range(len(on)):
            for y in range(x + 1, len(on)):
                a, b = on[x], on[y]
                if stem_of(a) == stem_of(b):
                    continue           # a stem and its own channels: lr_wave / lr_chroma
                ks = [k for k in range(sc["bars"][0] - 1, sc["bars"][1])
                      if min(res[a]["recs"][k]["peak_db"] or DB_FLOOR, res[b]["recs"][k]["peak_db"] or DB_FLOOR) > ACTIVE_DB]
                if len(ks) < CROSS_BARS:
                    continue
                n10 = min(res[a]["chroma"].shape[1], res[b]["chroma"].shape[1])
                nh = min(len(res[a]["onset"]), len(res[b]["onset"]), len(env[a]), len(env[b]))
                f10 = np.concatenate([np.arange(n10)[idx(n10, FPS, *bt[k])] for k in ks])
                fh = np.concatenate([np.arange(nh)[idx(nh, SR / HOP, *bt[k])] for k in ks])
                c = r2(pearson(res[a]["chroma"][:, f10], res[b]["chroma"][:, f10]))
                o = r2(pearson(res[a]["onset"][fh], res[b]["onset"][fh]))
                e = r2(pearson(env[a][fh], env[b][fh]))
                pa, pb = res[a]["p"][fh].mean(), res[b]["p"][fh].mean()
                d = r1(10 * math.log10(pb / pa)) if pa > 0 and pb > 0 else None
                v = max(c or -1, o or -1, e or -1)
                key = tuple(sorted((stem_of(a), stem_of(b))))
                if v >= CROSS_KEEP and v > best.get(key, (-2,))[0]:
                    best[key] = (v, dict(sec=q, a=a, b=b, chroma=c, onset=o, env=e, ddb=d, n=len(ks)))
        cross += [e for _, e in sorted(best.values(), key=lambda t: -t[0])]

    rel = lambda p: None if p is None else str(Path(p).resolve().relative_to(W)) if str(Path(p).resolve()).startswith(str(W)) else str(p)
    D = dict(version=1, name=W.name,
             inputs=dict(tags_sha=tags_sha, vocab_sha=instruments.vocab_sha(), mix_sha=sha1(W / "mix.wav"), grid="instruments.grid",
                         runs={s["id"]: sha1(s["run"]) for s in srcs if s["run"]}),
             panns=have_panns, pea=have_pea, pea_note=pea_note,
             grid=dict(bars=[float(b) for b in bars], bpb=int(G["bpb"]), unit=int(G["unit"]), nb=nb),
             sections=secs,
             sources=[dict(id=s["id"], stem=s["stem"], ch=s["ch"], file=rel(s["file"]), run=rel(s["run"]), stereo=stereo[s["id"]],
                          one_label=one[s["id"]]) for s in srcs],
             bars={i: res[i]["recs"][:nb] for i in ids},
             sec={i: res[i]["recs"][nb:nb + K] for i in ids},
             song={i: res[i]["recs"][-1] for i in ids},
             cross=cross)
    json.dump(D, open(out_dir / "measure.json", "w"), ensure_ascii=False)
    for s in srcs:
        g = D["song"][s["id"]]
        lr = f"  lrW {g['lr_wave']} lrC {g['lr_chroma']} pan {g['pan_db']}" if stereo[s["id"]] else ""
        run = (f"  run {Path(s['run']).name} ({g['mus_n']} notes" + (f", one label {one[s['id']]}" if one[s["id"]] else "")
               + ")") if s["run"] else "  run -"
        print(f"  {s['id']:10} dB {g['db']:6.1f}  pk {g['peak_db']:6.1f}  act {g['active']:.2f}{lr}{run}")
    print(f"measure: {len(srcs)} sources, {nb} bars, {K} sections, PANNs {'ok' if have_panns else '未用'}, "
          f"PE-A {'ok' if have_pea else '未用'}")


if __name__ == "__main__":
    main()
