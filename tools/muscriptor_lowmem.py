"""Run the muscriptor CLI with low peak GPU memory.

Upstream load_model builds the model and loads the fp32 state dict directly on the
target device, then casts, so the large model peaks at >2x its bf16 size on the GPU.
Here the model is loaded and cast on CPU, then moved to the GPU once.

Usage: python tools/muscriptor_lowmem.py transcribe <audio> -m large --dtype bfloat16 ...
(same arguments as the `muscriptor` CLI; --device is taken as the final device).
"""
import sys
import torch
from muscriptor import transcription_model as tm
from muscriptor.main import app

_orig = tm.TranscriptionModel.load_model.__func__


def _load_model(cls, weights_path=None, device=None, dtype=None):
    target = torch.device(device) if device not in (None, "auto") else torch.device("cuda")
    model = _orig(cls, weights_path=weights_path, device="cpu", dtype=dtype or "bfloat16")
    model._model.to(target)
    model._device = target
    # conditioners remember the build device in a plain attribute and move inputs there
    for m in model._model.modules():
        if isinstance(getattr(m, "device", None), (str, torch.device)):
            m.device = target
    torch.cuda.empty_cache()
    print(f"[lowmem] model on {target}, allocated {torch.cuda.memory_allocated(target) / 2**30:.2f} GiB", file=sys.stderr)
    return model


tm.TranscriptionModel.load_model = classmethod(_load_model)

if __name__ == "__main__":
    app()
