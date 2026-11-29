"""Steps 0-4 of the transcription pipeline: audio -> stems, beats, sections, chords, per-part MIDI,
and for the vocal part the lead-vocal notes, f0 and aligned lyrics (and notes and f0 of the backing vocals).

Usage: python3 pipeline/run.py <audio> [--name NAME] [--steps prep,sep_vocal,...] [--force] [--until inv]
                              [--title TITLE --artist ARTIST | --lyrics FILE]

Lyrics (for the vocal part, see pipeline/vocal.py): --lyrics takes a .lrc or plain text file; --title/--artist
download them with tools/fetch_lyrics.py (needs internet). They are kept as work/<name>/lyrics.lrc|txt. Without lyrics the alignment step falls
back to speech recognition (Whisper) and says so; if that fails too, the vocal part is built without lyrics.
An alignment made by speech recognition, or from an older lyrics file, is redone once lyrics are there.
The lyric aligner and the note model's language setting are Japanese only.

Everything lands in work/<name>/. A step is skipped when its output exists,
so a failed run can simply be restarted. Steps are independent processes in separate venvs;
this file only knows how to call them. Step 5 (grid, quantise, merge) is pipeline/score.py.

Instrumentation inventory, measurement half (docs/INVENTORY.md): inv_tags (PANNs + PE-A audio tags on the GPU,
.venv-tag; a failure only means "未用") and inv_measure (per bar / section measures, .venv-mir) run after the
MuScriptor runs and before piano, and write work/<name>/inventory/tags.npz and measure.json. They change no part.
inv_tags also asks for a MuScriptor probe of the piano stem (notes/probe_piano_muscriptor.mid, never read by
score.py). --until inv stops after inv_measure. The inventory itself is decided by pipeline/llm/inventory.js.
"""
import argparse
import json
import re
import os
import shutil
import subprocess
import sys
import queue
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from exe import FFMPEG

ROOT = Path(__file__).resolve().parent.parent
SEP_MODELS = ROOT / "models" / "sep"
LEAD_MODEL = "bs_roformer_karaoke_frazer_becruily.ckpt"  # lead vocal / backing vocals
SW_STEMS = ["vocals", "drums", "bass", "guitar", "piano", "other"]
STEPS = ["prep", "sep_vocal", "sep_lead", "sep_sw", "beat", "struct", "chord_audio", "vocal", "vocal_f0", "backing", "backing_f0", "lyrics",
         "lyric_align", "backing_lyric_align", "multi", "multi_inst", "inv_tags", "inv_measure", "multi_stems", "multi_lr", "piano"]
LR_MAX_CORR = 0.8   # stereo stems whose channels correlate less are two instruments (see multi_lr)
MUS_MIN_MIB = 5000    # free GPU memory a MuScriptor run needs (measured peak 4.2 GB per process, CUDA context included)
MUS_PER_GPU = 4       # at most this many MuScriptor runs share one GPU (decoding is sequential and leaves it mostly idle)
PIANO_MIN_DB = -40.0  # a stem quieter than this relative to the mix counts as "instrument not in the song"

ENV = dict(os.environ, PATH=f"{FFMPEG.parent}:{os.environ['PATH']}")


def gpu_free():
    """[(index, free MiB)] of all GPUs, most free first (the machine is shared)."""
    out = subprocess.run(["nvidia-smi", "--query-gpu=index,memory.free", "--format=csv,noheader,nounits"],
                         capture_output=True, text=True, check=True).stdout
    return sorted(((i, int(f)) for i, f in (l.split(", ") for l in out.strip().splitlines())), key=lambda x: -x[1])


def free_gpu():
    """Index of the GPU with the most free memory."""
    idx, free = gpu_free()[0]
    print(f"    gpu {idx} ({free} MiB free)", flush=True)
    return idx


def sh(cmd, log, gpu=False, cwd=ROOT, stdout=None, fatal=True, **env):
    """gpu: False, True (the GPU with the most free memory) or a GPU index to run on."""
    e = dict(ENV, **env)
    if gpu is True:
        e["CUDA_VISIBLE_DEVICES"] = free_gpu()
    elif gpu is not False:
        e["CUDA_VISIBLE_DEVICES"] = str(gpu)
    with open(log, "w") as lf:
        r = subprocess.run([str(c) for c in cmd], cwd=cwd, env=e, stderr=lf,
                           stdout=open(stdout, "w") if stdout else lf)
    if r.returncode and fatal:
        sys.exit(f"step failed (exit {r.returncode}), see {log}")
    return r.returncode == 0


def lr_corr(stem, write=None):
    """correlation of the two channels of a stereo stem; write="L"/"R" also saves that channel as <stem>_L/R.wav"""
    code = ("import sys,numpy as np,soundfile as sf\n"
            "y,sr=sf.read(sys.argv[1],dtype='float32',always_2d=True)\n"
            "c=sys.argv[2]\n"
            "if c in 'LR': sf.write(sys.argv[1][:-4]+'_'+c+'.wav',y[:,0 if c=='L' else -1],sr)\n"
            "print(np.corrcoef(y[:,0],y[:,-1])[0,1] if y.shape[1]>1 else 1.0)")
    return float(subprocess.run([ROOT / ".venv-mir/bin/python", "-c", code, stem, write or "-"],
                                capture_output=True, text=True, check=True).stdout)


def rel_db(stem, mix):
    code = ("import sys,numpy as np,soundfile as sf\n"
            "d=lambda f:10*np.log10(np.mean(sf.read(f,dtype='float32')[0]**2)+1e-12)\n"
            "print(d(sys.argv[1])-d(sys.argv[2]))")
    return float(subprocess.run([ROOT / ".venv-mir/bin/python", "-c", code, stem, mix],
                                capture_output=True, text=True, check=True).stdout)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("audio")
    ap.add_argument("--name")
    ap.add_argument("--steps", default=",".join(STEPS))
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--title", help="song title, to download the lyrics")
    ap.add_argument("--artist", default="")
    ap.add_argument("--lyrics", help="lyrics file (.lrc or plain text) to use instead of downloading")
    ap.add_argument("--until", choices=["inv"], help="inv: stop after inv_measure (before piano)")
    ap.add_argument("--inst", help="official instrumental (karaoke / off-vocal) of the same recording: replaces the "
                                   "separated accompaniment, and the 6-stem separation runs on it (no voice in the stems)")
    a = ap.parse_args()
    audio = Path(a.audio).resolve()
    W = ROOT / "work" / (a.name or audio.stem)
    logs = W / "logs"
    for d in ("sep/sw", "beat", "struct", "chord", "notes", "logs"):
        (W / d).mkdir(parents=True, exist_ok=True)
    mix = W / "mix.wav"
    vocals, inst = W / "sep/vocals.wav", W / "sep/instrumental.wav"
    official = W / "sep/inst_official.wav"   # --inst, aligned to mix.wav (tools/align_inst.py)
    lead, backing = W / "sep/lead.wav", W / "sep/backing.wav"
    sw = {s: W / f"sep/sw/{s}.wav" for s in SW_STEMS}

    def step(name, outputs):
        if name not in a.steps.split(","):
            return False
        if not a.force and all(Path(o).exists() for o in outputs):
            print(f"[{name}] up to date", flush=True)
            return False
        print(f"[{name}] running", flush=True)
        step.t0, step.name = time.time(), name
        return True

    def done():
        print(f"[{step.name}] done in {time.time() - step.t0:.0f}s", flush=True)

    if step("prep", [mix]):
        sh(["ffmpeg", "-y", "-i", audio, "-ar", "44100", "-ac", "2", "-c:a", "pcm_s16le", mix], logs / "prep.log")
        done()

    AS = [ROOT / ".venv-sep/bin/audio-separator", "--model_file_dir", SEP_MODELS, "--output_format", "WAV"]
    if a.inst and step("prep", [official]):
        (W / "sep").mkdir(exist_ok=True)
        sh([ROOT / ".venv-mir/bin/python", ROOT / "tools/align_inst.py", mix, Path(a.inst).resolve(), official],
           logs / "align_inst.log")
        print("    " + (logs / "align_inst.log").read_text().strip(), flush=True)
        done()
    if step("sep_vocal", [vocals, inst]):
        tmp = W / "sep/_vb"
        sh(AS + [mix, "--output_dir", tmp, "--ensemble_preset", "vocal_balanced"], logs / "sep_vocal.log", gpu=True)
        shutil.move(next(tmp.glob("*(Vocals)*.wav")), vocals)
        shutil.move(next(tmp.glob("*(Instrumental)*.wav")), inst)
        shutil.rmtree(tmp)
        if official.exists():   # the release's own accompaniment beats the separated one; keep that for comparison
            shutil.move(inst, W / "sep/instrumental_separated.wav")
            shutil.copy(official, inst)
        done()
    if step("sep_lead", [lead, backing]):
        # the melody is the lead singer's line: without this split, backing-only passages become melody notes
        tmp = W / "sep/_lead"
        sh(AS + [vocals, "--output_dir", tmp, "-m", LEAD_MODEL], logs / "sep_lead.log", gpu=True)
        shutil.move(next(tmp.glob("*(Vocals)*.wav")), lead)
        shutil.move(next(tmp.glob("*(Instrumental)*.wav")), backing)
        shutil.rmtree(tmp)
        done()
    if step("sep_sw", sw.values()):
        tmp = W / "sep/_sw"
        # on the official instrumental when there is one: the instrument stems then hold no voice
        sh(AS + [official if official.exists() else mix, "--output_dir", tmp, "-m", "BS-Roformer-SW.ckpt"],
           logs / "sep_sw.log", gpu=True)
        for s, dst in sw.items():
            shutil.move(next(tmp.glob(f"*({s})*.wav")), dst)
        shutil.rmtree(tmp)
        done()

    if step("beat", [W / "beat/beats.tsv"]):
        sh([ROOT / ".venv-mir/bin/beat_this", mix, "--gpu", "0", "-o", W / "beat/beats.tsv"], logs / "beat.log", gpu=True)
        done()
    if step("struct", [W / "struct/mix.json"]):
        # needs ~7 GB VRAM even in bf16; CPU takes well under realtime
        sh([ROOT / ".venv-sf/bin/python", ROOT / "tools/songformer_run.py", mix, W / "struct"], logs / "struct.log",
           SONGFORMER_DEVICE="cpu", OMP_NUM_THREADS="16")
        done()
    if step("chord_audio", [W / "chord/lv.json"]):
        # lv-chordia resolves relative paths against its own install dir: mix is absolute
        sh([ROOT / ".venv-mir/bin/lv-chordia", mix, "--chord-dict", "full"], logs / "chord_audio.log", gpu=True,
           stdout=W / "chord/lv.json")
        done()

    # vocal part: notes, f0 and mora times of the lead vocal; pipeline/vocal.py (called by score.py) joins them
    if step("vocal", [W / "notes/lead_game.mid"]):
        sh([ROOT / "tools/run_game.sh", lead, W / "notes/lead_game.mid", "ja"], logs / "vocal.log", gpu=True)
        done()
    if step("vocal_f0", [W / "notes/lead_f0.npy"]):
        sh([ROOT / ".venv-some/bin/python", ROOT / "tools/vocal_f0.py", lead, W / "notes/lead_f0.npy"],
           logs / "vocal_f0.log", gpu=True)
        done()
    # the same two for the backing vocals: harmony lines, doubles, call-and-response (decided later like the lead)
    if step("backing", [W / "notes/backing_game.mid"]):
        sh([ROOT / "tools/run_game.sh", backing, W / "notes/backing_game.mid", "ja"], logs / "backing.log", gpu=True)
        done()
    if step("backing_f0", [W / "notes/backing_f0.npy"]):
        sh([ROOT / ".venv-some/bin/python", ROOT / "tools/vocal_f0.py", backing, W / "notes/backing_f0.npy"],
           logs / "backing_f0.log", gpu=True)
        done()
    lyr_files = [W / "lyrics.lrc", W / "lyrics.txt"]  # line times preferred
    meta = W / "meta.json"   # title and artist for the score (pipeline/engrave.py)
    if a.title:
        info = dict(title=a.title, artist=a.artist)
        if not meta.exists() or json.loads(meta.read_text(encoding="utf-8")) != info:
            meta.write_text(json.dumps(info, ensure_ascii=False), encoding="utf-8")
    if a.lyrics:  # a given file is always used, whatever --steps says
        text, dst = Path(a.lyrics).read_text(encoding="utf-8"), lyr_files[not a.lyrics.endswith(".lrc")]
        if not dst.exists() or dst.read_text(encoding="utf-8") != text or all(f.exists() for f in lyr_files):
            for f in lyr_files:
                f.unlink(missing_ok=True)
            dst.write_text(text, encoding="utf-8")
        print(f"[lyrics] using {a.lyrics}", flush=True)
    elif "lyrics" not in a.steps.split(","):
        pass
    elif not a.title:
        print("[lyrics] no --title or --lyrics given", flush=True)
    elif step("lyrics", [W / "lyrics.txt"]):
        ok = sh([sys.executable, ROOT / "tools/fetch_lyrics.py", a.title, a.artist, W / "lyrics", "--audio", mix],
                logs / "lyrics.log", fatal=False)
        print("    " + (logs / "lyrics.log").read_text().strip().replace("\n", "\n    "), flush=True)
        done() if ok else print("[lyrics] nothing downloaded", flush=True)
    lyr, al = next((f for f in lyr_files if f.exists()), None), W / "notes/lyrics_align.json"
    if lyr and al.exists() and "lyric_align" in a.steps.split(","):
        used = json.loads(al.read_text(encoding="utf-8"))["meta"].get("lyrics")  # None: made by speech recognition
        if not used or Path(used).name != lyr.name or lyr.stat().st_mtime > al.stat().st_mtime:
            print(f"[lyric_align] {al.name} was not made from the present {lyr.name}: redoing it", flush=True)
            al.unlink()
    if step("lyric_align", [al]):
        if not lyr:
            print("[lyric_align] NO LYRICS: falling back to speech recognition (Whisper), expect wrong words", flush=True)
        ok = sh([ROOT / ".venv-align/bin/python", ROOT / "tools/lyric_align.py", lead, W / "notes/lyrics_align.json"] +
                (["--lyrics", lyr] if lyr else ["--asr", "whisper", "--aligners", "ctc"]),
                logs / "lyric_align.log", gpu=True, fatal=False)
        done() if ok else print(f"[lyric_align] failed, see {logs / 'lyric_align.log'}: the vocal part will have no lyrics",
                                flush=True)

    # lyrics in brackets are the backing singers' own words: align them on the backing vocal stem
    bal = W / "notes/backing_lyrics_align.json"
    if lyr and backing.exists() and re.search(r"[（(][^）)]+[）)]", lyr.read_text(encoding="utf-8")) and \
            step("backing_lyric_align", [bal]):
        sh([ROOT / ".venv-align/bin/python", ROOT / "tools/lyric_align.py", backing, bal, "--lyrics", lyr, "--only-parens"],
           logs / "backing_lyric_align.log", gpu=True, fatal=False)
        done()

    # MuScriptor runs are collected first and then run together: they do not depend on each other. Each GPU takes as
    # many runs at once as its free memory holds (MUS_MIN_MIB each, at most MUS_PER_GPU); with room for only one run
    # in total they run one after another as before
    mus_jobs = []

    def muscriptor(name, wav, out):
        if name not in a.steps.split(","):
            return
        if not a.force and out.exists():
            print(f"[{name}] {out.name} up to date", flush=True)
            return
        mus_jobs.append((name, wav, out))

    # the same model on three views of the song: each run finds notes the others miss (score.py merges them)
    muscriptor("multi", mix, W / "notes/mix_muscriptor.mid")
    muscriptor("multi_inst", inst, W / "notes/inst_muscriptor.mid")
    if "multi_stems" in a.steps.split(","):
        for s in ("guitar", "bass", "other"):
            if sw[s].exists() and rel_db(sw[s], mix) > PIANO_MIN_DB:
                muscriptor("multi_stems", sw[s], W / f"notes/stem_{s}_muscriptor.mid")
    # two instruments of one kind panned apart (double-tracked guitars, keys left and synth right): when the stem's
    # channels are far from identical, each channel is transcribed on its own and becomes a part of its own
    # (<stem>_L, <stem>_R in score.py); one instrument in the centre gives near-identical channels and is left alone
    if "multi_lr" in a.steps.split(","):
        for s in ("guitar", "other"):
            if not sw[s].exists() or rel_db(sw[s], mix) <= PIANO_MIN_DB:
                continue
            r = lr_corr(sw[s])
            if r >= LR_MAX_CORR:
                print(f"[multi_lr] {s}: channels correlate {r:.2f}, one part", flush=True)
                continue
            print(f"[multi_lr] {s}: channels correlate {r:.2f}, left and right transcribed as two parts", flush=True)
            for c in "LR":
                lr_corr(sw[s], write=c)
                muscriptor("multi_lr", W / f"sep/sw/{s}_{c}.wav", W / f"notes/stem_{s}_{c}_muscriptor.mid")
    # the inventory's look at the piano stem's labels: a file name build_parts does not read (stem_piano_* it would)
    if "inv_tags" in a.steps.split(",") and sw["piano"].exists() and rel_db(sw["piano"], mix) > PIANO_MIN_DB:
        muscriptor("inv_tags", sw["piano"], W / "notes/probe_piano_muscriptor.mid")
    if mus_jobs:
        room = {i: min(MUS_PER_GPU, f // MUS_MIN_MIB) for i, f in gpu_free()}
        # round robin: one run on every GPU with room before a second run on any of them
        slots = [i for k in range(MUS_PER_GPU) for i, n in room.items() if n > k][:len(mus_jobs)] or [free_gpu()]
        print(f"[muscriptor] {len(mus_jobs)} runs, {len(slots)} at a time on GPU(s) "
              + ", ".join(f"{g}x{slots.count(g)}" for g in dict.fromkeys(slots)), flush=True)
        pool = queue.Queue()
        for g in slots:
            pool.put(g)

        def run_mus(job):
            name, wav, out = job
            g = pool.get()
            try:
                t0 = time.time()
                # --detect-tempo false keeps note times in audio seconds; the bar grid comes from Beat This!
                ok = sh([ROOT / ".venv-mus/bin/python", ROOT / "tools/muscriptor_lowmem.py", "transcribe", wav, "-m",
                         "large", "--dtype", "bfloat16", "-d", "cuda", "--detect-tempo", "false", "-o", out],
                        logs / f"{out.stem}.log", gpu=g, fatal=False)
                print(f"[{name}] {out.name} {'done' if ok else 'FAILED'} in {time.time() - t0:.0f}s on gpu {g}", flush=True)
                return ok, out
            finally:
                pool.put(g)

        t0 = time.time()
        with ThreadPoolExecutor(len(slots)) as ex:
            results = list(ex.map(run_mus, mus_jobs))
        # the inventory's piano probe is evidence only: its failure stops nothing
        failed = [o.name for (ok, o), (name, _, _) in zip(results, mus_jobs) if not ok and name != "inv_tags"]
        if failed:
            sys.exit(f"MuScriptor failed for {', '.join(failed)}, see {logs}")
        print(f"[muscriptor] all done in {time.time() - t0:.0f}s", flush=True)

    # instrumentation inventory, measurement half: tags, then measures (they read the runs above)
    (W / "inventory").mkdir(exist_ok=True)
    if step("inv_tags", [W / "inventory/tags.npz"]):
        ok = sh([ROOT / ".venv-tag/bin/python", ROOT / "tools/inv_tags.py", W], logs / "inv_tags.log", gpu=True,
                fatal=False)   # PE-A comes from the Hugging Face cache (downloaded on the first run)
        tl = (logs / "inv_tags.log").read_text().splitlines()
        for line in [x for x in tl if x.startswith("WARNING")] + tl[-1:] * ok:   # a CPU fallback must not pass silently
            print(f"    {line}", flush=True)
        done() if ok else print(f"[inv_tags] failed, see {logs / 'inv_tags.log'}: PANNs and PE-A 未用", flush=True)
    # measure.json is redone when what it read changed: tags.npz, or a note-model run that is newer, new or gone
    meas = W / "inventory/measure.json"
    newer = []
    if meas.exists():
        newer = [f.name for f in (W / "inventory/tags.npz", *sorted((W / "notes").glob("*_muscriptor.mid")))
                 if f.exists() and f.stat().st_mtime > meas.stat().st_mtime]
        try:
            newer += [f"{Path(x['run']).name} (gone)" for x in json.load(open(meas))["sources"]
                      if x.get("run") and not (W / x["run"]).exists()]
        except (ValueError, KeyError, TypeError):
            newer.append(f"{meas.name} unreadable")
    if newer and "inv_measure" in a.steps.split(","):
        print(f"[inv_measure] {', '.join(newer)} changed since {meas.name}: redoing it", flush=True)
        meas.unlink()
    if step("inv_measure", [meas]):
        sh([ROOT / ".venv-mir/bin/python", ROOT / "tools/inv_measure.py", W], logs / "inv_measure.log")
        print("    " + (logs / "inv_measure.log").read_text().strip().splitlines()[-1], flush=True)
        done()
    if a.until == "inv":
        print("[until] stopped after inv_measure", flush=True)
        return

    if "piano" in a.steps.split(",") and sw["piano"].exists():
        level = rel_db(sw["piano"], mix)
        if level < PIANO_MIN_DB:
            print(f"[piano] stem at {level:.0f} dB re mix: no piano, skipped", flush=True)
        elif step("piano", [W / "notes/piano_transkun.mid"]):
            sh([ROOT / ".venv-mir/bin/transkun", sw["piano"], W / "notes/piano_transkun.mid", "--device", "cuda"],
               logs / "piano.log", gpu=True)
            done()


if __name__ == "__main__":
    main()
