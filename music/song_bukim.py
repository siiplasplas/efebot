# -*- coding: utf-8 -*-
"""EFEBOT - "BU KIM?"  /  aranjman"""
import sys, os, json, glob
import numpy as np, soundfile as sf

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import engine as M

SR = M.SR
rng = np.random.default_rng(4242)

BPM = 145.0
SPB = 60.0 / BPM
BAR = 4 * SPB
S16 = SPB / 4.0


def T(bar, s16=0.0):
    return bar * BAR + s16 * S16


# ---------------------------------------------------------------- vokal bankasi
HERE = os.path.dirname(os.path.abspath(__file__))
WAVS, F0 = {}, {}
for p in sorted(glob.glob(os.path.join(HERE, "wav", "*.wav"))):
    k = os.path.splitext(os.path.basename(p))[0]
    x, _ = sf.read(p)
    WAVS[k] = np.asarray(x, dtype=np.float64)
for d in json.load(open(os.path.join(HERE, "info.json"), encoding="utf-8")):
    F0[d["key"]] = d["midi"]

KULLANIM = {k: 0 for k in WAVS}


def _bul(alias):
    a = alias.lower()
    for k in WAVS:
        if k.lower().startswith(a):
            return k
    for k in WAVS:
        if a in k.lower():
            return k
    raise KeyError(alias + " -> " + ", ".join(WAVS))


def V(alias):
    k = _bul(alias)
    KULLANIM[k] += 1
    return WAVS[k].copy()


def P(alias):
    """klibin tespit edilen perdesi (midi)"""
    return F0[_bul(alias)]


def tune(alias, midi):
    """klibi istenen notaya perdele"""
    src = P(alias)
    if src <= 0:
        return V(alias)
    return M.pshift(V(alias), midi - src)


# ---------------------------------------------------------------- muzik plani
BARS = 96
SURE = BARS * BAR + 4.0
mix = M.Mix(SURE, ["dr", "ba", "mu", "vo", "fx"])
KICKS = []

# akorlar / kokler
FM, DB, EB, AB, CM = "Fm", "Db", "Eb", "Ab", "Cm"
KOK = {FM: 29, DB: 25, EB: 27, AB: 32, CM: 24}          # 808 bolgesi
AKOR = {FM: [53, 56, 60], DB: [49, 53, 56], EB: [51, 55, 58],
        AB: [56, 60, 63], CM: [48, 51, 55]}

DIZI = [53, 55, 56, 58, 60, 61, 63, 65, 67, 68, 70, 72, 73, 75, 77]   # F minor

def prog(bar):
    """her bar icin akor"""
    if bar < 12:   return [FM, FM, FM, FM, DB, DB, EB, EB, FM, FM, EB, EB][bar]
    if bar < 16:   return [FM, FM, DB, EB][bar - 12]
    if bar < 32:   return [FM, FM, DB, EB][(bar - 16) % 4]
    if bar < 40:   return [FM, FM, DB, CM][(bar - 32) % 4]
    if bar < 44:   return [FM, FM, DB, EB][(bar - 40) % 4]
    if bar < 60:   return [FM, FM, DB, EB][(bar - 44) % 4]
    if bar < 68:   return [DB, DB, EB, EB, FM, FM, EB, EB][bar - 60]
    if bar < 72:   return [DB, DB, EB, EB][bar - 68]
    if bar < 88:   return [FM, DB, AB, EB][(bar - 72) % 4]
    return [FM, FM, DB, EB, FM, FM, EB, FM][bar - 88]


# ---------------------------------------------------------------- davullar
KP = {
    "a": [0, 7, 10],
    "b": [0, 6, 10],
    "c": [0, 7, 10, 14],
    "d": [0, 3, 8, 11],
    "e": [0, 7, 10, 12, 14],
}

def davul(bar0, n, seviye=1.0, hat_mod=1, kick=True, trap=True,
          clap_on=True, roll_son=True, kickset=("a", "b", "a", "c"), openhat=True):
    for i in range(n):
        b = bar0 + i
        t0 = T(b)
        if kick:
            for s in KP[kickset[i % len(kickset)]]:
                tt = t0 + s * S16
                KICKS.append(tt)
                mix.add("dr", M.kick(0.5, 118, 47), tt,
                        (0.95 if s == 0 else 0.72) * seviye)
        if clap_on:
            mix.add("dr", M.snare(0.34, 195), t0 + 8 * S16, 0.62 * seviye)
            mix.add("dr", M.clap(0.42), t0 + 8 * S16, 0.72 * seviye)
            if i % 4 == 3 and roll_son:
                mix.add("dr", M.snare(0.26, 210), t0 + 14 * S16, 0.42 * seviye)
        if trap:
            for s in range(16):
                if hat_mod == 2 and s % 2:
                    continue
                if hat_mod == 4 and s % 4:
                    continue
                acc = 1.0 if s % 4 == 0 else (0.72 if s % 2 == 0 else 0.55)
                acc *= 0.85 + 0.3 * rng.random()
                mix.add("dr", M.hat(0.05), t0 + s * S16, 0.34 * acc * seviye,
                        pan=(-0.28 if s % 2 else 0.28))
            if openhat and i % 2 == 1:
                mix.add("dr", M.hat(0.22, True, 7500), t0 + 6 * S16, 0.26 * seviye, pan=0.2)
            # roll
            if i % 4 == 3 and roll_son:
                for j in range(6):
                    mix.add("dr", M.hat(0.04), t0 + 13 * S16 + j * S16 / 2,
                            0.30 * seviye * (0.6 + j * 0.08), pan=(j % 2 - 0.5) * 0.5)
            if i % 8 == 5:
                for j in range(3):
                    mix.add("dr", M.hat(0.04), t0 + 10 * S16 + j * S16 / 3, 0.26 * seviye)
        if i % 8 == 0:
            mix.add("dr", M.rim(), t0 + 6 * S16, 0.20 * seviye, pan=-0.4)


def bas(bar0, n, seviye=1.0, sekiz=True, slide=True):
    onceki = None
    for i in range(n):
        b = bar0 + i
        k = KOK[prog(b)]
        t0 = T(b)
        mix.add("ba", M.bass808(k, 2.6 * SPB, onceki if slide else None, 2.8), t0, 0.85 * seviye)
        onceki = k
        if sekiz:
            k2 = k + 12 if i % 4 == 3 else k
            mix.add("ba", M.bass808(k2, 1.3 * SPB, k, 2.6), t0 + 10 * S16, 0.62 * seviye)
            onceki = k2


# ---------------------------------------------------------------- riffler
RIFF = [(0, 2, 65), (2, 2, 65), (4, 2, 68), (6, 2, 65),
        (8, 3, 72), (11, 2, 70), (13, 3, 68),
        (16, 2, 65), (18, 2, 65), (20, 2, 73), (22, 2, 72),
        (24, 3, 70), (27, 2, 68), (29, 3, 65)]

RIFF2 = [(0, 3, 65), (3, 2, 68), (6, 2, 70), (8, 4, 72), (12, 4, 70),
         (16, 3, 68), (19, 2, 65), (22, 2, 63), (24, 4, 61), (28, 4, 60)]


def cowbell_riff(bar0, n, seviye=1.0, riff=None, okt=0, cut=None):
    r = riff or RIFF
    for i in range(0, n, 2):
        t0 = T(bar0 + i)
        for pos, ln, m in r:
            y = M.cowbell(m + okt, max(ln * S16 * 1.15, 0.10))
            if cut:
                y = M.lp(y, cut, 3)
            pan = -0.22 if (pos // 2) % 2 else 0.22
            mix.add("mu", y, t0 + pos * S16, 0.62 * seviye, pan=pan)
            mix.add("mu", M.lp(y, 6000), t0 + pos * S16 + 0.011, 0.22 * seviye, pan=-pan)


def lead_riff(bar0, n, seviye=1.0, riff=None, okt=0, cut=3400):
    r = riff or RIFF
    for i in range(0, n, 2):
        t0 = T(bar0 + i)
        for pos, ln, m in r:
            y = M.lead(m + okt, ln * S16 * 1.1, 0.16, cut, 7)
            mix.add("mu", y, t0 + pos * S16, 0.26 * seviye, pan=-0.15)
            mix.add("mu", M.lead(m + okt, ln * S16 * 1.1, 0.22, cut * 0.9, 5),
                    t0 + pos * S16 + 0.013, 0.20 * seviye, pan=0.32)


def padlar(bar0, n, seviye=1.0, cut=1700, okt=0):
    b = bar0
    while b < bar0 + n:
        a = prog(b)
        ln = 1
        while b + ln < bar0 + n and prog(b + ln) == a:
            ln += 1
        notes = [x + okt for x in AKOR[a]]
        mix.add("mu", M.pad(notes, ln * BAR * 0.99, cut), T(b), 0.26 * seviye, pan=-0.1)
        mix.add("mu", M.pad([x + 12 for x in notes], ln * BAR * 0.99, cut * 1.3),
                T(b) + 0.02, 0.11 * seviye, pan=0.25)
        b += ln


def cansiz_plak(bar0, n, seviye=1.0):
    mix.add("fx", M.vinyl(int(n * BAR * SR), 0.020), T(bar0), seviye)


# ---------------------------------------------------------------- vokal chop
def chop(alias, bar, s16=0.0, semi=0, gain=1.0, pan=0.0, rev=0.20, dly=None,
         slot=None, drive=1.25, rvs=False, tel=False, low=95, stem="vo"):
    y = V(alias)
    if rvs:
        y = y[::-1]
    if tel:
        y = M.telephone(y)
    y = M.bigvox(y, semi, rev, dly, drive, low)
    if slot:
        y = M.fit(y, int(slot * S16 * SR), 0.010)
    mix.add(stem, y, T(bar, s16), gain, pan)


def chop_nota(alias, midi, bar, s16=0.0, gain=1.0, pan=0.0, rev=0.20,
              slot=None, dly=None):
    y = M.bigvox(tune(alias, midi), 0, rev, dly, 1.2, 95)
    if slot:
        y = M.fit(y, int(slot * S16 * SR), 0.012)
    mix.add("vo", y, T(bar, s16), gain, pan)


def vokal_akor(alias, akor, bar, s16=0.0, gain=1.0, okt=0, rev=0.35, uzat=1.0):
    """klibi akor tonlarina perdeleyip ustuste bindir - vokal pad"""
    for j, m in enumerate([x + okt for x in AKOR[akor]]):
        y = tune(alias, m)
        if uzat != 1.0:
            y = M.stretch(y, uzat)
        y = M.bigvox(y, 0, rev, None, 1.05, 80)
        mix.add("vo", y, T(bar, s16), gain * (0.85 - j * 0.12), pan=(j - 1) * 0.42)


def chop_ezgi(alias, bar0, n, notalar, gain=0.5, rev=0.25, pan_alt=True):
    """(pos16, len16, midi) listesiyle 2 barlik vokal ezgi"""
    for i in range(0, n, 2):
        t0 = T(bar0 + i)
        for j, (pos, ln, m) in enumerate(notalar):
            y = M.fit(M.bigvox(tune(alias, m), 0, rev, None, 1.1, 110),
                      int(ln * S16 * SR * 1.05), 0.012)
            p = ((-1) ** j) * 0.3 if pan_alt else 0.0
            mix.add("vo", y, t0 + pos * S16, gain, p)


def kekeme(alias, bar, s16, reps, slot16, gain=1.0, shrink=1.0, semi=0,
           decay=1.0, pan=0.0, rev=0.10):
    y = M.bigvox(V(alias), semi, rev, None, 1.3, 110)
    s = M.stutter(y, slot16 * S16 * SR, reps, decay, shrink)
    mix.add("vo", s, T(bar, s16), gain, pan)


# ================================================================ ARANJMAN
# ---------------------------------------------------------------- 1. INTRO (0-11)
cansiz_plak(0, 14, 1.0)
mix.add("fx", M.rev_crash(2.0), T(0) - 1.9, 0.35)
padlar(0, 12, 0.55, 1300)

chop("Bu_kim", 0, 0, 0, 0.95, -0.15, 0.30, dly=SPB * 0.75, tel=True)
chop("Mustafa", 1, 2, 0, 0.90, 0.20, 0.34, dly=SPB * 0.5)
mix.add("mu", M.bell(65, 2.0), T(1, 8), 0.30, 0.3)
chop("N_abiyo", 2, 4, 0, 0.88, -0.25, 0.30, tel=True)
chop("Ne_yap", 3, 4, 0, 0.85, 0.28, 0.30, dly=SPB * 0.75)

for b in [4, 5, 6, 7, 8, 9, 10, 11]:
    mix.add("dr", M.rim(), T(b, 4), 0.22, -0.35)
    mix.add("dr", M.rim(), T(b, 12), 0.18, 0.35)

chop("Ben_oyundan", 4, 0, 0, 0.95, 0.0, 0.35, dly=SPB * 0.5)
mix.add("mu", M.bell(68, 2.4), T(5, 0), 0.30, -0.3)
chop("Yok_ki", 5, 8, 0, 0.80, -0.30, 0.35)
chop("Hay", 6, 0, 0, 0.85, 0.30, 0.35, dly=SPB * 0.5)
mix.add("fx", M.impact(1.6), T(6), 0.22)

# bar 7 - bosluk doldurma
chop("Lan_", 7, 0, 0, 0.72, -0.30, 0.40, dly=SPB * 0.75, tel=True)
chop("Bu_kim", 7, 8, -4, 0.45, 0.30, 0.55, rvs=True)
mix.add("mu", M.bell(60, 2.6), T(7, 4), 0.28, 0.25)
mix.add("fx", M.riser(2 * BAR, "noise"), T(6), 0.22)

cowbell_riff(6, 6, 0.45, cut=1500)
davul(8, 4, 0.55, hat_mod=2, kickset=("a", "b", "a", "b"), clap_on=True, openhat=False)
bas(8, 4, 0.55, sekiz=False, slide=False)
cowbell_riff(8, 4, 0.7, cut=3000)

chop("Gel_lan", 10, 0, 0, 0.90, -0.2, 0.25, dly=SPB * 0.75)
chop("Gel_lan", 10, 8, 2, 0.70, 0.25, 0.30)
chop("Bak", 11, 8, 0, 0.85, 0.0, 0.22)

# ---------------------------------------------------------------- 2. BUILD 1 (12-15)
davul(12, 4, 0.8, hat_mod=1, kickset=("a", "b", "a", "c"))
bas(12, 4, 0.75)
cowbell_riff(12, 4, 0.85)
padlar(12, 4, 0.5)
mix.add("fx", M.riser(4 * BAR, "noise"), T(12), 0.40)
mix.add("fx", M.riser(2 * BAR, "tone", 200, 2600), T(14), 0.30)

chop("Sus_lan", 12, 0, 0, 0.95, 0.0, 0.18, dly=SPB * 0.5)
chop("Lan_", 13, 8, 3, 0.75, 0.35, 0.15)
kekeme("Bir_sus", 14, 8, 6, 2.0, 0.85, shrink=0.72, decay=0.96, pan=-0.1)

# tirmanan trampet
tt = T(14, 8)
adim = 1.0
i = 0
while tt < T(16) - 0.01 and i < 40:
    mix.add("dr", M.snare(0.22, 200 + i * 3), tt, 0.30 + i * 0.022)
    tt += adim * S16
    adim *= 0.90
    i += 1

chop("YAAA", 15, 12, 2, 0.95, 0.0, 0.30)
mix.add("fx", M.downlifter(1.2), T(15, 12), 0.35)

# ---------------------------------------------------------------- 3. DROP 1 (16-31)
mix.add("fx", M.impact(2.2), T(16), 0.52)
mix.add("dr", M.crash(2.6), T(16), 0.24, -0.2)
mix.add("dr", M.crash(2.2), T(24), 0.22, 0.25)

davul(16, 16, 1.0, hat_mod=1, kickset=("a", "b", "a", "c"))
bas(16, 16, 1.0)
cowbell_riff(16, 16, 1.0)
padlar(16, 16, 0.42, 2000)
lead_riff(16, 8, 0.30, okt=-12, cut=2200)

for b in [16, 20, 24, 28]:
    vokal_akor("YAAA", prog(b), b, 0, 0.40, okt=0, rev=0.42, uzat=1.15)

# kanca
for b in [16, 20, 24, 28]:
    chop("SOLDERBOY", b, 0, 0, 1.0, 0.0, 0.26, dly=SPB * 0.75, drive=1.45)

# doldurmalar / cagri-cevap
chop("Kanka", 17, 8, 0, 0.85, -0.35, 0.16)
chop("Kaka", 17, 12, 2, 0.80, 0.35, 0.16)
chop("Lan_", 18, 6, 3, 0.70, 0.30, 0.14, slot=2)
chop("Bak", 18, 12, 0, 0.80, -0.30, 0.14, slot=2)
chop("Orbe", 19, 8, 0, 0.75, 0.15, 0.22, dly=SPB * 0.5)
chop("Hay", 21, 8, -2, 0.80, -0.25, 0.18)
chop("Yok_ki", 21, 12, 0, 0.70, 0.25, 0.18)
chop("Bu_kim", 22, 8, 0, 0.85, -0.2, 0.20)
chop("Mustafa", 23, 4, 0, 0.90, 0.2, 0.24, dly=SPB * 0.5)
chop("Kanka", 25, 8, 3, 0.75, 0.35, 0.14)
chop("Bak", 25, 14, -3, 0.70, -0.35, 0.14)
chop("Lan_", 26, 8, 0, 0.80, 0.0, 0.16, slot=2)
kekeme("Bak", 27, 8, 4, 2.0, 0.62, shrink=0.86, decay=0.93, pan=0.2)
chop("Orbe", 29, 8, 4, 0.70, -0.25, 0.24)
chop("Orospi", 30, 8, 0, 1.0, 0.0, 0.24, dly=SPB * 0.5, drive=1.4)
mix.add("fx", M.downlifter(1.4), T(31, 12), 0.40)

# ---------------------------------------------------------------- 4. VERSE (32-39)
davul(32, 8, 0.72, hat_mod=1, kickset=("a", "b", "d", "b"), openhat=True)
bas(32, 8, 0.78, sekiz=True)
padlar(32, 8, 0.40, 1500)
cansiz_plak(32, 8, 0.8)

for i in range(0, 8, 2):
    t0 = T(32 + i)
    for pos, ln, m in [(0, 2, 60), (4, 2, 63), (8, 2, 65), (11, 2, 63),
                       (16, 2, 61), (20, 2, 60), (24, 4, 58), (28, 4, 60)]:
        mix.add("mu", M.pluck(m, ln * S16 * 1.4, 2400), t0 + pos * S16, 0.34,
                pan=-0.3 if pos % 8 else 0.3)

chop("Bizim", 32, 0, 0, 1.0, -0.1, 0.24, dly=SPB * 0.5)
chop("Ben_oyundan", 33, 8, 0, 0.95, 0.12, 0.24)
chop("Tamam", 35, 0, 0, 0.90, -0.2, 0.28, dly=SPB * 0.75)
chop("Yok_ki", 36, 0, 0, 0.85, 0.25, 0.22)
chop("Hay", 36, 8, 0, 0.85, -0.25, 0.22)
chop("N_abiyo", 37, 0, 0, 0.90, 0.15, 0.22, tel=True)
chop("Ne_yap", 37, 12, 0, 0.88, -0.15, 0.22)
chop("Soktum", 38, 8, 0, 0.95, 0.0, 0.26, dly=SPB * 0.5, drive=1.35)

# ---------------------------------------------------------------- 5. BUILD 2 (40-43)
davul(40, 4, 0.85, hat_mod=1, kickset=("a", "b", "a", "c"))
bas(40, 3, 0.80)
cowbell_riff(40, 4, 0.90)
padlar(40, 4, 0.45)
mix.add("fx", M.riser(4 * BAR, "noise"), T(40), 0.44)
mix.add("fx", M.riser(2 * BAR, "tone", 240, 3200), T(42), 0.34)

chop("Gel_lan", 40, 0, 0, 0.95, 0.0, 0.20, dly=SPB * 0.5)
chop("Sus_lan", 41, 8, 0, 0.85, -0.2, 0.18)
kekeme("Bir_daha", 42, 0, 5, 4.0, 0.90, shrink=0.80, decay=0.97, pan=0.1)
kekeme("Lan_", 43, 8, 7, 1.0, 0.72, shrink=0.88, decay=0.95, pan=-0.15)

tt = T(42, 8)
adim = 2.0
i = 0
while tt < T(44) - 0.01 and i < 48:
    mix.add("dr", M.snare(0.20, 195 + i * 4), tt, 0.26 + i * 0.020)
    tt += adim * S16
    adim *= 0.885
    i += 1

# ---------------------------------------------------------------- 6. DROP 2 (44-59)
mix.add("fx", M.impact(2.4), T(44), 0.56)
mix.add("dr", M.crash(2.8), T(44), 0.26, 0.2)
mix.add("dr", M.crash(2.2), T(52), 0.24, -0.25)

davul(44, 16, 1.05, hat_mod=1, kickset=("c", "b", "e", "c"))
bas(44, 16, 1.05)
cowbell_riff(44, 16, 1.0)
cowbell_riff(44, 16, 0.35, okt=12, cut=9000)
padlar(44, 16, 0.40, 2200)
lead_riff(48, 12, 0.34, okt=-12, cut=2600)

for b in [44, 48, 52, 56]:
    vokal_akor("YAAA", prog(b), b, 0, 0.38, okt=0, rev=0.40, uzat=1.15)

chop("Orospi", 44, 0, 0, 1.05, 0.0, 0.22, dly=SPB * 0.5, drive=1.5)
chop("Anan", 46, 0, 0, 1.05, -0.08, 0.22, dly=SPB * 0.75, drive=1.5)
chop("Soktum", 48, 0, 0, 1.0, 0.08, 0.24, drive=1.45)
chop("Bak", 49, 8, 0, 0.75, -0.35, 0.14, slot=2)
chop("Lan_", 49, 12, 3, 0.72, 0.35, 0.14, slot=2)
chop("Kaka", 50, 8, 0, 0.80, 0.30, 0.16)
chop("Kanka", 50, 12, -2, 0.78, -0.30, 0.16)
chop("Orbe", 51, 8, 5, 0.72, 0.2, 0.24)
for b in [52, 56]:
    chop("SOLDERBOY", b, 0, 0, 1.05, 0.0, 0.24, dly=SPB * 0.75, drive=1.5)
chop("Mustafa", 53, 8, 0, 0.85, -0.22, 0.22, dly=SPB * 0.5)
chop("Bu_kim", 54, 8, 2, 0.82, 0.22, 0.20)
chop("Hay", 55, 8, -3, 0.85, 0.0, 0.20)
kekeme("YAAA", 57, 8, 4, 2.0, 0.60, shrink=0.85, decay=0.92, pan=-0.2)
chop("Gel_lan", 58, 8, 0, 0.88, 0.15, 0.20)
chop("Bir_sus", 59, 8, 0, 0.85, -0.15, 0.18)
mix.add("fx", M.downlifter(1.8), T(59, 8), 0.55)

# ---------------------------------------------------------------- 7. BRIDGE (60-67)
cansiz_plak(60, 8, 1.2)
padlar(60, 8, 0.70, 1200)
mix.add("fx", M.rev_crash(2.2), T(60) - 2.1, 0.30)

for i, (b, s, m) in enumerate([(60, 0, 65), (60, 8, 68), (61, 4, 72), (62, 0, 70),
                               (62, 8, 68), (63, 4, 65), (64, 0, 63), (65, 0, 65),
                               (66, 0, 68), (66, 8, 65)]):
    mix.add("mu", M.bell(m, 2.6), T(b, s), 0.34, pan=(-1) ** i * 0.32)

chop("Aynen", 60, 0, 0, 0.95, 0.0, 0.48, dly=SPB * 0.75)
chop("Tamam", 61, 8, 0, 0.90, -0.2, 0.48, dly=SPB * 0.5)
chop("Hay", 62, 12, -2, 0.85, 0.28, 0.45)
chop("Yok_ki", 63, 4, 0, 0.85, -0.28, 0.45)
chop("Bizim", 64, 0, 0, 0.92, 0.0, 0.42, dly=SPB * 0.75)
chop("Bu_kim", 65, 8, 0, 0.88, -0.18, 0.42, tel=True)
chop("Mustafa", 66, 4, 0, 0.92, 0.18, 0.45, dly=SPB * 0.5)
chop("Ben_oyundan", 66, 12, 0, 0.60, 0.0, 0.55, rvs=True)

davul(64, 4, 0.55, hat_mod=2, kickset=("a", "b", "a", "b"), openhat=False)
bas(64, 4, 0.60, sekiz=False)
cowbell_riff(64, 4, 0.45, riff=RIFF2, cut=2600)

# ---------------------------------------------------------------- 8. BUILD 3 (68-71)
davul(68, 4, 0.90, hat_mod=1, kickset=("a", "b", "a", "c"))
bas(68, 3, 0.85)
cowbell_riff(68, 4, 0.95)
padlar(68, 4, 0.50)
mix.add("fx", M.riser(4 * BAR, "noise"), T(68), 0.50)
mix.add("fx", M.riser(2 * BAR, "tone", 260, 3600), T(70), 0.38)

chop("Bir_daha", 68, 0, 0, 1.0, 0.0, 0.20, dly=SPB * 0.5)
kekeme("Bir_daha", 70, 0, 6, 4.0, 0.85, shrink=0.78, decay=0.97, pan=0.0)
kekeme("YAAA", 71, 8, 8, 1.0, 0.70, shrink=0.90, decay=0.96, pan=0.2, semi=3)

tt = T(70, 0)
adim = 4.0
i = 0
while tt < T(72) - 0.01 and i < 64:
    mix.add("dr", M.snare(0.20, 190 + i * 4), tt, 0.24 + i * 0.017)
    tt += adim * S16
    adim *= 0.90
    i += 1
mix.add("fx", M.downlifter(0.9), T(71, 14), 0.30)

# ---------------------------------------------------------------- 9. FINAL (72-87)
mix.add("fx", M.impact(2.6), T(72), 0.60)
mix.add("dr", M.crash(3.0), T(72), 0.30, 0.0)
mix.add("dr", M.crash(2.4), T(80), 0.26, 0.25)

davul(72, 16, 1.05, hat_mod=1, kickset=("c", "b", "e", "c"))
bas(72, 16, 1.05)
cowbell_riff(72, 16, 1.0)
cowbell_riff(72, 16, 0.32, okt=12, cut=10000)
padlar(72, 16, 0.46, 2400)
lead_riff(72, 16, 0.40, cut=3000)

for b in [72, 76, 80, 84]:
    vokal_akor("YAAA", prog(b), b, 0, 0.42, okt=0, rev=0.40, uzat=1.15)

chop_ezgi("Orbe", 74, 2, [(0, 3, 65), (4, 3, 68), (8, 4, 72), (13, 3, 70),
                          (16, 3, 68), (20, 3, 65), (24, 6, 63), (30, 2, 65)], 0.34, 0.30)
chop_ezgi("Orbe", 82, 2, [(0, 3, 65), (4, 3, 68), (8, 4, 72), (13, 3, 70),
                          (16, 3, 68), (20, 3, 65), (24, 6, 63), (30, 2, 65)], 0.34, 0.30)

for b in [72, 76, 80, 84]:
    chop("SOLDERBOY", b, 0, 0, 1.1, 0.0, 0.24, dly=SPB * 0.75, drive=1.5)
chop("Mustafa", 73, 8, 0, 0.85, -0.25, 0.20, dly=SPB * 0.5)
chop("Kanka", 73, 14, 2, 0.72, 0.30, 0.14)
chop("Anan", 75, 0, 0, 1.0, 0.0, 0.20, drive=1.5)
chop("Bak", 77, 8, 0, 0.75, -0.32, 0.14, slot=2)
chop("Lan_", 77, 12, 4, 0.72, 0.32, 0.14, slot=2)
chop("Kaka", 78, 8, 0, 0.80, 0.25, 0.16)
chop("Orospi", 79, 0, 0, 1.05, 0.0, 0.20, dly=SPB * 0.5, drive=1.5)
chop("Soktum", 81, 8, 0, 0.95, 0.10, 0.22, drive=1.4)
chop("Bu_kim", 82, 0, 0, 0.85, -0.20, 0.20)
chop("Gel_lan", 83, 8, 0, 0.90, 0.18, 0.20, dly=SPB * 0.5)
chop("Sus_lan", 85, 0, 0, 0.88, -0.15, 0.18)
chop("Bir_sus", 85, 12, 2, 0.80, 0.30, 0.16)
chop("N_abiyo", 86, 8, 0, 0.85, -0.2, 0.20, tel=True)
chop("Hay", 87, 8, -2, 0.90, 0.0, 0.22)
mix.add("fx", M.downlifter(2.0), T(87, 8), 0.55)

# ---------------------------------------------------------------- 10. OUTRO (88-95)
cansiz_plak(88, 9, 1.4)
padlar(88, 8, 0.60, 1200)
davul(88, 4, 0.50, hat_mod=2, kickset=("a", "b", "a", "b"), openhat=False)
bas(88, 4, 0.55, sekiz=False)
cowbell_riff(88, 4, 0.40, riff=RIFF2, cut=2000)

chop("Tamam", 88, 0, 0, 0.95, 0.0, 0.45, dly=SPB * 0.75)
chop("Aynen", 89, 8, 0, 0.90, -0.18, 0.48, dly=SPB * 0.5)
chop("Yok_ki", 91, 0, 0, 0.80, 0.25, 0.45)
chop("Ben_oyundan", 91, 8, 0, 0.88, 0.0, 0.50, dly=SPB * 0.75)

for i, (b, s, m) in enumerate([(92, 0, 65), (92, 8, 68), (93, 4, 63), (94, 0, 60)]):
    mix.add("mu", M.bell(m, 3.0), T(b, s), 0.32, pan=(-1) ** i * 0.3)
chop("Bu_kim", 93, 0, 0, 0.95, -0.12, 0.55, tel=True, dly=SPB * 0.75)
chop("Bak", 94, 8, 0, 0.70, 0.2, 0.55)
chop("Aynen", 95, 0, -3, 0.55, 0.0, 0.65)
mix.add("fx", M.rev_crash(2.4), T(95, 8) - 2.3, 0.22)


# ================================================================ MIKS
print("bar sayisi:", BARS, " sure:", round(BARS * BAR, 1), "sn")

dr = mix.get("dr")
ba = mix.get("ba")
mu = mix.get("mu")
vo = mix.get("vo")
fx = mix.get("fx")

KICKS = sorted(set(round(k, 4) for k in KICKS))

ba = M.sidechain(ba, KICKS, 0.68, 0.005, 0.17)
mu = M.sidechain(mu, KICKS, 0.34, 0.006, 0.15)
vo = M.sidechain(vo, KICKS, 0.20, 0.006, 0.13)
fx = M.sidechain(fx, KICKS, 0.22, 0.006, 0.15)

mu = M.widen(mu, 16)
vo = M.widen(vo, 9)

for i in range(2):
    ba[:, i] = M.hp(ba[:, i], 26, 2)
    mu[:, i] = M.hp(mu[:, i], 130, 2)
    vo[:, i] = M.hp(vo[:, i], 105, 2)
    vo[:, i] = M.peakeq(vo[:, i], 2800, 4.5, 1.0)
    vo[:, i] = M.peakeq(vo[:, i], 450, -2.0, 1.0)
    fx[:, i] = M.hp(fx[:, i], 90, 2)
    dr[:, i] = M.peakeq(dr[:, i], 6500, 2.0, 0.9)

dr = M.comp(dr, 0.55, 2.2, 0.010, 0.13, 1.02)      # hafif - vurus nefes alsin
vo = M.comp(vo, 0.34, 3.0, 0.006, 0.10, 1.16)

# --- stem denge raporu (DROP1 bolgesi) ---
_a, _b = int(T(16) * SR), int(T(32) * SR)
_g = dict(dr=0.50, ba=0.44, mu=1.15, vo=0.46, fx=0.55)
print("  stem RMS (DROP1, master oncesi):")
for _k, _v in [("dr", dr), ("ba", ba), ("mu", mu), ("vo", vo), ("fx", fx)]:
    _r = np.sqrt((_v[_a:_b] ** 2).mean()) * _g[_k]
    print("    %-3s %6.1f dB" % (_k, 20 * np.log10(max(_r, 1e-9))))

MASTER = float(os.environ.get("MASTER", 2.4))
y = (dr * 0.50 + ba * 0.44 + mu * 1.15 + vo * 0.46 + fx * 0.55) * MASTER

# genel cikis
for i in range(2):
    y[:, i] = M.hp(y[:, i], 26, 2)
    y[:, i] = M.peakeq(y[:, i], 65, 1.0, 0.8)
    y[:, i] = M.peakeq(y[:, i], 300, -1.5, 1.0)
    y[:, i] = M.peakeq(y[:, i], 1800, 2.0, 0.8)     # govde
    y[:, i] = M.peakeq(y[:, i], 3200, 3.0, 0.9)     # varlik / anlasilirlik
    y[:, i] = M.peakeq(y[:, i], 9500, 2.0, 0.7)     # hava

ham = y.copy()
y = M.comp(y, 0.50, 2.4, 0.012, 0.18, 1.0)
print("  komp GR: %.1f dB" % M.gr_db(ham, y))
y = M.sat(y * 1.01, 0.85)
on = y.copy()
y = M.limit(y, 0.95)
print("  limiter GR: %.1f dB   (once tepe %.2f)" % (M.gr_db(on, y), float(np.abs(on).max())))

# kapanis fade
fn = int(2.4 * SR)
y[-fn:] *= np.linspace(1, 0, fn)[:, None]

out = os.path.join(HERE, "efebot_bu_kim.wav")
M.yaz(out, y)
print("yazildi:", out, y.shape, "peak", round(float(np.abs(y).max()), 3),
      "rms", round(float(np.sqrt((y ** 2).mean())), 4))

print("\n--- klip kullanimi ---")
for k, v in sorted(KULLANIM.items(), key=lambda kv: -kv[1]):
    print(f"{v:3d}x  {k}")
eksik = [k for k, v in KULLANIM.items() if v == 0]
print("KULLANILMAYAN:", eksik if eksik else "yok - hepsi sarkida")
