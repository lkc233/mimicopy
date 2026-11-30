"""A room for the rendered instruments (numpy only): every instrument gets its seat on the stage, and the stereo
impulse response from that seat to a pair of main microphones is computed.

  * a shoebox hall with the stage at one end. Hall() is a concert hall (24 x 44 x 17 m); Hall.chamber() a recital
    hall for chamber music (13 x 22 x 9 m, reverberation about 1.3 s)
  * main microphones: an ORTF pair of cardioids (110 degrees, 17 cm apart) in front of the stage
  * direct sound + early reflections: image sources (up to 4th order, within 180 ms). Every image source is at a
    different distance from the two microphones, so left and right differ in level and in time; an instrument
    further back has a weaker direct sound and more reflections: that is "depth"
  * late reverberation: one diffuse tail shared by all instruments, with a reverberation time per octave band,
    levelled by the critical distance (direct sound falls with distance, the reverberant sound does not)
"""
import numpy as np

C = 343.0


class Hall:
    def __init__(self, sr=48000, W=24.0, L=44.0, H=17.0, stage_front=11.0, mic_off=2.0, mic_h=3.2,
                 crit_dist=12.0, seed=11, half_width=8.0, rt_scale=1.0, near=5.0):
        self.sr, self.W, self.L, self.H = sr, W, L, H
        self.stage_front = stage_front

        alpha = dict(x0=.22, x1=.22, y0=.16, y1=.50, z0=.55, z1=.24)
        self.beta = {k: np.sqrt(1 - a) for k, a in alpha.items()}
        c = np.array([W / 2, stage_front + mic_off, mic_h])
        ang, tilt = np.deg2rad(55), -0.28
        self.caps = []
        for sgn in (-1, +1):
            axis = np.array([sgn * np.sin(ang), -np.cos(ang), tilt]); axis /= np.linalg.norm(axis)
            self.caps.append((c + np.array([sgn * 0.085, 0, 0]), axis))
        self.crit_dist = crit_dist
        self.half_width, self.rt_scale = half_width, rt_scale
        self.seed = seed
        self.keep_delay = 0.3
        self.near = near           # must be less than the nearest seat's distance, or the nearer microphone loses its direct sound

    @classmethod
    def chamber(cls, sr=48000):
        """a recital hall: the players sit within 3 m of the centre, the microphones 1.5 m in front of them"""
        return cls(sr, W=13.0, L=22.0, H=9.0, stage_front=6.0, mic_off=1.5, mic_h=2.6, crit_dist=6.5,
                   half_width=3.0, rt_scale=0.6, near=0.5)

    def seat(self, lr, depth, h=1.2):
        return np.array([self.W / 2 + lr * self.half_width, self.stage_front - depth, h])

    def early(self, src, tmax=0.18, order=4):
        sr = self.sr
        n = int((tmax + 0.03) * sr)
        direct, refl = np.zeros((n, 2)), np.zeros((n, 2))
        d_dir = np.mean([np.linalg.norm(src - cp) for cp, _ in self.caps])
        t_ref = d_dir / C - self.keep_delay * max(0.0, d_dir - self.near) / C
        dims = (self.W, self.L, self.H)
        names = (('x0', 'x1'), ('y0', 'y1'), ('z0', 'z1'))
        rng = range(-order, order + 1)
        for mx in rng:
            for my in rng:
                for mz in rng:
                    o = abs(mx) + abs(my) + abs(mz)
                    if o > order: continue
                    img, g = np.empty(3), 1.0
                    for ax, m in enumerate((mx, my, mz)):
                        D = dims[ax]
                        img[ax] = m * D + (src[ax] if m % 2 == 0 else D - src[ax])
                        hi = (abs(m) + (1 if m > 0 else 0)) // 2
                        lo = (abs(m) + (1 if m < 0 else 0)) // 2
                        g *= self.beta[names[ax][0]] ** lo * self.beta[names[ax][1]] ** hi
                    g *= 0.92 ** o
                    for ch, (cp, axis) in enumerate(self.caps):
                        v = img - cp; d = np.linalg.norm(v)
                        t = d / C - t_ref
                        if t < 0 or t > tmax: continue
                        a = g * (0.5 + 0.5 * float(axis @ v) / d) / d
                        k = t * sr; i = int(k); f = k - i
                        buf = direct if o == 0 else refl
                        buf[i, ch] += a * (1 - f); buf[i + 1, ch] += a * f
        kern = np.array([1, 4, 6, 4, 1]) / 16.0
        refl = np.stack([np.convolve(refl[:, c], kern, mode='same') for c in range(2)], axis=1)
        return (direct + refl).astype(np.float32), d_dir

    def tail(self, length=None, t_on=0.025, t_full=0.12):
        sr = self.sr
        n = int((length or 1.2 + 2.2 * self.rt_scale) * sr)
        rng = np.random.default_rng(self.seed)
        t = np.arange(n) / sr
        fc = np.array([63, 125, 250, 500, 1000, 2000, 4000, 8000, 16000.0])
        rt = np.array([2.60, 2.50, 2.40, 2.30, 2.20, 1.90, 1.50, 1.10, 0.70]) * self.rt_scale
        f = np.fft.rfftfreq(n, 1 / sr)
        lf = np.log2(np.maximum(f, 1.0))
        out = np.zeros((n, 2))
        for ch in range(2):
            N = np.fft.rfft(rng.standard_normal(n))
            for b, (c, r) in enumerate(zip(fc, rt)):
                x = lf - np.log2(c)
                m = np.where(np.abs(x) < 1, np.cos(np.pi * x / 2) ** 2, 0.0)
                if b == 0: m = np.where(x < 0, 1.0, m)
                if b == len(fc) - 1: m = np.where(x > 0, 1.0, m)
                out[:, ch] += np.fft.irfft(N * m, n) * np.exp(-6.91 * t / r)
        fade = np.clip((t - t_on) / (t_full - t_on), 0, 1)
        out *= (0.5 - 0.5 * np.cos(np.pi * fade))[:, None]
        out /= np.sqrt((out ** 2).sum(axis=0, keepdims=True))
        return (out / self.crit_dist).astype(np.float32)

    def rt60(self, ir):
        e = np.cumsum((ir.astype(np.float64) ** 2).sum(axis=1)[::-1])[::-1]
        d = 10 * np.log10(e / e[0] + 1e-30)
        i5, i25 = np.argmax(d <= -5), np.argmax(d <= -25)
        return 3.0 * (i25 - i5) / self.sr


def fftconv(x, h, block=1 << 17):
    m = len(h)
    nfft = 1 << int(np.ceil(np.log2(block + m - 1)))
    Hf = np.fft.rfft(h.astype(np.float64), nfft)
    out = np.zeros(len(x) + m - 1, dtype=np.float32)
    for i in range(0, len(x), block):
        seg = x[i:i + block]
        if not seg.any(): continue
        y = np.fft.irfft(np.fft.rfft(seg.astype(np.float64), nfft) * Hf, nfft)
        Ln = len(seg) + m - 1
        out[i:i + Ln] += y[:Ln].astype(np.float32)
    return out


if __name__ == '__main__':
    h = Hall()
    tail = h.tail()
    print('seat                 dist(m)  direct L/R (dB)   ITD(ms)   early energy vs direct (dB)   D/R incl. tail (dB)')
    for name, lr, depth in (('violins I', -0.55, 2.5), ('cellos', 0.5, 2.8), ('flutes', -0.12, 6.0), ('horns', -0.45, 8.2), ('trombones', 0.42, 8.8), ('timpani', 0.0, 10.0)):
        ir, d = h.early(h.seat(lr, depth))
        pk = [int(np.argmax(np.abs(ir[:, c]))) for c in range(2)]
        dl = [20 * np.log10(abs(ir[pk[c], c]) + abs(ir[pk[c] + 1, c]) + 1e-12) for c in range(2)]
        e_dir = sum(float((ir[pk[c] - 3:pk[c] + 4, c].astype(np.float64) ** 2).sum()) for c in range(2))
        e_all = float((ir.astype(np.float64) ** 2).sum()); e_tail = float((tail.astype(np.float64) ** 2).sum())
        print('%-18s %7.1f   %6.1f / %6.1f   %+7.2f   %10.1f   %22.1f' % (name, d, dl[0], dl[1], (pk[1] - pk[0]) / 48.0,
              10 * np.log10(max(e_all - e_dir, 1e-12) / e_dir), 10 * np.log10(e_dir / (e_all - e_dir + e_tail))))
    ir, _ = h.early(h.seat(0, 5))
    full = np.zeros((len(tail), 2)); full[:len(ir)] += ir; full += tail
    print('RT60 of the combined response: %.2f s' % h.rt60(full))
