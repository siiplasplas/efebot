import sys
import subprocess, os, glob, numpy as np, soundfile as sf, json

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: E402

SRC = str(paths.AUDIO)
OUT = "wav"
os.makedirs(OUT, exist_ok=True)
SR = 44100

skip = {"manifest - Hileli _ Special Dance Video.mp3", "manifest daha iyi.mp3"}
dupes = {"Ananı sikiyim_1.mp3","Bak._1.mp3","Bu kim__1.mp3","Hayır_1.mp3","Mustafa_1.mp3","Orospi çocuğu_1.mp3"}

files = [f for f in sorted(os.listdir(SRC)) if f.lower().endswith(".mp3") and f not in skip and f not in dupes]

def load(p):
    r = subprocess.run(["ffmpeg","-v","error","-i",p,"-ac","1","-ar",str(SR),"-f","f32le","-"],
                       capture_output=True)
    return np.frombuffer(r.stdout, dtype=np.float32).astype(np.float64)

def trim(x, thr_db=-42, pad=0.02):
    if len(x)==0: return x,0,0
    w = int(0.010*SR)
    n = len(x)//w
    e = np.array([np.sqrt(np.mean(x[i*w:(i+1)*w]**2)+1e-12) for i in range(n)])
    peak = e.max()
    thr = peak * (10**(thr_db/20))
    idx = np.where(e>thr)[0]
    if len(idx)==0: return x,0,len(x)
    a = max(0, int((idx[0]*w) - pad*SR)); b = min(len(x), int(((idx[-1]+1)*w) + pad*SR))
    return x[a:b], a, b

def f0(x):
    # autocorrelation pitch on the loudest 60ms voiced chunk
    if len(x) < 2048: return 0
    w = int(0.06*SR)
    best=None; bestE=0
    for i in range(0, len(x)-w, w//2):
        seg = x[i:i+w]; E=np.sqrt(np.mean(seg**2))
        if E>bestE: bestE=E; best=seg
    if best is None: return 0
    seg = best - best.mean()
    seg *= np.hanning(len(seg))
    ac = np.correlate(seg, seg, 'full')[len(seg)-1:]
    ac /= (ac[0]+1e-12)
    lo, hi = int(SR/400), int(SR/60)
    if hi>=len(ac): hi=len(ac)-1
    reg = ac[lo:hi]
    if len(reg)==0: return 0
    k = int(np.argmax(reg))+lo
    return SR/k if reg.max()>0.25 else 0

info=[]
for f in files:
    x = load(os.path.join(SRC,f))
    if x.size==0: 
        print("BOŞ:", f); continue
    t,_,_ = trim(x)
    p = np.abs(t).max()+1e-9
    t = t / p * 0.97
    name = os.path.splitext(f)[0]
    key = name.replace(" ","_").replace(".","").replace("?","").replace("_","_")
    sf.write(os.path.join(OUT, f"{key}.wav"), t.astype(np.float32), SR)
    hz = f0(t)
    midi = 69+12*np.log2(hz/440) if hz>0 else 0
    info.append(dict(file=f, key=key, ham=round(len(x)/SR,3), sure=round(len(t)/SR,3),
                     hz=round(hz,1), midi=round(midi,1)))

for i in sorted(info, key=lambda d:d["sure"]):
    print(f'{i["sure"]:5.2f}s  f0={i["hz"]:6.1f}Hz midi={i["midi"]:5.1f}  {i["file"]}')
json.dump(info, open("info.json","w",encoding="utf-8"), ensure_ascii=False, indent=1)
