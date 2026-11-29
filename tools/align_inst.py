"""Align an official instrumental (karaoke / off-vocal) release to the song it belongs to.

Usage: .venv-mir/bin/python tools/align_inst.py <mix.wav> <instrumental audio> <out.wav>

The two releases rarely start at the same sample and are often mastered at a different level. The offset comes from
cross-correlating the first 60 s (where the accompaniment dominates both), the level from a least-squares gain over
the whole overlap. The instrumental is written shifted, scaled, and cut or padded to the mix's length, at the mix's
sample rate and channel count, so that it lines up with every time in the pipeline. Printed for the log: the offset,
the gain, and how far subtracting it lowers the mix where the mix is quietest relative to it (the parts with no
voice): -20 dB or better means a usable match; near 0 dB means it is not the same recording.
"""
import sys

import librosa
import numpy as np
import soundfile as sf
from scipy.signal import fftconvolve

mix, sr = sf.read(sys.argv[1], dtype="float64", always_2d=True)
ins, isr = sf.read(sys.argv[2], dtype="float64", always_2d=True)
if isr != sr:
    ins = librosa.resample(ins.T, orig_sr=isr, target_sr=sr).T
if ins.shape[1] != mix.shape[1]:
    ins = np.repeat(ins.mean(1, keepdims=True), mix.shape[1], axis=1)
a, b = mix[:sr * 60].mean(1), ins[:sr * 60].mean(1)
lag = int(np.argmax(fftconvolve(a, b[::-1], mode="full"))) - (len(b) - 1)   # mix[t] ~ ins[t - lag]
out = np.zeros_like(mix)
src0, dst0 = max(-lag, 0), max(lag, 0)
n = min(len(ins) - src0, len(mix) - dst0)
out[dst0:dst0 + n] = ins[src0:src0 + n]
gain = float((mix * out).sum() / max((out * out).sum(), 1e-12))
out *= gain
# how well it cancels: per 2 s window, residual against mix; report the best tenth (the instrumental-only stretches)
win = 2 * sr
r = [10 * np.log10(((mix[i:i + win] - out[i:i + win]) ** 2).mean() + 1e-12) - 10 * np.log10((mix[i:i + win] ** 2).mean() + 1e-12)
     for i in range(0, len(mix) - win, win) if (mix[i:i + win] ** 2).mean() > 1e-6]
cancel = float(np.percentile(r, 10)) if r else 0.0
sf.write(sys.argv[3], out.astype(np.float32), sr, subtype="PCM_16")
print(f"official instrumental: offset {lag / sr * 1000:+.1f} ms, gain {gain:.3f}, cancels the mix by {cancel:.1f} dB "
      f"where it plays alone{'' if cancel < -15 else '  WARNING: weak match, is it the same recording?'}")
