"""Audio evidence for transcribed notes: does a stem contain energy at a note's pitch?

Stem(wav) computes a semitone-resolution constant-Q spectrogram once.
  .supported(start, end, pitch)  the fundamental or its octave is within 20 dB of the strongest
                                 bin in the 250 ms after the onset (the octave covers bass notes
                                 whose fundamental is weak)
  .rise(start, pitch)            where the energy at the pitch rises most around an onset (offset, dB)
  .score(notes)                  precision (share of supported notes) and recall (share of strong
                                 spectral peaks explained by a sounding note or one of its harmonics)
The numbers compare transcriptions of the same stem; their absolute level depends on the thresholds.
"""
import librosa
import numpy as np

HOP, LO, NP = 256, 24, 84


class Stem:
    def __init__(self, wav):
        y, sr = librosa.load(str(wav), sr=22050, mono=True)
        C = np.abs(librosa.cqt(y, sr=sr, hop_length=HOP, fmin=librosa.midi_to_hz(LO), n_bins=NP * 3, bins_per_octave=36))
        C = np.maximum.reduce([C[0::3], C[1::3], C[2::3]])      # one row per semitone, LO..LO+NP-1
        self.dB = 20 * np.log10(C + 1e-9)
        self.top = self.dB.max(0)
        self.t = np.arange(C.shape[1]) * HOP / sr
        self.silent = self.top.max() < -40

    def supported(self, start, end, pitch):
        if not LO <= pitch < LO + NP:
            return True                                           # outside the analysed range: no opinion
        a = int(np.searchsorted(self.t, start))
        b = min(max(a + 2, int(np.searchsorted(self.t, min(end, start + 0.25)))), self.dB.shape[1])
        if b <= a:
            return False
        rows = [pitch - LO] + ([pitch - LO + 12] if pitch - LO + 12 < NP else [])
        return max(np.median(self.dB[r, a:b] - self.top[a:b]) for r in rows) > -20

    def rise(self, start, pitch, span=0.06):
        """Where the energy at a note's pitch rises most, 100 ms before to 250 ms after the given onset:
        (seconds after the onset, rise in dB over 2 * span), or None outside the analysed range."""
        r, k = pitch - LO, max(1, int(round(span / (self.t[1] - self.t[0]))))
        if not 0 <= r < NP:
            return None
        a, b = np.searchsorted(self.t, [start - 0.10, start + 0.25])
        a, b = max(a, k), min(b, self.dB.shape[1] - k)
        if b - a < 4:
            return None
        d = self.dB[r, a + k:b + k] - self.dB[r, a - k:b - k]
        i = int(np.argmax(d))
        return float(self.t[a + i] - start), float(d[i])

    def score(self, notes):
        """notes: [(start, end, pitch)] -> (precision, recall)."""
        notes = [n for n in notes if LO <= n[2] < LO + NP]
        dB, top = self.dB, self.top
        peak = np.zeros_like(dB, bool)
        peak[1:-1] = (dB[1:-1] >= dB[:-2]) & (dB[1:-1] >= dB[2:]) & (dB[1:-1] > top - 12)
        peak &= top > top.max() - 40
        roll = np.zeros_like(dB, bool)
        for s, e, p in notes:
            a, z = np.searchsorted(self.t, [s, e + 0.05])
            roll[p - LO, a:max(z, a + 1)] = True
        expl = roll.copy()
        for up in (12, 19, 24):
            expl[up:] |= roll[:-up]
        prec = sum(self.supported(*n) for n in notes) / max(1, len(notes))
        return prec, (peak & expl).sum() / max(1, peak.sum())
