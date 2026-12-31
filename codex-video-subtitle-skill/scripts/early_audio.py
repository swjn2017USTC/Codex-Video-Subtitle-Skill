"""Prepare speech in advance when the matching video is still transferring."""
from film import *
from flow import launch,DUAL
def ready(p,src,lang):
    with lock(p,'prepare'):
        for name in ('source','work'):
            (p/name).mkdir(exist_ok=True)
        asset,info=archive(src.resolve(strict=True),p)
        audio=track(info,'audio')
        assert len([s for s in info['streams'] if s['codec_type']=='audio'])==1
        i=audio['index']
        m=p/'manifest.json'
        if m.exists():
            stored=read(m)
            if not (stored['language']==lang and stored['audio']['sha256']==asset['sha256'] and stored['audio']['index']==i):
                raise ValueError('音频与已登记的影片不一致')
        wav=p/'work/audio.wav'
        pcm=p/'work/pcm.json'
        if wav.exists():
            if read(pcm)!=dict(audio=asset['sha256'],stream=i,pcm=sha(wav)):raise ValueError('旧音频证据不符')
            return
        temp=wav.with_suffix('.partial.wav')
        subprocess.run(['ffmpeg','-nostdin','-v','error','-xerror','-y','-i',p/asset['path'],'-map','0:'+str(i),'-vn','-ac','1','-ar','16000','-c:a','pcm_s16le',temp],check=True)
        temp.replace(wav)
        write(pcm,dict(audio=asset['sha256'],stream=i,pcm=sha(wav)))
if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('film',type=Path)
    ap.add_argument('source',type=Path)
    ap.add_argument('--lang',required=True)
    ap.add_argument('--engine',choices=['p','w'],required=True)
    a=ap.parse_args()
    p=a.film.resolve()
    if a.engine=='p' and a.lang not in DUAL:raise ValueError(a.lang)
    ready(p,a.source,a.lang)
    with lock(p,'speech'):
        profile=dict(main='p' if a.lang in DUAL else 'w',retry='p' if a.lang in DUAL else 'w',other='w')
        dest=p/'work/asr/profile.json'
        if dest.exists() and profile!=read(dest):raise ValueError('识别配置不一致')
        write(dest,profile)
        launch('asr',p,a.engine,'--lang',a.lang)
        if a.engine==profile['retry']:launch('asr',p,a.engine,'--mode','retry','--lang',a.lang)
