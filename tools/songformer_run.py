"""Run SongFormer structure analysis on one audio file with low GPU memory.

Upstream infer.py runs MuQ + MusicFM in fp32 on 420 s windows inside worker processes, which
needs more VRAM than the shared GPUs here have free. This runs its in-process --debug path
(one file, same code) under bf16 autocast. The pipeline runs it on the CPU (pipeline/run.py sets
SONGFORMER_DEVICE=cpu; a 4-minute song takes about 1.5 minutes). On a GPU it does not finish: the
bf16 output reaches a numpy conversion ("Got unsupported ScalarType BFloat16") and no file is written.
SONGFORMER_DEVICE needs this line in models/SongFormer/src/SongFormer/infer/infer.py:
    device = os.environ.get("SONGFORMER_DEVICE", f"cuda:{rank}")

Usage: SONGFORMER_DEVICE=cpu python tools/songformer_run.py <audio> <out_dir>
Writes <out_dir>/<audio stem>.json: [{"label", "start", "end"}, ...] in seconds.
"""
import os
import sys
import tempfile
from pathlib import Path

audio, out_dir = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
SF = Path(__file__).resolve().parent.parent / "models" / "SongFormer" / "src" / "SongFormer"
os.chdir(SF)  # ckpts/ and configs/ are resolved relative to this directory
sys.path[:0] = [str(SF), str(SF.parent / "third_party")]

import torch  # noqa: E402
from infer import infer  # noqa: E402

scp = Path(tempfile.mkdtemp()) / "in.scp"
scp.write_text(f"{audio}\n")
args = infer.argparse.Namespace(
    input_path=str(scp), output_path=str(out_dir), gpu_num=1, num_thread_per_gpu=1,
    model="SongFormer", checkpoint="SongFormer.safetensors", config_path="SongFormer.yaml",
    no_rule_post_processing=False, debug=True)
dev = os.environ.setdefault("SONGFORMER_DEVICE", "cuda:0")  # needs a local patch in infer.py
with torch.autocast("cuda", dtype=torch.bfloat16, enabled=dev.startswith("cuda")):
    try:
        infer.main(args)  # debug mode calls exit(0) when done
    except SystemExit:
        pass
out = out_dir / f"{audio.stem}.json"
print("wrote", out) if out.exists() else sys.exit(f"no output for {audio}")
