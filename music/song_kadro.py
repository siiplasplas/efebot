# -*- coding: utf-8 -*-
"""EFEBOT - "KADRO"  /  grup marsi
   Cagri-cevap, koro halinde bagiran vokaller, tribun, tepinme-alkis.
"""
import sys, os, json, glob
import numpy as np, soundfile as sf

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import engine as M

SR = M.SR
rng = np.random.default_rng(7071)

BPM = 96.0
SPB = 60.0 / BPM
BAR = 4 * SPB                      # 2.5 sn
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
    raise KeyError(alias)


def V(alias):
    k = _bul(alias)
    KULLANIM[k] += 1
    return WAVS[k].copy()


def P(alias):
    return F0[_bul(alias)]


def tune(alias, midi):
    src = P(alias)
    return V(alias) if src <= 0 else M.pshift(V(alias), midi - src)


# ---------------------------------------------------------------- plan
BARS = 76
SURE = BARS * BAR + 2.0
mix = M.Mix(SURE, ["dr", "ba", "mu", "vo", "ko", "fx"])
KICKS = []

# do minor
CM, AB, EB, BB, FM = "Cm", "Ab", "Eb", "Bb", "Fm"
KOK = {CM: 36, AB: 32, EB: 39, BB: 34, FM: 41}
AKOR = {CM: [60, 63, 67], AB: [56, 60, 63], EB: [58, 63, 67],
        BB: [58, 62, 65], FM: [60, 65, 68]}


def prog(bar):
    if bar < 8:    return [CM, CM, AB, AB, EB, EB, BB, BB][bar]
    if bar < 12:   return [CM, AB, EB, BB][bar - 8]
    if bar < 24:   return [CM, AB, EB, BB][(bar - 12) % 4]
    if bar < 34:   return [CM, CM, AB, AB, FM, FM, BB, BB, CM, CM][bar - 24]
    if bar < 38:   return [CM, AB, EB, BB][(bar - 34) % 4]
    if bar < 50:   return [CM, AB, EB, BB][(bar - 38) % 4]
    if bar < 58:   return [AB, AB, EB, EB, FM, FM, BB, BB][bar - 50]
    if bar < 70:   return [CM, AB, EB, BB][(bar - 58) % 4]
    return [CM, AB, EB, BB, CM, CM][bar - 70]


# ---------------------------------------------------------------- ritim
def tepinme_alkis(bar0, n, seviye=1.0, alkis=True, ikili=True):
    """tepin-tepin-ALKIS : marsin bel kemigi"""
    for i in range(n):
        t0 = T(bar0 + i)
        mix.add("dr", M.tepinme(), t0, 0.85 * seviye)
        if ikili:
            mix.add("dr", M.tepinme(), t0 + 3 * S16, 0.70 * seviye)
        if alkis:
            mix.add_st("dr", M.kalabalik_alkis(14), t0 + 8 * S16, 0.90 * seviye)
        mix.add("dr", M.tepinme(), t0 + 8 * S16, 0.45 * seviye)
        if ikili:
            mix.add("dr", M.tepinme(), t0 + 11 * S16, 0.55 * seviye)


def davul(bar0, n, seviye=1.0, hats=True, hat_mod=2, kickset=None, alkis=True,
          tramp=True, roll_son=True):
    ks = kickset or ("A", "B", "A", "C")
    KP = {"A": [0, 6, 10], "B": [0, 3, 10], "C": [0, 6, 10, 13], "D": [0, 8]}
    for i in range(n):
        t0 = T(bar0 + i)
        for s in KP[ks[i % len(ks)]]:
            tt = t0 + s * S16
            KICKS.append(tt)
            mix.add("dr", M.kick(0.62, 122, 44), tt, (0.98 if s == 0 else 0.70) * seviye)
        # geri vurus (yari zaman his)
        mix.add("dr", M.davul_mars(0.5, 150), t0 + 8 * S16, 0.55 * seviye)
        if alkis:
            mix.add_st("dr", M.kalabalik_alkis(12), t0 + 8 * S16, 0.65 * seviye)
        if hats:
            for s in range(16):
                if s % hat_mod:
                    continue
                acc = 1.0 if s % 4 == 0 else 0.6
                acc *= 0.85 + 0.3 * rng.random()
                mix.add("dr", M.hat(0.06), t0 + s * S16, 0.34 * acc * seviye,
                        pan=(-0.3 if s % 2 else 0.3))
            for s in range(0, 16, 2):
                mix.add("dr", M.tef(0.10, s % 8 == 6), t0 + s * S16,
                        0.42 * (1.0 if s % 4 == 0 else 0.62) * seviye,
                        pan=(0.34 if s % 4 else -0.34))
            if i % 2 == 1:
                mix.add("dr", M.hat(0.26, True, 7000), t0 + 14 * S16, 0.24 * seviye, pan=0.25)
        if tramp and i % 4 == 3 and roll_son:
            for j in range(4):
                mix.add("dr", M.davul_mars(0.28, 158), t0 + 12 * S16 + j * S16,
                        (0.22 + j * 0.07) * seviye, pan=(j % 2 - 0.5) * 0.4)


def bas(bar0, n, seviye=1.0, sekiz=True, alt=True):
    onceki = None
    for i in range(n):
        b = bar0 + i
        k = KOK[prog(b)]
        t0 = T(b)
        mix.add("ba", M.bass808(k, 2.4 * SPB, onceki, 2.9), t0, 0.80 * seviye)
        if alt:
            mix.add("ba", M.bass808(k - 12, 2.4 * SPB, None, 2.0), t0, 0.34 * seviye)
        onceki = k
        if sekiz:
            mix.add("ba", M.bass808(k, 1.2 * SPB, k, 2.6), t0 + 10 * S16, 0.58 * seviye)


# ---------------------------------------------------------------- muzik
EZGI = [(0, 4, 67), (4, 2, 67), (6, 2, 70), (8, 4, 67), (12, 4, 65),
        (16, 6, 65), (22, 4, 63), (28, 4, 62),
        (32, 4, 63), (36, 4, 65), (40, 6, 67), (46, 2, 68),
        (48, 8, 67), (56, 4, 62), (60, 4, 60)]

STAB = [(0, 3), (6, 2), (10, 2), (12, 3)]


def nefesli_stab(bar0, n, seviye=1.0, okt=0):
    for i in range(n):
        b = bar0 + i
        ak = [x + okt for x in AKOR[prog(b)]]
        t0 = T(b)
        for pos, ln in STAB:
            for j, m in enumerate(ak):
                mix.add("mu", M.brass(m, ln * S16 * 1.25), t0 + pos * S16,
                        0.44 * seviye * (0.9 - j * 0.08), pan=(j - 1) * 0.38)


def nefesli_ezgi(bar0, n, seviye=1.0, okt=0):
    for i in range(0, n, 4):
        t0 = T(bar0 + i)
        for pos, ln, m in EZGI:
            mix.add("mu", M.brass(m + okt, ln * S16 * 1.1, 4200), t0 + pos * S16,
                    0.50 * seviye, pan=-0.12)
            mix.add("mu", M.brass(m + okt - 12, ln * S16 * 1.1, 2400), t0 + pos * S16 + 0.012,
                    0.26 * seviye, pan=0.30)


def padlar(bar0, n, seviye=1.0, cut=1900, okt=0):
    b = bar0
    while b < bar0 + n:
        a = prog(b)
        ln = 1
        while b + ln < bar0 + n and prog(b + ln) == a:
            ln += 1
        notes = [x + okt for x in AKOR[a]]
        mix.add("mu", M.pad(notes, ln * BAR * 0.99, cut), T(b), 0.24 * seviye, pan=-0.1)
        b += ln


def tribun(bar0, n, seviye=1.0):
    mix.add("fx", M.kalabalik(int(n * BAR * SR), 1.0), T(bar0), seviye)


# ---------------------------------------------------------------- VOKAL
def tek(alias, bar, s16=0.0, semi=0, gain=1.0, pan=0.0, rev=0.22, dly=None,
        drive=1.25, tel=False, rvs=False, slot=None, stem="vo"):
    """tek kisi - cagri"""
    y = V(alias)
    if rvs:
        y = y[::-1]
    if tel:
        y = M.telephone(y)
    y = M.bigvox(y, semi, rev, dly, drive, 95)
    if slot:
        y = M.fit(y, int(slot * S16 * SR), 0.010)
    mix.add(stem, y, T(bar, s16), gain, pan)


def koro(alias, bar, s16=0.0, semi=0, gain=1.0, n=8, yayilma=0.026, det=0.75,
         rev=0.34, kalin=True, ince=True, slot=None, pan_gen=0.92):
    """KORO - tek sesi kalabalik hale getir (zamanlama + perde dagilimi)"""
    base = V(alias)
    if semi:
        base = M.pshift(base, semi)
    for i in range(n):
        off = abs(rng.normal(0, yayilma / 2.0))
        d = rng.normal(0, det / 2.2)
        p = (-pan_gen + 2 * pan_gen * i / max(n - 1, 1)) + rng.normal(0, 0.08)
        y = M.pshift(base, d)
        y = M.bigvox(y, 0, rev * 0.35, None, 1.15 + rng.random() * 0.25, 100)
        if slot:
            y = M.fit(y, int(slot * S16 * SR), 0.012)
        mix.add("ko", y, T(bar, s16) + off, gain * 0.62 / np.sqrt(n) * 2.2,
                float(np.clip(p, -1, 1)))
    if kalin:                                    # oktav alt - agirlik
        y = M.bigvox(M.pshift(base, -12), 0, rev * 0.25, None, 1.35, 55)
        if slot:
            y = M.fit(y, int(slot * S16 * SR), 0.012)
        mix.add("ko", y, T(bar, s16) + 0.005, gain * 0.30, 0.0)
    if ince:                                     # oktav ust - parlaklik
        y = M.bigvox(M.pshift(base, 12), 0, rev * 0.4, None, 1.1, 200)
        if slot:
            y = M.fit(y, int(slot * S16 * SR), 0.012)
        mix.add("ko", y, T(bar, s16) + 0.010, gain * 0.16, 0.0)


def koro_nota(alias, midi, bar, s16=0.0, gain=1.0, n=6, rev=0.34, slot=None):
    """perdelenmis koro - ezgi soyleyen kalabalik"""
    base = tune(alias, midi)
    for i in range(n):
        off = abs(rng.normal(0, 0.011))
        d = rng.normal(0, 0.30)
        p = (-0.8 + 1.6 * i / max(n - 1, 1))
        y = M.bigvox(M.pshift(base, d), 0, rev * 0.35, None, 1.15, 100)
        if slot:
            y = M.fit(y, int(slot * S16 * SR), 0.012)
        mix.add("ko", y, T(bar, s16) + off, gain * 0.62 / np.sqrt(n) * 2.2, p)


def kekeme(alias, bar, s16, reps, slot16, gain=1.0, shrink=1.0, decay=1.0,
           semi=0, pan=0.0, rev=0.12, stem="vo"):
    y = M.bigvox(V(alias), semi, rev, None, 1.3, 110)
    mix.add(stem, M.stutter(y, slot16 * S16 * SR, reps, decay, shrink),
            T(bar, s16), gain, pan)


# ================================================================ ARANJMAN
# ---------------------------------------------------------------- 1. YOKLAMA (0-7)
tribun(0, 4, 0.55)
tribun(4, 6, 1.25)
tepinme_alkis(0, 4, 0.42, alkis=False)
tepinme_alkis(4, 4, 0.88, alkis=True)
padlar(0, 8, 0.45, 1200)

# "Bu kim?" diye sorup kadroyu tek tek cagirma
tek("Bu_kim", 0, 0, 0, 1.0, -0.1, 0.30, dly=SPB * 0.5, tel=True)
koro("Mustafa", 0, 8, 0, 0.70, n=8)
tek("Bu_kim", 1, 0, 0, 1.0, -0.1, 0.30, tel=True)
koro("SOLDERBOY", 1, 8, 0, 0.74, n=8)
tek("Bu_kim", 2, 0, 0, 1.0, -0.1, 0.30, tel=True)
koro("Kanka", 2, 8, 0, 0.78, n=9)
tek("N_abiyo", 3, 0, 0, 0.95, 0.15, 0.28, tel=True)
koro("Aynen", 3, 8, 0, 0.78, n=9)

mix.add("fx", M.islik(1.0), T(2, 4), 0.55, -0.5)
mix.add("fx", M.islik(0.8, 1950), T(3, 12), 0.45, 0.5)

tek("Gel_lan", 4, 0, 0, 1.0, 0.0, 0.26, dly=SPB * 0.5)
koro("YAAA", 4, 10, 0, 0.76, n=10)
tek("Ne_yap", 5, 0, 0, 0.92, -0.2, 0.26)
koro("Kaka", 5, 10, 0, 0.68, n=7)
tek("Bizim", 6, 0, 0, 0.95, 0.12, 0.28, dly=SPB * 0.5)
koro("Hay", 6, 10, 0, 0.76, n=9)
tek("Ben_oyundan", 7, 0, 0, 0.95, 0.0, 0.28)
koro("Yok_ki", 7, 10, 0, 0.76, n=9)

for b in range(4, 8):
    nefesli_stab(b, 1, 0.30)

# ---------------------------------------------------------------- 2. HAZIRLIK (8-11)
tribun(8, 5, 1.0)
davul(8, 4, 0.72, hat_mod=2, alkis=True, kickset=("A", "B", "A", "C"))
tepinme_alkis(8, 4, 0.45, alkis=False)
bas(8, 4, 0.70, sekiz=False)
nefesli_stab(8, 4, 0.55)
padlar(8, 4, 0.5)
mix.add("fx", M.riser(4 * BAR, "noise"), T(8), 0.36)

koro("Gel_lan", 8, 0, 0, 1.0, n=10)
koro("Gel_lan", 9, 8, 0, 0.85, n=8)
kekeme("Sus_lan", 10, 0, 3, 5.0, 0.90, shrink=0.86, decay=0.96, pan=-0.1)
koro("Bir_sus", 11, 0, 0, 0.95, n=9)
koro("YAAA", 11, 10, 2, 1.0, n=11, rev=0.42)

tt = T(10, 8)
adim = 2.0
i = 0
while tt < T(12) - 0.01 and i < 40:
    mix.add("dr", M.davul_mars(0.24, 150 + i * 4), tt, 0.30 + i * 0.022)
    tt += adim * S16
    adim *= 0.88
    i += 1

# ---------------------------------------------------------------- 3. NAKARAT 1 (12-23)
mix.add("fx", M.orkestra_vurus(AKOR[CM], 1.6), T(12), 0.75)
mix.add("dr", M.crash(2.8), T(12), 0.26, -0.15)
tribun(12, 12, 0.65)

davul(12, 12, 1.0, hat_mod=2, kickset=("A", "B", "A", "C"))
tepinme_alkis(12, 12, 0.34, alkis=False)
bas(12, 12, 1.0)
nefesli_stab(12, 12, 0.85)
nefesli_ezgi(12, 12, 0.60)
padlar(12, 12, 0.45)

# KANCA: cagri -> kadro cevap
for b in [12, 16, 20]:
    tek("Gel_lan", b, 0, 0, 1.0, -0.15, 0.20, dly=SPB * 0.5)
    koro("AYNEN", b, 8, 0, 1.05, n=11, rev=0.30)
    tek("Bu_kim", b + 1, 0, 0, 1.0, 0.15, 0.20, tel=True)
    koro("Kanka", b + 1, 8, 0, 1.10, n=12, rev=0.30)
    koro("SOLDERBOY", b + 2, 0, 0, 1.0, n=10, rev=0.32)
    tek("Lan_", b + 3, 4, 3, 0.70, 0.35, 0.16)
    koro("YAAA", b + 3, 8, 0, 0.95, n=10)

tek("Mustafa", 14, 8, 0, 0.85, -0.28, 0.22, dly=SPB * 0.5)
tek("Bak", 18, 12, 0, 0.75, 0.32, 0.16)
tek("Orbe", 22, 4, 0, 0.75, -0.25, 0.24)
mix.add("fx", M.islik(0.9), T(19, 8), 0.40, 0.55)
mix.add("dr", M.crash(2.2), T(20), 0.18, 0.2)
mix.add("fx", M.downlifter(1.5), T(23, 8), 0.42)

# ---------------------------------------------------------------- 4. BOLUM (24-33)
tribun(24, 10, 0.85)
davul(24, 10, 0.78, hat_mod=2, kickset=("B", "A", "D", "A"), alkis=False)
tepinme_alkis(24, 10, 0.60)
bas(24, 10, 0.82)
padlar(24, 10, 0.42, 1500)
nefesli_stab(28, 6, 0.42)

# tek tek konusanlar, arada kadro onayliyor
tek("Bizim", 24, 0, 0, 1.0, -0.12, 0.24, dly=SPB * 0.5)
koro("Aynen", 24, 10, 0, 0.85, n=8)
tek("Ben_oyundan", 25, 4, 0, 0.98, 0.12, 0.24)
koro("Hay", 26, 0, 0, 0.90, n=9)
koro("Yok_ki", 26, 8, 0, 0.88, n=9)
tek("Tamam", 27, 0, 0, 0.92, -0.2, 0.28, dly=SPB * 0.5)
tek("N_abiyo", 28, 0, 0, 0.92, 0.18, 0.24, tel=True)
tek("Ne_yap", 28, 10, 0, 0.90, -0.18, 0.24)
tek("Soktum", 29, 8, 0, 0.98, 0.0, 0.26, drive=1.4)
koro("Kaka", 30, 0, 0, 0.85, n=8)
koro("Kanka", 30, 8, 0, 0.95, n=10)
tek("Bak", 31, 4, 0, 0.75, -0.32, 0.18)
tek("Lan_", 31, 8, 2, 0.72, 0.32, 0.18)
koro("Orospi", 32, 0, 0, 1.05, n=11, rev=0.26)
koro("Anan", 33, 0, 0, 1.05, n=11, rev=0.26)

# ---------------------------------------------------------------- 5. HAZIRLIK 2 (34-37)
tribun(34, 5, 1.1)
davul(34, 4, 0.88, hat_mod=1, kickset=("A", "B", "A", "C"))
tepinme_alkis(34, 4, 0.50, alkis=False)
bas(34, 3, 0.85)
nefesli_stab(34, 4, 0.62)
padlar(34, 4, 0.5)
mix.add("fx", M.riser(4 * BAR, "noise"), T(34), 0.44)
mix.add("fx", M.islik(1.2), T(35, 0), 0.50, -0.45)

koro("Bir_daha", 34, 0, 0, 1.0, n=10)
kekeme("Bir_daha", 35, 8, 4, 5.0, 0.85, shrink=0.82, decay=0.96)
koro("Gel_lan", 36, 8, 0, 1.0, n=11)
kekeme("Lan_", 37, 4, 6, 1.5, 0.72, shrink=0.87, decay=0.94, pan=-0.15)

tt = T(36, 0)
adim = 4.0
i = 0
while tt < T(38) - 0.01 and i < 56:
    mix.add("dr", M.davul_mars(0.22, 146 + i * 4), tt, 0.26 + i * 0.018)
    tt += adim * S16
    adim *= 0.90
    i += 1

# ---------------------------------------------------------------- 6. NAKARAT 2 (38-49)
mix.add("fx", M.orkestra_vurus(AKOR[CM], 1.8), T(38), 0.85)
mix.add("dr", M.crash(3.0), T(38), 0.30, 0.15)
tribun(38, 12, 0.70)

davul(38, 12, 1.05, hat_mod=1, kickset=("C", "B", "A", "C"))
tepinme_alkis(38, 12, 0.38, alkis=False)
bas(38, 12, 1.05)
nefesli_stab(38, 12, 0.90)
nefesli_ezgi(38, 12, 0.68)
padlar(38, 12, 0.45)

for b in [38, 42, 46]:
    tek("Gel_lan", b, 0, 0, 1.0, -0.15, 0.20, dly=SPB * 0.5)
    koro("AYNEN", b, 8, 0, 1.08, n=12, rev=0.30)
    tek("Bu_kim", b + 1, 0, 0, 1.0, 0.15, 0.20, tel=True)
    koro("Kanka", b + 1, 8, 0, 1.14, n=13, rev=0.30)
    koro("SOLDERBOY", b + 2, 0, 0, 1.05, n=11, rev=0.32)
    koro("YAAA", b + 3, 8, 0, 1.0, n=11)

koro("Mustafa", 40, 8, 0, 0.90, n=9)
tek("Orbe", 44, 4, 5, 0.75, 0.28, 0.24)
tek("Bak", 45, 12, 0, 0.72, -0.32, 0.16)
koro("Soktum", 48, 8, 0, 1.0, n=10, rev=0.26)
mix.add("fx", M.islik(1.0), T(45, 8), 0.42, -0.55)
mix.add("fx", M.downlifter(1.8), T(49, 8), 0.50)

# ---------------------------------------------------------------- 7. KOPRU (50-57)
tribun(50, 8, 1.35)
padlar(50, 8, 0.85, 1100)
mix.add("dr", M.rev_crash(2.4), T(50) - 2.3, 0.26)

# davulsuz - sadece kadro ve tribun
tepinme_alkis(50, 4, 0.70, ikili=True)
for i, (b, s, m) in enumerate([(50, 0, 67), (51, 0, 63), (52, 0, 65), (53, 0, 62)]):
    mix.add("mu", M.bell(m, 3.0), T(b, s), 0.30, pan=(-1) ** i * 0.32)

tek("Aynen", 50, 0, 0, 0.95, 0.0, 0.50, dly=SPB * 0.75)
tek("Tamam", 51, 4, 0, 0.92, -0.22, 0.50)
koro("Hay", 52, 0, 0, 0.95, n=10, rev=0.46)
koro("Yok_ki", 52, 8, 0, 0.92, n=10, rev=0.46)
tek("Bir_sus", 53, 4, 0, 0.85, 0.25, 0.45)
tek("Ben_oyundan", 53, 10, 0, 0.55, 0.0, 0.60, rvs=True)

davul(54, 4, 0.62, hat_mod=2, kickset=("A", "B", "A", "C"), alkis=True)
bas(54, 4, 0.68, sekiz=False)
nefesli_stab(54, 4, 0.48)
koro("Bir_daha", 54, 0, 0, 1.0, n=10)
koro("Kanka", 55, 8, 0, 1.0, n=11)
koro("Gel_lan", 56, 0, 0, 1.05, n=12)
koro("YAAA", 57, 0, 2, 1.05, n=13, rev=0.40)
mix.add("fx", M.riser(2 * BAR, "noise"), T(56), 0.42)
mix.add("fx", M.riser(1 * BAR, "tone", 260, 3400), T(57), 0.30)

tt = T(56, 8)
adim = 3.0
i = 0
while tt < T(58) - 0.01 and i < 56:
    mix.add("dr", M.davul_mars(0.22, 148 + i * 4), tt, 0.26 + i * 0.019)
    tt += adim * S16
    adim *= 0.89
    i += 1

# ---------------------------------------------------------------- 8. SON NAKARAT (58-69)
mix.add("fx", M.orkestra_vurus(AKOR[CM], 2.0), T(58), 0.95)
mix.add("dr", M.crash(3.2), T(58), 0.34, 0.0)
mix.add("dr", M.crash(2.4), T(64), 0.22, 0.25)
tribun(58, 12, 0.80)

davul(58, 12, 1.08, hat_mod=1, kickset=("C", "B", "C", "C"))
tepinme_alkis(58, 12, 0.42, alkis=False)
bas(58, 12, 1.08)
nefesli_stab(58, 12, 0.95)
nefesli_ezgi(58, 12, 0.75)
nefesli_ezgi(62, 8, 0.30, okt=12)
padlar(58, 12, 0.48)

for b in [58, 62, 66]:
    tek("Gel_lan", b, 0, 0, 1.0, -0.15, 0.20, dly=SPB * 0.5)
    koro("AYNEN", b, 8, 0, 1.12, n=13, rev=0.30)
    tek("Bu_kim", b + 1, 0, 0, 1.0, 0.15, 0.20, tel=True)
    koro("Kanka", b + 1, 8, 0, 1.18, n=14, rev=0.30)
    koro("SOLDERBOY", b + 2, 0, 0, 1.10, n=12, rev=0.32)
    koro("YAAA", b + 3, 8, 0, 1.05, n=12)

# kadro ezgiyi hep beraber soyluyor
for i in [58, 62, 66]:
    koro_nota("Orbe", 67, i, 4, 0.42, n=6, slot=3)
    koro_nota("Orbe", 63, i + 1, 4, 0.40, n=6, slot=3)
koro("Mustafa", 60, 8, 0, 0.95, n=10)
koro("Orospi", 65, 0, 0, 1.05, n=12, rev=0.26)
koro("Anan", 68, 8, 0, 1.05, n=12, rev=0.26)
tek("Soktum", 69, 0, 0, 0.95, 0.0, 0.24, drive=1.4)
mix.add("fx", M.islik(1.1), T(61, 8), 0.45, 0.5)
mix.add("fx", M.downlifter(2.0), T(69, 8), 0.52)

# ---------------------------------------------------------------- 9. CIKIS (70-75)
tribun(70, 7, 1.5)
padlar(70, 6, 0.65, 1100)
tepinme_alkis(70, 4, 0.75)
nefesli_stab(70, 2, 0.40)

koro("Tamam", 70, 0, 0, 1.0, n=11, rev=0.45)
koro("Aynen", 71, 4, 0, 1.0, n=12, rev=0.48)
tek("Yok_ki", 72, 0, 0, 0.80, 0.25, 0.45)
tek("Bir_daha", 72, 8, 0, 0.85, -0.22, 0.45, dly=SPB * 0.75)
for i, (b, s, m) in enumerate([(73, 0, 67), (73, 8, 63), (74, 0, 60)]):
    mix.add("mu", M.bell(m, 3.4), T(b, s), 0.30, pan=(-1) ** i * 0.3)
tek("Bu_kim", 73, 8, 0, 0.95, -0.10, 0.55, tel=True, dly=SPB * 0.75)
koro("Kanka", 74, 4, 0, 0.90, n=10, rev=0.55)
tek("Aynen", 75, 4, -3, 0.55, 0.0, 0.65)


# ================================================================ MIKS
print("bar:", BARS, " sure: %.1f sn" % (BARS * BAR))

dr, ba, mu, vo, ko, fx = (mix.get(k) for k in ["dr", "ba", "mu", "vo", "ko", "fx"])
KICKS = sorted(set(round(k, 4) for k in KICKS))

ba = M.sidechain(ba, KICKS, 0.66, 0.005, 0.19)
mu = M.sidechain(mu, KICKS, 0.30, 0.006, 0.16)
vo = M.sidechain(vo, KICKS, 0.18, 0.006, 0.14)
ko = M.sidechain(ko, KICKS, 0.20, 0.006, 0.14)
fx = M.sidechain(fx, KICKS, 0.22, 0.006, 0.16)

mu = M.widen(mu, 17)
ko = M.widen(ko, 21)
vo = M.widen(vo, 9)

for i in range(2):
    ba[:, i] = M.hp(ba[:, i], 26, 2)
    mu[:, i] = M.hp(mu[:, i], 150, 2)
    vo[:, i] = M.hp(vo[:, i], 105, 2)
    vo[:, i] = M.peakeq(vo[:, i], 2800, 4.0, 1.0)
    ko[:, i] = M.hp(ko[:, i], 115, 2)
    ko[:, i] = M.peakeq(ko[:, i], 2400, 3.5, 0.9)
    ko[:, i] = M.peakeq(ko[:, i], 420, -2.5, 1.0)
    fx[:, i] = M.hp(fx[:, i], 95, 2)
    dr[:, i] = M.peakeq(dr[:, i], 6000, 2.0, 0.9)

dr = M.comp(dr, 0.55, 2.2, 0.010, 0.13, 1.02)
vo = M.comp(vo, 0.34, 3.0, 0.006, 0.10, 1.16)
ko = M.comp(ko, 0.30, 3.4, 0.006, 0.11, 1.22)

G = dict(dr=0.50, ba=0.44, mu=0.85, vo=0.72, ko=0.62, fx=0.50)
_a, _b = int(T(12) * SR), int(T(24) * SR)
print("  stem RMS (NAKARAT 1):")
for _k, _v in [("dr", dr), ("ba", ba), ("mu", mu), ("vo", vo), ("ko", ko), ("fx", fx)]:
    _r = np.sqrt((_v[_a:_b] ** 2).mean()) * G[_k]
    print("    %-3s %6.1f dB" % (_k, 20 * np.log10(max(_r, 1e-9))))

MASTER = float(os.environ.get("MASTER", 1.9))
y = (dr * G["dr"] + ba * G["ba"] + mu * G["mu"] + vo * G["vo"]
     + ko * G["ko"] + fx * G["fx"]) * MASTER

for i in range(2):
    y[:, i] = M.hp(y[:, i], 28, 2)
    y[:, i] = M.peakeq(y[:, i], 68, 1.2, 0.8)
    y[:, i] = M.peakeq(y[:, i], 320, -1.8, 1.0)
    y[:, i] = M.peakeq(y[:, i], 1600, 1.8, 0.8)
    y[:, i] = M.peakeq(y[:, i], 3300, 3.0, 0.9)
    y[:, i] = M.shelf_hi(y[:, i], 6000, 4.5)

ham = y.copy()
y = M.comp(y, 0.50, 2.4, 0.012, 0.18, 1.0)
print("  komp GR: %.1f dB" % M.gr_db(ham, y))
y = M.sat(y * 1.01, 0.85)
on = y.copy()
y = M.limit(y, 0.95)
print("  limiter GR: %.1f dB" % M.gr_db(on, y))

fn = int(3.5 * SR)
y[-fn:] *= np.linspace(1, 0, fn)[:, None]

out = os.path.join(HERE, "efebot_kadro.wav")
M.yaz(out, y)
print("yazildi:", out, y.shape, "peak %.3f rms %.4f"
      % (float(np.abs(y).max()), float(np.sqrt((y ** 2).mean()))))

print("\n--- klip kullanimi ---")
for k, v in sorted(KULLANIM.items(), key=lambda kv: -kv[1]):
    print("%3dx  %s" % (v, k))
eksik = [k for k, v in KULLANIM.items() if v == 0]
print("KULLANILMAYAN:", eksik if eksik else "yok - hepsi sarkida")
