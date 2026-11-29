"""Audio tags for the instrumentation inventory: what kind of sound each source holds, 10 times a second, from two
open models run locally on the GPU. A measurement only: tools/inv_measure.py averages it per bar and section.

Usage: .venv-tag/bin/python tools/inv_tags.py work/<name> [--device cuda|cpu] [--no-pea]
       Usually run by pipeline/run.py (step inv_tags) on the GPU. setup.sh downloads the PANNs files; the PE-A
       weights come from Hugging Face into its cache on the first run.
Sources: pipeline/instruments.py sources(W) in its order (mix, inst, the SW stems, <stem>.L/.R cut in memory). A stem
         and the mix are tagged as the mean of their channels; <stem>.L is channel 0, <stem>.R the last channel.
Models:
  PANNs Cnn14_DecisionLevelMax (models/panns/Cnn14_DecisionLevelMax_mAP=0.385.pth, Zenodo 3987831, weights CC BY 4.0,
        code MIT): 527 AudioSet classes, sigmoid probability per 10 ms frame, max-pooled to 10 fps. Its class is loaded
        from panns_inference/models.py by file: importing the package runs wget to download files.
  PE-A-Frame base (facebook/pe-a-frame-base, commit 4852459e of branch perception_models, Apache-2.0; code perception_models,
        Apache-2.0), optional: frame-level audio-text similarity (the dot product of the audio frame embedding and
        the text embedding, unscaled: the model's 25 fps frames averaged onto the 10 fps grid) for every prompt of
        instruments.pea_prompts(). fp16 on the GPU, the prompts encoded one after another. Any failure (import,
        weights, out of memory) or --no-pea leaves the pea arrays out and writes pea_error; the exit code stays 0.
Output: W/inventory/tags.npz (np.savez_compressed); S sources, T = ceil(mix duration * 10), shorter sources padded with 0:
  sources       str (S,)            source ids
  fps           float64 ()          10.0; tag frame j covers [j/10, (j+1)/10) s
  panns         float16 (S, T, 527) PANNs probabilities, all 527 classes
  panns_classes str (527,)          the labels, in models/panns/class_labels_indices.csv order
  pea           float16 (S, T, P)   PE-A similarity per prompt                                 (optional)
  pea_prompts   str (P,)            the prompt text                                            (optional)
  pea_vocab     str (P,)            the vocabulary key of each prompt                          (optional)
  pea_error     str ()              why PE-A is absent; present only when pea is absent
  meta          str ()              JSON {mix_sha, vocab_sha, panns_ckpt, pea_model, device, seconds, torch}
Log (stderr): torch version, CUDA version and device first ("WARNING running on CPU" when cuda was asked for but is
not available), then one line per source and model, the peak GPU memory, and a last line
  tags: <S> sources, <T> frames, PANNs ok, PE-A ok|未用 (<why>), <seconds> s
It decides nothing.
"""
import argparse
import csv
import hashlib
import importlib.util
import json
import math
import os
import sys
import time
import types
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "pipeline"))
import instruments  # noqa: E402

FPS = 10.0                       # contract: tag frame rate
PANNS_DIR = ROOT / "models/panns"
PANNS_CKPT = PANNS_DIR / "Cnn14_DecisionLevelMax_mAP=0.385.pth"
PANNS_CSV = PANNS_DIR / "class_labels_indices.csv"
PANNS_SR, PANNS_FPS = 32000, 100     # model settings: hop 320 at 32 kHz = 100 frames/s
PANNS_CFG = dict(sample_rate=PANNS_SR, window_size=1024, hop_size=320, mel_bins=64, fmin=50, fmax=14000,
                 classes_num=527)
PANNS_CHUNK = 60.0               # s per forward pass: bounded memory for any song length
PANNS_MIN = 1.0                  # s: a shorter last chunk is zero-padded (the CNN pools time by 32)
PEA_REPO, PEA_NAME, PEA_REV = "facebook/pe-a-frame-base", "pe-a-frame-base", "4852459e815078af79bb0fa63889fb39381e4ded"
PEA_CHUNK = 30.0                 # s per audio forward pass: attention memory stays small on an 8 GB GPU
P = lambda *a: print(*a, file=sys.stderr, flush=True)  # noqa: E731


def sha1(f):
    h = hashlib.sha1()
    with open(f, "rb") as fh:
        for b in iter(lambda: fh.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def load_sources(W):
    """[(id, mono float32 at the file's rate, rate)]; each file is read once"""
    import soundfile as sf
    cache, out = {}, []
    for s in instruments.sources(W):
        f = str(s["file"])
        if f not in cache:
            cache = {f: sf.read(f, dtype="float32", always_2d=True)}   # one file in memory at a time
        y, sr = cache[f]
        x = y.mean(1) if s["ch"] == "LR" else y[:, 0 if s["ch"] == "L" else -1]
        out.append((s["id"], np.ascontiguousarray(x), sr))
    return out


def resample(x, sr, to):
    import librosa
    return x if sr == to else librosa.resample(x, orig_sr=sr, target_sr=to, res_type="soxr_hq").astype(np.float32)


def to_grid(v, fps, T):
    """(n, C) frames at fps -> (T, C) on the 10 fps grid: mean of the frames whose centre falls in each tag frame"""
    j = np.floor((np.arange(len(v)) + 0.5) / fps * FPS).astype(int)
    k = j < T
    s, c = np.zeros((T, v.shape[1]), np.float64), np.zeros(T)
    np.add.at(s, j[k], v[k])
    np.add.at(c, j[k], 1)
    return (s / np.maximum(c, 1)[:, None]).astype(np.float32)


def panns_model(dev):
    """Cnn14_DecisionLevelMax from the installed file, without running panns_inference/__init__.py"""
    import torch
    spec = importlib.util.find_spec("panns_inference")   # locates the package without importing it
    d = Path(spec.submodule_search_locations[0])
    pkg = types.ModuleType("panns_inference")
    pkg.__path__ = [str(d)]
    sys.modules["panns_inference"] = pkg                 # stub parent, so models.py's relative import resolves
    for name in ("pytorch_utils", "models"):
        sp = importlib.util.spec_from_file_location(f"panns_inference.{name}", d / f"{name}.py")
        m = importlib.util.module_from_spec(sp)
        sys.modules[sp.name] = m
        sp.loader.exec_module(m)
    model = m.Cnn14_DecisionLevelMax(**PANNS_CFG)
    ck = torch.load(PANNS_CKPT, map_location="cpu", weights_only=False)
    model.load_state_dict(ck["model"])
    return model.to(dev).eval()


def panns_tags(model, x, dev, T):
    """mono 32 kHz -> (T, 527): framewise probabilities max-pooled to 10 fps"""
    import torch
    n, hop, fr = len(x), int(PANNS_CHUNK * PANNS_SR), []
    for a in range(0, max(n, 1), hop):
        c = x[a:a + hop]
        m = len(c)
        if m < PANNS_MIN * PANNS_SR:
            c = np.pad(c, (0, int(PANNS_MIN * PANNS_SR) - m))
        with torch.inference_mode():
            o = model(torch.from_numpy(c)[None].to(dev))["framewise_output"][0].float().cpu().numpy()
        fr.append(o[:int(math.ceil(m / PANNS_SR * PANNS_FPS))])
    v = np.concatenate(fr)
    k = PANNS_FPS // int(FPS)
    nT = min(T, int(math.ceil(len(v) / k)))
    v = np.pad(v, ((0, nT * k - len(v)), (0, 0)), constant_values=0) if len(v) < nT * k else v[:nT * k]
    out = np.zeros((T, v.shape[1]), np.float32)
    out[:nT] = v.reshape(nT, k, -1).max(1)
    return out


def pea_setup(dev):
    """model, its sample rate and hop, the text embeddings (P, D) and the snapshot name"""
    import torch
    from huggingface_hub import snapshot_download
    try:
        import torchcodec.decoders  # noqa: F401
    except Exception:                           # noqa: BLE001  needs FFmpeg's shared libraries (apt install ffmpeg);
        dec = types.ModuleType("torchcodec.decoders")   # without them: it only decodes files, and we pass waveforms
        dec.AudioDecoder = dec.VideoDecoder = None
        sys.modules["torchcodec.decoders"] = dec
    from core.audio_visual_encoder import PEAudioFrame, PEAudioFrameTransform
    ck = snapshot_download(repo_id=PEA_REPO, revision=PEA_REV)
    model = PEAudioFrame.from_config(ck, pretrained=True)
    dt = torch.float16 if dev.type == "cuda" else torch.float32
    model = model.to(dev, dt).eval()
    tok = PEAudioFrameTransform.from_config(ck).tokenizer
    prompts = instruments.pea_prompts()
    te = []
    with torch.inference_mode():
        for _, p in prompts:                    # one prompt at a time: small activations
            b = tok([p], return_tensors="pt", padding="longest", truncation=True, max_length=512).to(dev)
            te.append(model.text_head(model._get_text_output(b["input_ids"], b["attention_mask"]).pooler_output)[0])
    dac = model.config.audio_model.dac_vae_encoder
    return model, dac.sampling_rate, dac.hop_length, torch.stack(te), prompts, f"{PEA_REPO}@{Path(ck).name}"


def pea_tags(model, sr, hop, te, x, dev, T):
    """mono at the model rate -> (T, P): per 25 fps frame the dot product with each prompt, averaged to 10 fps"""
    import torch
    step, fr = int(PEA_CHUNK * sr), []
    for a in range(0, max(len(x), 1), step):
        c = torch.from_numpy(x[a:a + step])
        m = len(c)
        if m % hop:
            c = torch.nn.functional.pad(c[None, None], (0, hop - m % hop), mode="reflect" if m > hop else "constant")[0, 0]
        with torch.inference_mode():
            ae = model.audio_head(model.audio_model(c[None, None].to(dev, te.dtype)).last_hidden_state)[0]
            fr.append((ae @ te.T).float().cpu().numpy()[:int(math.ceil(m / hop))])
    return to_grid(np.concatenate(fr), sr / hop, T)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("W")
    ap.add_argument("--device", default="cuda", choices=("cuda", "cpu"))
    ap.add_argument("--no-pea", action="store_true")
    a = ap.parse_args()
    W = Path(a.W).resolve()
    t0 = time.time()
    import soundfile as sf
    import torch
    cuda = a.device == "cuda" and torch.cuda.is_available()
    dev = torch.device("cuda" if cuda else "cpu")
    P(f"torch {torch.__version__} cuda {torch.version.cuda} device {dev}"
      + (f" ({torch.cuda.get_device_name(0)})" if cuda else ""))
    if a.device == "cuda" and not cuda:
        P("WARNING running on CPU")
    T = int(math.ceil(sf.info(str(W / "mix.wav")).duration * FPS))
    src = load_sources(W)
    ids = [s for s, _, _ in src]
    with open(PANNS_CSV) as f:
        classes = [r[2] for r in list(csv.reader(f))[1:]]
    model = panns_model(dev)
    panns = np.zeros((len(src), T, len(classes)), np.float16)
    for i, (s, x, sr) in enumerate(src):
        panns[i] = panns_tags(model, resample(x, sr, PANNS_SR), dev, T)
        top = panns[i].astype(np.float32).mean(0).argsort()[::-1][:3]
        P(f"  panns {s:10} " + "  ".join(f"{classes[k]} {panns[i, :, k].astype(np.float32).mean():.2f}" for k in top))
    del model
    if cuda:
        torch.cuda.empty_cache()
    out = dict(sources=np.array(ids), fps=np.float64(FPS), panns=panns, panns_classes=np.array(classes))
    pea_model, err = None, "--no-pea" if a.no_pea else ""
    if not a.no_pea:
        try:
            m, psr, hop, te, prompts, pea_model = pea_setup(dev)
            pea = np.zeros((len(src), T, len(prompts)), np.float16)
            for i, (s, x, sr) in enumerate(src):
                pea[i] = pea_tags(m, psr, hop, te, resample(x, sr, psr), dev, T)
                mu = pea[i].astype(np.float32).mean(0)
                P(f"  pea   {s:10} " + "  ".join(f"{prompts[k][1]} {mu[k]:.3f}" for k in mu.argsort()[::-1][:3]))
            out.update(pea=pea, pea_prompts=np.array([p for _, p in prompts]), pea_vocab=np.array([k for k, _ in prompts]))
            del m, te
        except Exception as e:                  # noqa: BLE001  PE-A is optional by contract
            err, pea_model = f"{type(e).__name__}: {e}".splitlines()[0][:300], None
            P(f"WARNING PE-A not used: {err}")
            if cuda:
                torch.cuda.empty_cache()
    if "pea" not in out:
        out["pea_error"] = np.array(err)
    if cuda:
        P(f"peak GPU memory (torch allocated) {torch.cuda.max_memory_allocated() / 2**30:.2f} GiB")
    secs = round(time.time() - t0, 1)
    out["meta"] = np.array(json.dumps(dict(mix_sha=sha1(W / "mix.wav"), vocab_sha=instruments.vocab_sha(),
                                           panns_ckpt=PANNS_CKPT.name, pea_model=pea_model, device=str(dev),
                                           seconds=secs, torch=torch.__version__)))
    (W / "inventory").mkdir(exist_ok=True)
    tmp = W / "inventory/tags.tmp.npz"
    np.savez_compressed(tmp, **out)
    os.replace(tmp, W / "inventory/tags.npz")
    P(f"tags: {len(ids)} sources, {T} frames, PANNs ok, PE-A " + ("ok" if "pea" in out else f"未用 ({err})")
      + f", {secs} s")


if __name__ == "__main__":
    main()
