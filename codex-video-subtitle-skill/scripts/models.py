"""Fetch the two pinned MLX models and verify LFS checksums."""
from pathlib import Path
import json, subprocess, hashlib, concurrent.futures, os, time, sys
from film import WORKSPACE
root=WORKSPACE/'models'
pins={'parakeet-tdt-0.6b-v3':'ed2b7e8c15f9aaa0b5772e2efb986255eaef7e15','whisper-large-v3-mlx':'49e6aa286ad60c14352c404340ded53710378a11'}
def fetch(url,dest):
    for attempt in range(4):
        result=subprocess.run(['curl','-q','-fsSL','--proto','=https','--connect-timeout','20','--speed-limit','1024','--speed-time','50','--retry','2','-C','-','-o',str(dest),url])
        if not result.returncode:return
        time.sleep(attempt+1)
    raise RuntimeError(dest.name+' download failed')
def get(model):
    (root/model).mkdir(parents=True,exist_ok=True)
    meta=root/(model+'.info.json')
    if not meta.exists():fetch('https://huggingface.co/api/models/mlx-community/'+model+'/revision/'+pins[model]+'?blobs=true',meta)
    info=json.loads(meta.read_text())
    if info['sha']!=pins[model]:raise ValueError('revision changed')
    for f in sorted(info['siblings'],key=lambda f:f.get('size',0)):
        name=f['rfilename']
        if name not in ('config.json','weights.npz','model.safetensors','tokenizer.model','tokenizer.vocab','vocab.txt'):continue
        path=root/model/name
        part=path.with_suffix(path.suffix+'.partial')
        if not path.is_file():
            print('Downloading',model,name,flush=True)
            if not part.is_file() or part.stat().st_size!=f['size']:
                fetch('https://huggingface.co/mlx-community/'+model+'/resolve/'+pins[model]+'/'+name,part)
        else:part=path
        if part.stat().st_size!=f['size']:raise ValueError('size mismatch '+name)
        if f.get('lfs'):
            digest=hashlib.sha256()
            with part.open('rb') as fd:
                for buf in iter(lambda:fd.read(1024*1024),b''):digest.update(buf)
            if digest.hexdigest()!=f['lfs']['sha256']:raise ValueError(name+' SHA mismatch')
        if part!=path:part.replace(path)
        print('Verified',path,flush=True)
if __name__=='__main__':
    with concurrent.futures.ThreadPoolExecutor(2) as pool:list(pool.map(get,pins))
