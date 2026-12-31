"""Cut lossless-in-time test passages with relative subtitle clocks, using original full-length evidence."""
from film import *
from render import render,muxcmd,burncmd,FF
from submit import verified
from cues import frame
def draft(p):
    items=lines(p/'work/cues.jsonl')
    ret=[]
    for b in sorted((p/'work/draft').glob('*.tsv')):
        rows=verified(p,b.stem,'draft')['draft'][1]
        for c in items:
            if c['batch']!=b.stem:continue
            zh,ru,_,_=rows[int(c['id'][1:])]
            if zh=='[SKIP]':continue
            d=dict(c,ru=ru,zh=zh)
            d['end']=min(d['end'],d['start']+frame(min(6200,max(1200,len(ru)*115))))
            ret.append(d)
    screen=p/'work/screen/events.jsonl'
    if screen.exists():ret+=[dict(e,kind='screen') for e in lines(screen)]
    return ret
def pilot(p,index,events,interval):
    lo,hi=interval
    dest=(p/'work/pilot'/index).resolve()
    dest.mkdir(exist_ok=True,parents=True)
    m,v,a=media(p,False)
    v=v.resolve();a=a.resolve()
    rows=[]
    for e in events:
        if e['start']>=hi-80 or e['end']<=lo+80:continue
        rows.append(dict(e,start=max(0,e['start']-lo),end=min(hi-lo,e['end']-lo)))
    if not rows:raise ValueError('样段无字幕')
    write(dest/'slice.json',dict(origin_ms=lo,end_ms=hi,ids=[e['id'] for e in rows]))
    run=lambda cmd:subprocess.run(cmd,check=True,cwd=dest,stdout=subprocess.DEVNULL,stderr=log)
    start=time.time()
    with (dest/'build.log').open('wb') as log:
        subs,font=render(rows,dest/'subtitles',m)
        clip=dest/'clip.mkv'
        if not clip.exists():
            run(['ffmpeg','-y','-nostdin','-ss',str(lo/1000),'-i',v,'-ss',str(lo/1000),'-i',a,'-t',str((hi-lo)/1000),'-map','0:'+str(m['video']['index']),'-map','1:'+str(m['audio']['index']),'-c:v','libx264','-crf','15','-preset','veryfast','-c:a','aac','-b:a','192k','-af','asetpts=PTS-STARTPTS',dest/'partial.mkv'])
            (dest/'partial.mkv').replace(clip)
        m['audio']['index']=1;m['video']['index']=0
        hard=dest/'hard.mp4';soft=dest/'soft.mkv'
        run(muxcmd(m,clip,clip,subs,font,soft))
        run(burncmd(m,clip,clip,hard))
        for video in (hard,soft):
            run(['ffmpeg','-v','error','-xerror','-i',video,'-map','0:v:0','-map','0:a:0','-f','null','-'])
        for k,f in enumerate([rows[0],max(rows,key=lambda e:len(e['zh'])),rows[-1]]):
            run(['ffmpeg','-v','error','-y','-ss',str((f['start']+f['end'])/2000),'-i',hard,'-frames:v','1','-vf','scale=800:-2','-q:v','2',dest/f'{k}.jpg'])
        write(dest/'result.json',dict(start=lo,end=hi,elapsed=time.time()-start,events=len(rows),soft=probe(soft)['format'],hard=probe(hard)['format']))
    print(index,len(rows),round(time.time()-start,1),'seconds')
if __name__=='__main__':
    p=Path(sys.argv[1]).resolve()
    events=lines(p/'work/events.jsonl') if (p/'work/events.jsonl').is_file() else (lines(p/'work/preview-events.jsonl') if (p/'work/preview-events.jsonl').exists() else draft(p))
    intervals=read(p/'work/asr/timeline.json')['pilot']
    for num in sys.argv[2:]:
        pilot(p,num,events,intervals[int(num)])
