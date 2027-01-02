"""Packet timing, bitstream preservation, subtitle extraction, full decoder and sample-frame checks."""
from film import *
from encode import segmented
from render import FF
import numpy as np,pysubs2,concurrent.futures
from collections import Counter
def streams(path,indices,*,av1_td=None):
    args=['ffmpeg','-v','error','-nostdin','-i',path]
    for idx in indices:args+=['-map','0:'+str(idx)]
    args+=['-c','copy']
    if av1_td:
        assert av1_td in ('insert','remove')
        args+=['-bsf:v','av1_metadata=td='+av1_td]
    raw=subprocess.check_output(args+['-f','streamhash','-hash','sha256','-'],text=True)
    return [s.strip().split('=')[-1] for s in raw.strip().splitlines()]
def pts(path,index):
    data=subprocess.check_output(['ffprobe','-v','error','-select_streams',str(index),'-show_entries','packet=pts_time','-of','csv=p=0',path])
    return np.sort(np.fromiter((float(n.partition(b',')[0]) for n in data.splitlines() if n[:1] in b'-0123456789' and n),dtype=float))
def compare_pts(target,source):
    assert len(target)==len(source)>0,(len(target),len(source))
    err=np.abs(source-target)*1000
    assert err.max()<=1.05,err.max()
    return dict(packets=len(target),start=float(target[0]),last=float(target[-1]),max_ms=round(float(err.max()),4))
def decode_stats(file):
    # A 24 fps null sink rounds two distinct timestamps near a cut to the same tick.
    # Do not add or drop pictures during validation. Check the actual decoded count too.
    t=time.monotonic()
    accel=[]
    if sys.platform=='darwin' and os.environ.get('FILM_AV1_VT')=='1':
        vs=track(probe(file),'video')
        if (vs.get('codec_name'),vs.get('width'),vs.get('height'))==('av1',3840,2160):
            accel=['-hwaccel','videotoolbox','-hwaccel_output_format','videotoolbox_vld','-c:v','av1']
    cmd=['ffmpeg','-v','error','-xerror','-nostdin',*accel,'-i',file,'-map','0:v:0','-map','0:a:0',
         '-fps_mode:v','passthrough','-enc_time_base:v','1:1000000','-progress','pipe:1','-f','null','-']
    res=subprocess.run(cmd,capture_output=True)
    if res.returncode or res.stderr.strip():raise ValueError((file,res.returncode,res.stderr[-400:]))
    stats=dict(line.split(b'=',1) for line in res.stdout.splitlines() if b'=' in line)
    if stats.get(b'progress')!=b'end' or int(stats.get(b'frame',0))<=0:raise ValueError((file,stats))
    return dict(seconds=round(time.monotonic()-t,2),frames=int(stats[b'frame']),full=True,
                decoder='av1-videotoolbox' if accel else 'ffmpeg-default')
def decode(file):
    return decode_stats(file)['seconds']
def cache_decode(path,cache):
    key=sha(path)
    receipt=cache/f'decode-{key}.json'
    old=read(receipt) if receipt.exists() else {}
    if old.get('sha256')!=key or not old.get('full') or not old.get('frames'):
        write(receipt,dict(sha256=key,**decode_stats(path)))
    return read(receipt)
def embedded(soft,dest,info):
    sub=[i for i in info['streams'] if i['codec_type']=='subtitle']
    fonts=[i for i in info['streams'] if i['codec_type']=='attachment']
    assert len(fonts)==3 and len(sub)==4
    assert [s['disposition']['default'] for s in sub]==[1,0,0,0]
    assert all(s['codec_name']=='ass' for s in sub)
    titles=[]
    for i,j in enumerate(sub):
        title=j['tags']['title']
        titles.append(title)
        s=pysubs2.load(str(dest/'subtitles'/(title+'.ass')),encoding='utf-8')
        text=subprocess.check_output(['ffmpeg','-v','error','-i',soft,'-map',f'0:s:{i}','-c:s','copy','-f','ass','-'],text=True)
        parsed=pysubs2.SSAFile.from_string(text,format_='ass')
        assert len(s)==len(parsed) and all((a.start,a.end,a.style,a.text)==(b.start,b.end,b.style,b.text) for a,b in zip(s,parsed)),title
    assert len(set(titles))==4
    for i,font in enumerate(fonts):
        data=subprocess.check_output(['ffmpeg','-loglevel','error',f'-dump_attachment:t:{i}','pipe:1','-i',soft,'-map','0:v:0','-frames:v','0','-f','null','-'])
        fn=font['tags']['filename']
        assert Path(fn).name==fn and (dest/'subtitles/fonts'/fn).read_bytes()==data,fn
    return titles
def media_checks(p,dest,soft,hard):
    cache=p/'work/verify'
    cache.mkdir(parents=True,exist_ok=True)
    # Decode both files fully while inspecting packet clocks and bitstreams.
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        jobs={f:pool.submit(cache_decode,f,cache) for f in (soft,hard)}
        return check_payload(p,dest,soft,hard,jobs)
def check_payload(p,dest,soft,hard,jobs):
    m,v,a=media(p)
    cache=p/'work/verify'
    cache.mkdir(parents=True,exist_ok=True)
    out={}
    vi=m['video']['index'];ai=m['audio']['index']
    video=pts(v,vi);audio=pts(a,ai)
    if segmented(m):
        assert len(video)*40==m['video']['ms'] and np.max(np.abs(np.diff(video)-.04))<.0001
    originals=[streams(v,[vi])[0],streams(a,[ai])[0]]
    out['source_stream_sha256']=originals
    for file in [soft,hard]:
        info=probe(file)
        vs=track(info,'video');au=track(info,'audio')
        assert all(vs[x]==m['video'][x] for x in ('width','height'))
        assert all(au[x]==m['audio'][x] for x in ('channels','sample_rate'))
        assert abs(float(info['format']['duration'])*1000-max(m[k]['ms'] for k in ['video','audio']))<120
        h=streams(file,[vs['index'],au['index']])
        at={}
        if file==soft or m['audio']['codec_name']=='aac':
            assert h[1]==originals[1],h
            at=compare_pts(pts(file,au['index']),audio)
        if file==soft:
            assert vs['codec_name']==m['video']['codec_name']
            if vs['codec_name']=='av1' and h[0]!=originals[0]:
                # Matroska strips the optional temporal delimiter. Prove the
                # transformation in both directions against the unfiltered hashes.
                restored=streams(soft,[vs['index']],av1_td='insert')[0]
                stripped=streams(v,[vi],av1_td='remove')[0]
                assert restored==originals[0] and stripped==h[0]
                out['av1_temporal_delimiter']={'restored_sha256':restored,'stripped_sha256':stripped}
            else:
                assert h[0]==originals[0]
            out['tracks']=embedded(file,dest,info)
        else:
            assert vs['codec_name']=='h264' and not any(s['codec_type']=='subtitle' for s in info['streams'])
        out[file.suffix[1:]]=dict(video=vs['codec_name'],audio=au['codec_name'],duration=float(info['format']['duration']),bytes=file.stat().st_size,
             video_pts=compare_pts(pts(file,vs['index']),video),audio_pts=at,stream_sha256=h,decode=jobs[file].result())
        decoded=out[file.suffix[1:]]["decode"]["frames"]
        assert decoded==len(video),(file,decoded,len(video))
    return out
def read_frames(f,t,n,width,height,idx=0):
    raw=subprocess.check_output(['ffmpeg','-v','error','-nostdin','-ss',f'{t/1000:.6f}','-i',f,'-map','0:'+str(idx),'-frames:v',str(n),'-fps_mode','passthrough','-enc_time_base:v','1:1000000','-pix_fmt','gray','-f','rawvideo','-'])
    return np.frombuffer(raw,dtype=np.uint8).reshape(n,height,width)
def transitions(v,hard,m,events):
    """Use isolated entry/exit boundaries. Count high-contrast luma changes against the source."""
    times=None
    if not segmented(m):
        times=pts(v,m['video']['index'])*1000
        shifts=[float(probe(f)['format'].get('start_time',0))*1000 for f in (v,hard)]
    def boundary(t):
        if times is None:return [t-80]*2
        k=int(np.searchsorted(times,t))
        if not 3<=k<len(times)-1 or min(t-times[k-1],times[k]-t)<1.5:return []
        return [float((times[k-3]+times[k-2])/2)-shift for shift in shifts]
    ds=[d for d in events if d['kind']=='dialogue']
    w=m['video']['width'];h=m['video']['height']
    clips=[]
    used=set()
    for f in (.05,.49,.96):
        candidates=[(i,e) for i,e in enumerate(ds) if i not in used and 0<i<len(ds)-1 and e['start']-ds[i-1]['end']>=120 and ds[i+1]['start']-e['end']>=120 and len(e['zh'])>=4 and boundary(e['start']) and boundary(e['end'])]
        if not candidates:break
        i,e=min(candidates,key=lambda it:abs(it[1]['start']-m['video']['ms']*f))
        used.add(i)
        for point in ['start','end']:
            start,target=boundary(e[point])
            a=read_frames(v,start,4,w,h,m['video']['index'])[:,int(.79*h):,:].astype('i2')
            b=read_frames(hard,target,4,w,h)[:,int(.79*h):,:].astype('i2')
            changes=(np.abs(a-b)>58).sum(axis=(1,2))
            before,after=changes[:2].mean(),changes[2:].mean()
            visible,empty=(after,before) if point=='start' else (before,after)
            assert visible>max(empty*3,w*h*.00055),(e['id'],point,changes)
            clips.append(dict(id=e['id'],point=point,ms=e[point],differences=changes.tolist()))
    return clips
if __name__=='__main__':
    dest=Path(sys.argv[1]).resolve()
    f=next(dest.glob('*.mkv'))
    print(embedded(f,dest,probe(f)))
