# -*- coding: utf-8 -*-
"""efebot sarki motoru - sentez + ses isleme"""
import numpy as np, os, soundfile as sf

SR = 44100
rng = np.random.default_rng(1907)

try:
    from scipy.signal import butter, sosfilt, lfilter
    HAVE_SCIPY = True
except Exception:
    HAVE_SCIPY = False


# ---------------------------------------------------------------- onbellek
_CACHE = {}


def memo(fn):
    """ayni parametreyle uretilen sesi tekrar sentezleme"""
    name = fn.__name__

    def sar(*a, **kw):
        def sabit(x):
            if isinstance(x, float):
                return round(x, 4)
            if isinstance(x, (list, tuple)):
                return tuple(x)
            return x

        try:
            key = (name,
                   tuple(sabit(x) for x in a),
                   tuple(sorted((k, sabit(v)) for k, v in kw.items())))
            y = _CACHE.get(key)
        except TypeError:
            return fn(*a, **kw)          # dizi gibi hash'lenemez parametre
        if y is None:
            y = fn(*a, **kw)
            if len(_CACHE) < 6000:
                _CACHE[key] = y
        return y

    sar.__name__ = name
    sar.taze = fn
    return sar


# ---------------------------------------------------------------- filtreler
def _fftfilt(x, lo=None, hi=None, order=4):
    n = len(x)
    if n == 0:
        return x
    X = np.fft.rfft(x)
    f = np.fft.rfftfreq(n, 1 / SR)
    H = np.ones_like(f)
    if hi:
        H *= 1 / np.sqrt(1 + (f / max(hi, 1)) ** (2 * order))
    if lo:
        H *= 1 / np.sqrt(1 + (max(lo, 1) / np.maximum(f, 1e-6)) ** (2 * order))
    return np.fft.irfft(X * H, n)


def lp(x, fc, order=4):
    fc = min(fc, SR / 2 * 0.98)
    if HAVE_SCIPY and len(x) > 3 * order * 4:
        return sosfilt(butter(order, fc / (SR / 2), "low", output="sos"), x)
    return _fftfilt(x, hi=fc, order=order)


def hp(x, fc, order=4):
    fc = max(min(fc, SR / 2 * 0.98), 5)
    if HAVE_SCIPY and len(x) > 3 * order * 4:
        return sosfilt(butter(order, fc / (SR / 2), "high", output="sos"), x)
    return _fftfilt(x, lo=fc, order=order)


def bp(x, f1, f2, order=2):
    f1 = max(f1, 20)
    f2 = min(f2, SR / 2 * 0.98)
    if f2 <= f1:
        f2 = f1 * 1.2
    if HAVE_SCIPY and len(x) > 3 * order * 4:
        return sosfilt(butter(order, [f1 / (SR / 2), f2 / (SR / 2)], "band", output="sos"), x)
    return _fftfilt(x, lo=f1, hi=f2, order=order)


def peakeq(x, fc, gain_db, q=1.0):
    """basit tepe EQ - bandi cikar, kazancla geri ekle"""
    w = 2 ** (1 / (2 * max(q, 0.1)))
    b = bp(x, fc / w, fc * w, 2)
    return x + b * (10 ** (gain_db / 20) - 1)


def sweep_lp(x, f_start, f_end, curve=2.0, blocks=192):
    """blok blok degisen alcak geciren - build-up suzgeci"""
    n = len(x)
    if n < 512:
        return x
    out = np.zeros(n)
    bs = max(512, n // blocks)
    pos = 0
    while pos < n:
        ln = min(bs, n - pos)
        p = (pos / max(n - 1, 1)) ** curve
        fc = f_start * (f_end / f_start) ** p
        pad = min(2048, pos)
        chunk = x[pos - pad : pos + ln]
        out[pos : pos + ln] = lp(chunk, fc, 4)[pad : pad + ln]
        pos += ln
    return out


# ---------------------------------------------------------------- yardimci
def env_ad(n, a, d, curve=2.5):
    """atak-decay zarfi (saniye)"""
    n = int(n)
    a_n = max(int(a * SR), 1)
    e = np.zeros(n)
    aa = min(a_n, n)
    e[:aa] = np.linspace(0, 1, aa) ** 0.6
    if n > aa:
        dd = n - aa
        e[aa:] = np.exp(-curve * (np.arange(dd) / SR) / max(d, 1e-4))
    return e


def env_adsr(n, a, d, s, r):
    n = int(n)
    a = int(a * SR)
    d = int(d * SR)
    r = int(r * SR)
    e = np.zeros(n)
    i = 0
    aa = min(a, n)
    if aa > 0:
        e[:aa] = np.linspace(0, 1, aa)
    i = aa
    dd = min(d, n - i)
    if dd > 0:
        e[i : i + dd] = np.linspace(1, s, dd)
        i += dd
    rr = min(r, n - i)
    hold = n - i - rr
    if hold > 0:
        e[i : i + hold] = s
        i += hold
    if rr > 0:
        e[i : i + rr] = np.linspace(s, 0, rr)
    return e


def mtof(m):
    return 440.0 * 2 ** ((m - 69) / 12)


def _phase(f, n, phase=0.0):
    if np.isscalar(f):
        return 2 * np.pi * f * np.arange(n) / SR + phase
    return 2 * np.pi * np.cumsum(f) / SR + phase


@memo
def saw(f, n, phase=0.0):
    n = int(n)
    ph = _phase(f, n, phase)
    f0 = f if np.isscalar(f) else float(np.mean(f))
    harm = int(max(min(18, (SR / 2.2) / max(f0, 20)), 1))
    y = np.zeros(n)
    for k in range(1, harm + 1):
        y += np.sin(ph * k) / k
    return y * 0.55


@memo
def sqr(f, n, phase=0.0):
    n = int(n)
    ph = _phase(f, n, phase)
    f0 = f if np.isscalar(f) else float(np.mean(f))
    harm = int(max(min(15, (SR / 2.2) / max(f0, 20)), 1))
    y = np.zeros(n)
    for k in range(1, harm + 1, 2):
        y += np.sin(ph * k) / k
    return y * 0.7


def sine(f, n, phase=0.0):
    return np.sin(_phase(f, int(n), phase))


def sat(x, drive=2.0):
    return np.tanh(x * drive) / np.tanh(drive)


def noise(n):
    return rng.standard_normal(int(n))


# ---------------------------------------------------------------- reverb / delay
@memo
def make_ir(dur=1.8, decay=5.0, pre=0.012, bright=4500):
    n = int(dur * SR)
    t = np.arange(n) / SR
    ir = noise(n) * np.exp(-decay * t)
    ir = lp(ir, bright, 2)
    p = int(pre * SR)
    ir[:p] = 0
    ir /= np.sqrt(np.sum(ir ** 2)) + 1e-9
    return ir


def convolve(x, ir):
    n = len(x) + len(ir) - 1
    N = 1 << (n - 1).bit_length()
    y = np.fft.irfft(np.fft.rfft(x, N) * np.fft.rfft(ir, N), N)
    return y[: len(x)]


_IR = {}


def reverb(x, amount=0.25, dur=1.8, decay=5.0, bright=4500):
    k = (round(dur, 2), round(decay, 2), bright)
    if k not in _IR:
        _IR[k] = make_ir(dur, decay, bright=bright)
    return x * (1 - amount * 0.3) + convolve(x, _IR[k]) * amount


def delay(x, time_s, fb=0.35, mix=0.3, n_rep=6, damp=6000):
    d = int(time_s * SR)
    out = np.zeros(len(x) + d * n_rep)
    out[: len(x)] += x
    sig = x.copy()
    for i in range(1, n_rep + 1):
        sig = lp(sig, damp, 2)
        out[d * i : d * i + len(sig)] += sig * (fb ** i) * mix * 3
    return out[: len(x)]


# ---------------------------------------------------------------- davul
@memo
def kick(dur=0.55, f0=115, f1=47, punch=1.0):
    n = int(dur * SR)
    t = np.arange(n) / SR
    fenv = f1 + (f0 - f1) * np.exp(-t * 42)
    body = sine(fenv, n) * env_ad(n, 0.0008, 0.30, 3.2)
    sb = sine(f1 * 0.98, n) * env_ad(n, 0.003, 0.42, 2.6) * 0.55
    cn = int(0.012 * SR)
    clk = hp(noise(cn), 1800) * np.linspace(1, 0, cn) ** 2
    y = body + sb
    y[:cn] += clk * 0.35 * punch
    y = sat(y * 1.25, 1.9)
    return lp(y, 7000) * 0.95


@memo
def snare(dur=0.36, tone=190, bright=1.0):
    n = int(dur * SR)
    nz = noise(n)
    body = (sine(tone, n) + sine(tone * 1.58, n) * 0.6) * env_ad(n, 0.001, 0.09, 4.0)
    hi = hp(nz, 900) * env_ad(n, 0.0009, 0.13, 3.4)
    mid = bp(nz, 300, 1200) * env_ad(n, 0.001, 0.075, 4.5)
    y = body * 0.55 + hi * 0.85 * bright + mid * 0.5
    return sat(y * 1.1, 1.5) * 0.9


@memo
def clap(dur=0.40):
    n = int(dur * SR)
    y = np.zeros(n)
    for i, off in enumerate([0.0, 0.011, 0.021, 0.030]):
        s = int(off * SR)
        ln = n - s
        if ln <= 0:
            continue
        y[s:] += bp(noise(ln), 900, 4200) * env_ad(ln, 0.0006, 0.022, 5) * (1.0 - i * 0.12)
    y += bp(noise(n), 700, 3000) * env_ad(n, 0.030, 0.16, 3.2) * 0.45
    return y * 0.85


@memo
def hat(dur=0.055, open_=False, bright=9000):
    n = int(dur * SR)
    nz = noise(n)
    d = dur * 0.55 if open_ else dur * 0.30
    y = hp(nz, bright) * env_ad(n, 0.0004, d, 2.0 if open_ else 3.5)
    y += bp(nz, 6000, 11000) * env_ad(n, 0.0004, dur * 0.25, 5) * 0.4
    return y * 0.55


@memo
def crash(dur=2.4):
    n = int(dur * SR)
    y = hp(noise(n), 2500) * env_ad(n, 0.002, 1.4, 2.2)
    y += bp(noise(n), 4000, 12000) * env_ad(n, 0.001, 0.9, 2.6) * 0.6
    return y * 0.5


@memo
def rev_crash(dur=1.9):
    return crash(dur)[::-1] * 0.9


@memo
def rim(dur=0.10):
    n = int(dur * SR)
    y = (sine(1650, n) + sine(2400, n) * 0.5) * env_ad(n, 0.0004, 0.02, 6)
    y += hp(noise(n), 3000) * env_ad(n, 0.0004, 0.012, 8) * 0.5
    return y * 0.7


@memo
def cowbell(midi, dur=0.22, decay=None):
    f = mtof(midi)
    n = int(dur * SR)
    y = sqr(f, n) + sqr(f * 1.4983, n) * 0.8
    y = bp(y, f * 0.8, min(f * 6, 16000), 2)
    y *= env_ad(n, 0.0009, decay or dur * 0.5, 3.4)
    return sat(y * 0.8, 1.4) * 0.6


# ---------------------------------------------------------------- bas / synth
@memo
def bass808(midi, dur, glide_from=None, drive=2.6, decay=None):
    n = int(dur * SR)
    t = np.arange(n) / SR
    f = mtof(midi)
    if glide_from is not None:
        g = np.exp(-t / 0.055)
        freq = f * (1 - g) + mtof(glide_from) * g
    else:
        freq = np.full(n, f)
    freq = freq * (1 + 0.35 * np.exp(-t * 55))
    y = sine(freq, n)
    y *= env_ad(n, 0.004, decay or dur * 0.75, 2.0)
    y = sat(y * 1.4, drive)
    y = hp(y, 28, 2)
    y += sine(freq * 2, n) * env_ad(n, 0.002, 0.05, 5) * 0.12
    return y * 0.9


@memo
def lead(midi, dur, det=0.14, cut=3200, res_boost=6, kind="saw"):
    n = int(dur * SR)
    f = mtof(midi)
    osc = saw if kind == "saw" else sqr
    y = (
        osc(f, n)
        + osc(f * (1 + det / 100), n) * 0.8
        + osc(f * (1 - det / 100), n) * 0.8
        + osc(f * 0.5, n) * 0.35
    )
    y = y * env_adsr(n, 0.006, 0.10, 0.72, 0.05)
    y = lp(y, cut, 3)
    y = peakeq(y, cut * 0.9, res_boost, 1.6)
    return sat(y * 0.5, 1.6) * 0.42


@memo
def pluck(midi, dur, cut=2600):
    n = int(dur * SR)
    f = mtof(midi)
    y = (saw(f, n) + saw(f * 1.005, n) * 0.7) * env_ad(n, 0.002, 0.16, 3.0)
    return lp(y, cut, 3) * 0.35


@memo
def pad(midis, dur, cut=1800, det=0.2):
    n = int(dur * SR)
    y = np.zeros(n)
    for m in midis:
        f = mtof(m)
        y += saw(f, n) * 0.5 + saw(f * (1 + det / 100), n) * 0.4 + saw(f * (1 - det / 100), n) * 0.4
        y += sine(f * 2, n) * 0.15
    y *= env_adsr(n, 0.35, 0.4, 0.8, 0.55) / max(len(midis), 1)
    return lp(y, cut, 3) * 0.42


@memo
def bell(midi, dur=1.6):
    n = int(dur * SR)
    f = mtof(midi)
    y = np.zeros(n)
    for k, a in [(1, 1.0), (2.01, 0.5), (3.02, 0.3), (4.9, 0.18), (6.8, 0.1)]:
        y += sine(f * k, n) * np.exp(-np.arange(n) / SR * (2.2 + k * 0.55)) * a
    return y * 0.3


# ---------------------------------------------------------------- efekt
@memo
def riser(dur, kind="noise", f_start=180, f_end=4200):
    n = int(dur * SR)
    t = np.arange(n) / SR
    p = t / max(t[-1], 1e-6)
    if kind == "noise":
        y = sweep_lp(noise(n), 400, 14000, curve=2.2)
        y = hp(y, 200)
        y *= p ** 2.2
    else:
        freq = f_start * (f_end / f_start) ** (p ** 1.6)
        y = saw(freq, n) * 0.4 * (p ** 1.8)
        y = lp(y, 9000)
    return y * 0.5


@memo
def downlifter(dur=1.6):
    n = int(dur * SR)
    t = np.arange(n) / SR
    p = t / max(t[-1], 1e-6)
    freq = 3000 * (60 / 3000) ** p
    y = saw(freq, n) * np.exp(-p * 2.2) * 0.35
    y += lp(noise(n), 3000) * np.exp(-p * 3) * 0.25
    return y * 0.7


@memo
def impact(dur=1.8):
    n = int(dur * SR)
    t = np.arange(n) / SR
    y = sine(58 * np.exp(-t * 4) + 32, n) * np.exp(-t * 2.6)
    y += lp(noise(n), 400) * np.exp(-t * 5) * 0.6
    cn = min(int(0.05 * SR), n)
    y[:cn] += hp(noise(cn), 2000) * np.linspace(1, 0, cn) ** 2 * 0.4
    return sat(y * 1.2, 2) * 0.8


def vinyl(n, level=0.012):
    n = int(n)
    y = hp(noise(n), 1400) * 0.35
    pops = np.zeros(n)
    for i in rng.integers(0, n, size=max(int(n / SR * 14), 1)):
        ln = min(int(0.004 * SR), n - i)
        if ln > 2:
            pops[i : i + ln] += rng.standard_normal(ln) * np.linspace(1, 0, ln) ** 2 * 3.0
    return lp(y + hp(pops, 900), 8000) * level


# ---------------------------------------------------------------- vokal islem
def pshift(x, semi):
    if abs(semi) < 1e-6 or len(x) < 4:
        return x
    r = 2 ** (semi / 12.0)
    n = max(int(len(x) / r), 2)
    idx = np.arange(n) * r
    i0 = np.minimum(idx.astype(int), len(x) - 2)
    f = idx - i0
    return x[i0] * (1 - f) + x[i0 + 1] * f


def stretch(x, ratio):
    """uzunluk degistirme (perde de degisir) - chop icin uygun"""
    n = max(int(len(x) * ratio), 2)
    idx = np.linspace(0, len(x) - 1, n)
    i0 = np.minimum(idx.astype(int), len(x) - 2)
    f = idx - i0
    return x[i0] * (1 - f) + x[i0 + 1] * f


def fit(x, n, fade=0.008):
    """slota kirp + kenar yumusat"""
    n = int(n)
    y = np.zeros(n)
    m = min(len(x), n)
    y[:m] = x[:m]
    fa = int(fade * SR)
    if fa * 2 < n and m > fa * 2:
        y[:fa] *= np.linspace(0, 1, fa)
        y[m - fa : m] *= np.linspace(1, 0, fa)
    return y


def gate(x, rate_hz, duty=0.5, smooth=0.004):
    n = len(x)
    t = np.arange(n) / SR
    g = ((t * rate_hz) % 1.0 < duty).astype(float)
    k = max(int(smooth * SR), 3)
    w = np.hanning(k)
    return x * np.convolve(g, w / w.sum(), "same")


def stutter(x, slot_n, reps, decay=1.0, shrink=1.0):
    """bir parcayi tekrar tekrar tetikle (build icin)"""
    out = []
    ln = float(slot_n)
    for i in range(reps):
        out.append(fit(x, max(int(ln), 128), 0.003) * (decay ** i))
        ln *= shrink
    return np.concatenate(out) if out else np.zeros(0)


def telephone(x):
    return bp(x, 500, 2600, 3) * 1.5


def bigvox(x, semi=0, rev=0.22, dly=None, drive=1.2, low=90, high=13000):
    y = pshift(x, semi) if semi else x.copy()
    y = hp(y, low, 2)
    y = lp(y, high, 3)
    y = sat(y * drive, 1.4)
    if dly:
        y = delay(y, dly, 0.3, 0.22, 5)
    if rev:
        y = reverb(y, rev, 1.5, 5.5, 5200)
    return y


# ---------------------------------------------------------------- mikser
class Mix:
    def __init__(self, dur_s, stems):
        self.n = int(dur_s * SR)
        self.s = {k: np.zeros((self.n, 2)) for k in stems}

    def add(self, stem, x, t, gain=1.0, pan=0.0):
        if x is None or len(x) == 0:
            return
        i = int(t * SR)
        if i >= self.n or i < 0:
            return
        m = min(len(x), self.n - i)
        seg = x[:m] * gain
        self.s[stem][i : i + m, 0] += seg * np.sqrt((1 - pan) / 2) * np.sqrt(2)
        self.s[stem][i : i + m, 1] += seg * np.sqrt((1 + pan) / 2) * np.sqrt(2)

    def add_st(self, stem, x, t, gain=1.0):
        """hazir stereo kaynak ekle"""
        if x is None or len(x) == 0:
            return
        i = int(t * SR)
        if i >= self.n or i < 0:
            return
        m = min(len(x), self.n - i)
        self.s[stem][i : i + m] += x[:m] * gain

    def get(self, stem):
        return self.s[stem]


def sidechain(x, times, depth=0.72, atk=0.004, rel=0.19):
    n = len(x)
    env = np.ones(n)
    a = max(int(atk * SR), 1)
    r = max(int(rel * SR), 1)
    shape = np.concatenate(
        [np.linspace(1, 1 - depth, a), 1 - depth * (1 - np.linspace(0, 1, r) ** 0.55)]
    )
    for t in times:
        i = int(t * SR)
        if i >= n or i < 0:
            continue
        m = min(len(shape), n - i)
        env[i : i + m] = np.minimum(env[i : i + m], shape[:m])
    return x * env[:, None] if x.ndim == 2 else x * env


def widen(x, ms=14):
    d = int(ms / 1000 * SR)
    y = x.copy()
    y[d:, 1] += x[:-d, 1] * 0.45
    y[d:, 0] -= x[:-d, 0] * 0.10
    return y


def _smooth(x, tau_s):
    """tek kutuplu ustel yumusatma"""
    tau = max(tau_s * SR, 1.0)
    a = float(np.exp(-1.0 / tau))
    if HAVE_SCIPY:
        return lfilter([1 - a], [1, -a], x)
    k = max(int(tau * 4), 2)
    w = np.exp(-np.arange(k) / tau)
    return np.convolve(x, w / w.sum(), "full")[: len(x)]


def comp(x, thr=0.32, ratio=3.6, atk=0.006, rel=0.13, makeup=1.25):
    mono = np.max(np.abs(x), axis=1) if x.ndim == 2 else np.abs(x)
    env = _smooth(mono, rel)
    g = np.ones(len(env))
    over = env > thr
    g[over] = (thr + (env[over] - thr) / ratio) / env[over]
    g = _smooth(g, atk)
    return (x * g[:, None] if x.ndim == 2 else x * g) * makeup


def limit(x, ceil=0.95, look=0.0025, rel=0.06):
    """gercek look-ahead tepe limiter - sadece gerektiginde kazanc dusurur"""
    peak = np.max(np.abs(x), axis=1) if x.ndim == 2 else np.abs(x)
    g = np.minimum(1.0, ceil / np.maximum(peak, 1e-9))
    k = int(look * SR) * 2 + 1
    try:
        from scipy.ndimage import minimum_filter1d
        g = minimum_filter1d(g, k)
    except Exception:
        pad = np.pad(g, k // 2, mode="edge")
        g = np.min(np.lib.stride_tricks.sliding_window_view(pad, k), axis=1)
    g = _smooth(g, rel)                      # yumusak birakma
    g = np.minimum(g, 1.0)
    y = x * g[:, None] if x.ndim == 2 else x * g
    return np.clip(y, -ceil, ceil)           # guvenlik


def gr_db(x, y):
    """iki sinyal arasi ortalama kazanc dusumu (dB)"""
    a = np.sqrt(np.mean(x ** 2)) + 1e-12
    b = np.sqrt(np.mean(y ** 2)) + 1e-12
    return 20 * np.log10(b / a)


def yaz(path, x, sr=SR):
    sf.write(path, np.asarray(x, dtype=np.float32), sr)


# ================================================================ MARS / GRUP
@memo
def tepinme(dur=0.55):
    """ayak tepinmesi - gevsek, odali, We-Will-Rock-You tini"""
    n = int(dur * SR)
    t = np.arange(n) / SR
    f = 42 + 55 * np.exp(-t * 30)
    y = sine(f, n) * env_ad(n, 0.002, 0.16, 3.0)
    y += lp(noise(n), 260) * env_ad(n, 0.001, 0.07, 4.5) * 0.75
    y += bp(noise(n), 300, 900) * env_ad(n, 0.0008, 0.03, 6) * 0.30
    return sat(y * 1.15, 1.7) * 0.85


def kalabalik_alkis(n_kisi=13, yayilma=0.055, dur=0.55):
    """kalabalik alkisi - zamanlamasi dagilmis cok el"""
    n = int((dur + yayilma) * SR)
    y = np.zeros((n, 2))
    for i in range(n_kisi):
        off = int(abs(rng.normal(0, yayilma / 2.2)) * SR)
        c = clap.taze(dur * (0.8 + 0.4 * rng.random()))
        c = bp(c, 650 + rng.random() * 450, 6500 + rng.random() * 3500, 2)
        p = (rng.random() - 0.5) * 1.7
        m = min(len(c), n - off)
        y[off:off + m, 0] += c[:m] * np.sqrt((1 - p) / 2) * 1.4
        y[off:off + m, 1] += c[:m] * np.sqrt((1 + p) / 2) * 1.4
    return y / np.sqrt(n_kisi) * 1.6


def kalabalik(n, seviye=1.0):
    """stadyum ugultusu - yavas dalgalanan bant sinirli gurultu + tezahurat"""
    n = int(n)
    y = bp(noise(n), 260, 2600, 2)
    t = np.arange(n) / SR
    mod = 1 + 0.45 * np.sin(2 * np.pi * 0.13 * t) + 0.30 * np.sin(2 * np.pi * 0.31 * t + 1.1)
    y *= mod
    for _ in range(max(int(n / SR * 1.6), 1)):          # ara ara bagirislar
        i = int(rng.random() * n)
        ln = min(int((0.25 + rng.random() * 0.5) * SR), n - i)
        if ln > 100:
            y[i:i + ln] += bp(noise(ln), 700, 3400, 2) * np.hanning(ln) * 1.5
    return y * 0.16 * seviye


@memo
def islik(dur=0.9, f=2150):
    """tribun islik"""
    n = int(dur * SR)
    t = np.arange(n) / SR
    vib = f * (1 + 0.012 * np.sin(2 * np.pi * 5.5 * t) + 0.05 * (1 - np.exp(-t * 6)))
    y = sine(vib, n) * env_adsr(n, 0.05, 0.1, 0.85, 0.18)
    y += bp(noise(n), f * 0.85, f * 1.2, 2) * env_adsr(n, 0.05, 0.1, 0.8, 0.18) * 0.22
    return y * 0.16


@memo
def brass(midi, dur, cut=3600, det=0.35, growl=1.0):
    """mars nefeslisi - anthem stab"""
    n = int(dur * SR)
    f = mtof(midi)
    t = np.arange(n) / SR
    vib = 1 + 0.004 * np.sin(2 * np.pi * 5.2 * t) * (1 - np.exp(-t * 8))
    y = np.zeros(n)
    for d, a in [(0.0, 1.0), (det, 0.75), (-det, 0.75), (det * 2.3, 0.4), (-det * 2.1, 0.4)]:
        y += saw(f * (1 + d / 100), n) * a
    y *= vib
    y += sqr(f, n) * 0.25
    e = env_adsr(n, 0.012, 0.09, 0.80, 0.07)
    y *= e
    fenv = cut * (0.45 + 0.55 * np.exp(-t * 9))
    y = lp(y, cut * 0.5, 2) * 0.5 + bp(y, 380, cut, 2) * 1.0
    y = peakeq(y, 1250, 5.0, 0.9)                    # nefesli formanti
    y = sat(y * 0.75 * growl, 1.8)
    return hp(y, 190, 2) * 0.32


@memo
def orkestra_vurus(midi_list, dur=1.4):
    """orkestra hit - nakarat girisleri icin"""
    n = int(dur * SR)
    y = np.zeros(n)
    for m in (midi_list if isinstance(midi_list, (list, tuple)) else [midi_list]):
        f = mtof(m)
        for d, a in [(0.0, 1.0), (0.3, 0.6), (-0.3, 0.6)]:
            y += saw(f * (1 + d / 100), n) * a
        y += sine(f * 0.5, n) * 0.5
    y *= env_ad(n, 0.004, 0.20, 2.6)
    y += lp(noise(n), 1400) * env_ad(n, 0.002, 0.09, 4) * 0.5
    y = bp(y, 120, 6500, 2)
    return sat(y * 0.5, 2.0) * 0.42


@memo
def davul_mars(dur=0.5, tone=150):
    """mars trampeti - kalin, odali"""
    n = int(dur * SR)
    nz = noise(n)
    y = (sine(tone, n) + sine(tone * 1.5, n) * 0.5) * env_ad(n, 0.001, 0.10, 3.6)
    y += bp(nz, 250, 3800, 2) * env_ad(n, 0.001, 0.14, 3.0) * 0.9
    return sat(y * 1.05, 1.5) * 0.8


def shelf_hi(x, fc, gain_db, order=2):
    """yuksek raf - hava"""
    return x + hp(x, fc, order) * (10 ** (gain_db / 20) - 1)


def shelf_lo(x, fc, gain_db, order=2):
    return x + lp(x, fc, order) * (10 ** (gain_db / 20) - 1)


@memo
def tef(dur=0.10, acik=False):
    """tef / shaker - tizde surukleyici"""
    n = int(dur * SR)
    nz = noise(n)
    y = hp(nz, 5500, 3) * env_ad(n, 0.0006, dur * (0.55 if acik else 0.22), 3.0)
    y += bp(nz, 8000, 15000, 2) * env_ad(n, 0.0005, dur * (0.5 if acik else 0.2), 3.6) * 0.9
    return y * 0.42
