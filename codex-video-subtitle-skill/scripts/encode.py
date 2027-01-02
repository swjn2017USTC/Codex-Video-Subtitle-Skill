"""Encode verified 25 fps film sections. Content keys cover actual ASS lines and font source."""
from film import *
from assemble import assemble
from render import header,compose,render,FF,fontkey,burncmd,muxcmd
CHUNK=80000
PARAMS=['-fps_mode','passthrough','-c:v','h264_videotoolbox','-allow_sw','0','-q:v','76','-bf','0','-pix_fmt','yuv420p','-video_track_timescale','25000']
def valid(file,stamp,key):
    if not file.is_file() or not stamp.is_file():return False
    try:obj=read(stamp)
    except ValueError:return False
    return obj.get('key')==key and obj.get('sha256')==sha(file)
def part_ass(events,lo,hi,w):
    active=[dict(e,start=max(lo,e['start'])-lo,end=min(hi,e['end'])-lo) for e in events if e['start']<hi and e['end']>lo]
    return header(w)+''.join(compose(e,0,w)[0] for e in active)
def key_for(inputs,ass,lo,hi):
    return hashlib.sha256(json.dumps([inputs,ass,lo,hi,PARAMS],sort_keys=True).encode()).hexdigest()
def space(d,need=2**30):
    free=shutil.disk_usage(d).free
    if free<need:raise OSError('空间不足 '+str(free))
    return free
def segmented(m):
    s=m['video']
    return s['avg_frame_rate']=='25/1' and s['ms']%40==0 and not float(s.get('start_time',0))
def encode(p,m,v,events,font,until=None):
    video=m['video'];limit=video['ms'];w=round(1080*video['width']/video['height'])
    assert segmented(m)
    root=p/'work/parts';root.mkdir(exist_ok=True)
    sources=[video,fontkey(),sha(FF),sha(Path(__file__)),sha(ROOT/'scripts/render.py')]
    results=[]
    hits=0
    for i,lo in enumerate(range(0,limit,CHUNK)):
        hi=min(lo+CHUNK,limit)
        if until and hi>until:break
        dest=root/f'{i:03}';dest.mkdir(exist_ok=True)
        ass=part_ass(events,lo,hi,w)
        key=key_for(sources,ass,lo,hi)
        out=dest/'video.mp4';stamp=dest/'receipt.json'
        results.append((out,hi-lo))
        if valid(out,stamp,key):
            hits+=1
            continue
        free=space(p)
        t=time.time()
        write(dest/'video.ass',ass)
        fonts=dest/'fonts';fonts.mkdir(exist_ok=True)
        for f in font:shutil.copy2(f,fonts/f.name)
        count=(hi-lo)//40
        tmp=dest/'new.mp4'
        cmd=[FF,'-loglevel','info','-nostdin','-y','-ss',f'{lo/1000:.3f}','-i',str(v),'-map','0:'+str(video['index']),'-an','-map_metadata','-1','-vf','setpts=PTS-STARTPTS,ass=filename=video.ass:fontsdir=fonts','-frames:v',str(count),*PARAMS,tmp]
        log=dest/'encode.log'
        with log.open('wb') as f:subprocess.run(cmd,cwd=dest,check=True,stderr=f)
        info=track(probe(tmp),'video')
        assert int(info['nb_frames'])==count and int(info['duration_ts'])==count*1000 and float(info['start_time'])==0,info
        logtext=log.read_text(errors='replace')
        assert not any(s in logtext for s in ['Glyph 0x','Error while','failed to load']),dest
        elapsed=time.time()-t
        tmp.replace(out)
        write(stamp,dict(key=key,start=lo,end=hi,frames=count,sha256=sha(out),free=free,elapsed=elapsed))
        print('part',i,hi,'ms',round(elapsed,1),'s',flush=True)
    if os.getenv('FILM_VERSION'):
        import efficiency
        with efficiency.span(p,os.environ['FILM_VERSION'],'cache-segments',hits=hits,misses=len(results)-hits):pass
    return results
def export(p,dest,events):
    m,v,a=media(p)
    space(p,2**30+v.stat().st_size+a.stat().st_size)
    subs,font=render(events,dest/'subtitles',m)
    name=m['title']+'（'+str(m['year'])+'）'
    soft=dest/(name+'.mkv');hard=dest/(name+'.mp4')
    subprocess.run(muxcmd(m,v,a,subs,font,soft),check=True,cwd=dest)
    if segmented(m):
        parts=encode(p,m,v,events,font)
        root=p/'work/parts'
        write(root/'list.txt','ffconcat version 1.0\n'+''.join(f'file {f.parent.name}/video.mp4\nduration {dur/1000:.3f}\n' for f,dur in parts))
        cmd=['ffmpeg','-loglevel','warning','-nostdin','-y','-f','concat','-safe','1','-i',root/'list.txt','-i',a,'-map','0:v:0','-map','1:'+str(m['audio']['index']),'-map_metadata','-1','-c:v','copy','-c:a','copy' if m['audio']['codec_name']=='aac' else 'aac','-movflags','+faststart','-metadata','title='+m['title'],hard]
    else:cmd=burncmd(m,v,a,hard)
    with (p/'work/export.log').open('wb') as log:
        subprocess.run(cmd,check=True,cwd=dest,stderr=log)
    return soft,hard
def stage(p,until):
    m,v,a=media(p)
    if not segmented(m):raise ValueError('此片采用整段编码')
    events=assemble(p,True)
    subs,font=render(events,p/'work/preview/subtitles',m)
    jsonl(p/'work/preview-events.jsonl',events)
    encode(p,m,v,events,font,until)
if __name__=='__main__':
    p=Path(sys.argv[1]).resolve()
    with lock(p,'encode'):
        stage(p,int(sys.argv[2]) if len(sys.argv)>2 else None)
