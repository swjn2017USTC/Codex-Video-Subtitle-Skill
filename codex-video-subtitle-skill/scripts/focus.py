"""Local alternate short-window passes. Arguments are start-end positions in ms."""
from film import *
import wave
import numpy as np
from asr import decode,root,models,pins
def focus(p,ranges,engines):
    m=read(p/'manifest.json')
    key=sha(p/'work/audio.wav')
    for e in engines:
        model=None
        assert e in ('p','w')
        with wave.open(str(p/'work/audio.wav'),'rb') as w:
            for pair in ranges:
                a,b=map(int,pair.split('-'))
                assert 0<=a<b<=w.getnframes()//16
                dest=p/'work/asr/focus'/e/(pair+'.json')
                sig=[key,m['language'],a,b,pins[models[e]],'peak-0.85']
                if dest.exists() and read(dest).get('sig')==sig:
                    words=read(dest)['words']
                else:
                    if e=='p' and model is None:
                        from parakeet_mlx import from_pretrained
                        model=from_pretrained(str(root/models[e]))
                    w.setpos(a*16)
                    x=np.frombuffer(w.readframes((b-a)*16),dtype='<i2').astype(np.float32)/32768.
                    gain=min(15,.85/max(.001,float(np.abs(x).max())))
                    raw,words=decode(e,model,x*gain,a,m['language'])
                    write(dest,dict(sig=sig,gain=float(gain),raw=raw,words=words))
                print(pair,e,' '.join(v[2] for v in words),flush=True)
if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('film',type=Path)
    ap.add_argument('ranges',nargs='+')
    ap.add_argument('--engines',default='pw')
    a=ap.parse_args()
    with lock(a.film,'focus'):focus(a.film,a.ranges,a.engines)
