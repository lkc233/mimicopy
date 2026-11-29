"""RMVPE f0 of a vocal stem, one value per 10 ms (0 = unvoiced). Run with .venv-some.
Usage: vocal_f0.py <vocals.wav> <out.npy>"""
import sys
from pathlib import Path
SOME = Path(__file__).resolve().parent.parent / "models" / "SOME"
sys.path.insert(0, str(SOME))
import librosa, numpy as np
from modules.rmvpe.inference import RMVPE
y, _ = librosa.load(sys.argv[1], sr=16000, mono=True)
rm = RMVPE(str(SOME / "pretrained/rmvpe/model.pt"))
f0 = np.concatenate([rm.infer_from_audio(y[i:i + 16000 * 30], 16000) for i in range(0, len(y), 16000 * 30)])
np.save(sys.argv[2], f0.astype(np.float32))
print("frames", len(f0), "voiced %.0f%%" % (100 * (f0 > 0).mean()))
