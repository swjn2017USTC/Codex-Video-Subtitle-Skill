"""Offline speech passes. All times are absolute half-open intervals in ms."""
import argparse, hashlib, json, os, time, wave, sys, fcntl
from pathlib import Path
import numpy as np
from models import root,pins
os.environ.update(HF_HUB_OFFLINE="1",TRANSFORMERS_OFFLINE="1")
models = dict(zip(('p','w'),pins))
def digest(path):
    with open(path,'rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def put(path,value):
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_name(path.name+'.tmp')
    tmp.write_text(json.dumps(value,ensure_ascii=False,default=float)+'\n')
    tmp.replace(path)
def load(p):return json.loads(p.read_text())
def existing(p,sig):
    try:
        x=load(p)
        return x if x.get("sig")==sig else None
    except (ValueError,OSError):return None
def speech(x,length):
    from silero_vad_lite import SileroVAD
    vad=SileroVAD(16000)
    size=vad.window_size_samples
    probs=np.array([vad.process(y.tobytes()) for y in x[:len(x)//size*size].reshape((-1,size))])
    indices=np.nonzero(probs>.42)[0]
    windows=[]
    for arr in np.split(indices,np.nonzero(np.diff(indices)>9)[0]+1):
        if len(arr)<4:continue
        windows.append([int(arr[0])*size//16,min(length,int(arr[-1]+1)*size//16)])
    return windows
def cuts(length,spans):
    gaps=[(a,b) for (_,a),(b,_) in zip([[0,0]]+spans,spans+[[length,length]]) if b-a>=320]
    at=0
    while length-at>120000:
        aim=at+95000
        choices=[(abs(m-aim)-min(b-a,2000)*4,m) for a,b in gaps if abs((m:=(a+b)//2)-aim)<16000]
        end=min(choices)[1] if choices else aim
        yield at,end
        at=end
    yield at,length
def pilot(length):
    if length<320000:return [(0,min(length,90000))]
    return [(min(256000,length//14),min(256000,length//14)+88000),(length//80*40-36000,length//80*40+36000),(length//40*40-213080,length//40*40-137080)]
def decode(engine,model,x,base,lang):
    import mlx.core as mx
    words=[]
    if engine=='p':
        from parakeet_mlx.audio import get_logmel
        res=model.generate(get_logmel(mx.array(x,dtype=mx.float32),model.preprocessor_config).astype(mx.bfloat16))[0]
        for t in res.tokens:
            s=base+round(t.start*1000)
            e=base+round(t.end*1000)
            item=[s,max(e,s+40),t.text.strip(),round(float(t.confidence),3)]
            if not words or t.text.startswith((' ','▁')):words.append(item)
            else:
                words[-1][1]=max(words[-1][1],item[1])
                words[-1][2]+=item[2]
                words[-1][3]=min(item[3],words[-1][3])
        raw=[[round(t.start*1000)+base,round(t.end*1000)+base,t.text] for t in res.sentences]
    else:
        import mlx_whisper
        res=mlx_whisper.transcribe(x,path_or_hf_repo=str(root/models[engine]),language=lang,task='transcribe',
            word_timestamps=True,temperature=0.,verbose=None,condition_on_previous_text=False,hallucination_silence_threshold=2.0)
        raw=[]
        for seg in res['segments']:
            raw.append([base+round(seg['start']*1000),base+round(seg['end']*1000),seg['text'],round(seg['no_speech_prob'],4)])
            for w in seg['words']:
                words.append([base+round(w['start']*1000),base+round(w['end']*1000),w['word'].strip(),round(float(w['probability']),3)])
    mx.clear_cache()
    return raw,[w for w in words if w[2]]
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('film',type=Path)
    p.add_argument('engine',choices=['vad','p','w'])
    p.add_argument('--mode',choices=['pilot','main','both','retry'],default='both')
    p.add_argument('--lang')
    a=p.parse_args()
    a.lang=a.lang or load(a.film/'manifest.json')['language']
    audio=a.film/'work/audio.wav'
    out=a.film/'work/asr'
    out.mkdir(exist_ok=True,parents=True)
    lock=(out/'.lock').open('a')
    fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    with wave.open(str(audio),'rb') as f:
        assert (f.getsampwidth(),f.getnchannels(),f.getframerate())==(2,1,16000)
        x=np.frombuffer(f.readframes(f.getnframes()),dtype='<i2').astype(np.float32)/32768.
    length=len(x)//16
    key=digest(audio)
    timeline=out/'timeline.json'
    grid=existing(timeline,key)
    if not grid:
        spans=speech(x,length)
        grid=dict(sig=key,ms=length,spans=spans,main=list(cuts(length,spans)),pilot=pilot(length))
        put(timeline,grid)
    print('PCM',key,length,'ms',len(grid['spans']),'regions',len(grid['main']),'chunks')
    if a.engine=='vad':return
    if a.mode=='retry' and not (out/'retry.json').exists():
        put(out/'retry.json',[[i,min(i+47500,length)] for i in range(0,length,47500)])
    model=None
    for mode in (['pilot','main'] if a.mode=='both' else [a.mode]):
        ranges=load(out/'retry.json') if mode=='retry' else grid[mode]
        import efficiency
        hits=0
        version=os.getenv('FILM_VERSION')
        rolling=os.getenv('FILM_ROLLING')=='1' and mode=='main' and a.engine=='w'
        if rolling:
            from flow import Rolling
            ready=Rolling(a.film)
        for i,(lo,hi) in enumerate(ranges):
            if rolling and i:ready.advance(i,lo)
            path=out/mode/a.engine/f'{i:03}.json'
            left,right=max(0,lo-1840),min(length,hi+1840)
            sig=[key,a.lang,lo,hi,left,right,pins[models[a.engine]],'1']
            cached=existing(path,sig)
            if cached and 'words' in cached and 'raw' in cached:
                hits+=1
                continue
            start=time.time()
            if a.engine=='p' and model is None:
                from parakeet_mlx import from_pretrained
                model=from_pretrained(str(root/models[a.engine]))
            raw,words=decode(a.engine,model,x[left*16:right*16],left,a.lang)
            core=[w for w in words if lo<=(w[0]+w[1])*.5<hi]
            elapsed=round(time.time()-start,2)
            print(mode,a.engine,i,lo,hi,len(core),'words',elapsed,'s',(' '.join(w[2] for w in core)[:120] if mode=='pilot' else ''))
            if mode=='pilot' and a.lang=='ru' and core and not any('а'<=c.lower()<='я' for w in core for c in w[2]):
                print('WARNING: check language of sample')
            put(path,dict(sig=sig,start=lo,end=hi,raw=raw,words=words,elapsed=elapsed))
        if version:
            with efficiency.span(a.film,version,'cache-asr-'+mode+'-'+a.engine,hits=hits,misses=len(ranges)-hits):pass
if __name__=='__main__':main()
