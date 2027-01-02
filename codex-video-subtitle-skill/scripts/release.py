"""Stage and validate both videos, then atomically point current at the verified version."""
from film import *
from assemble import assemble
from render import fontkey,FF
from encode import export,segmented
from checks import media_checks,transitions
from audit import screen_check,check_speech,inspect_layout
import player,screen,efficiency

def verify(dest,records):
    for name,h in records.items():
        f=dest/name
        if not f.is_file() or f.is_symlink() or sha(f)!=h:return False
    return True

def hashes(dest,files=None):
    return {str(f.relative_to(dest)):sha(f) for f in sorted(dest.rglob('*') if files is None else files) if f.is_file() and f.name!='files.json' and not f.name.startswith('.')}

def fingerprint(p,files):
    return hashlib.sha256(json.dumps([sha(p/'manifest.json'),sha(p/'work/events.jsonl'),fontkey(),sha(FF),
        *[sha(ROOT/'scripts'/f) for f in files]],sort_keys=True).encode()).hexdigest()

def publish(base,dest,version):
    out=base/version
    if out.exists():raise FileExistsError(out)
    current=base/'current'
    if current.exists() and not current.is_symlink():raise ValueError('current 非快捷方式')
    dest.rename(out)
    temp=base/('.current-'+str(os.getpid()))
    temp.symlink_to(version,target_is_directory=True);temp.replace(current)
    return out

def snapshots(dest,hard,events,duration,custom=None):
    images=dest/'stills';images.mkdir(exist_ok=True)
    if custom:
        stamps=custom
        assert all(isinstance(t,(float,int)) and 0<=t<duration/1000 for t in stamps)
    else:
        stamps=[(e['start']+e['end'])/2000 for e in events[::max(1,len(events)//7)][:8]]
    for ss in stamps:
        path=images/(str(ss)+'.jpg')
        subprocess.run(['ffmpeg','-v','error','-nostdin','-y','-ss',str(ss),'-i',hard,'-frames:v','1','-q:v','2',path],check=True)
        assert path.stat().st_size>100
    return stamps

def release(p,num,commit=False):
    from reports import reports
    from recheck import require_ready
    from review_index import package
    version=f'v{num:03}'
    efficiency.require_quality(p,version)
    base=p/'deliveries';base.mkdir(exist_ok=True)
    dest=base/('.building-'+version)
    if (base/version).exists():raise FileExistsError('版本已经存在，须另选编号')
    dest.mkdir(exist_ok=True)
    m,v,a=media(p)
    print('checking events, sources and coverage',flush=True)
    if (p/'research/require-final.json').is_file():
        for b in read(p/'research/require-final.json'):assert (p/'work/final'/(b+'.tsv')).is_file(),b
    events=assemble(p)
    # Complete the content review even on a direct publish or a cached encode.
    rows,review=require_ready(p,version,events,(m,v,a))
    import allusions
    guide=allusions.prepare(p,m,events,version)
    speech=check_speech(p,events)
    print(speech,flush=True)
    screen.audit(p,p/'work/screen',v)
    scans=screen_check(p,events,m)
    files=['render.py','encode.py']
    exporter=export
    if not segmented(m):
        from timed import export as exporter
        files.append('timed.py')
    key=fingerprint(p,files)
    receipt=p/'work/verify'/(version+'-media.json')
    previous=read(receipt) if receipt.exists() else {}
    with efficiency.span(p,version,'export') as metric:
        if previous.get('key')==key and verify(dest,previous['hashes']):
            metric["hits"]=1
            soft,hard=[dest/x for x in previous['videos']]
            print('using verified export',flush=True)
        else:
            metric["misses"]=1
            print('exporting',flush=True)
            began=time.monotonic()
            soft,hard=exporter(p,dest,events)
            export_seconds=round(time.monotonic()-began,2)
            assert soft.exists() and hard.exists()
            write(receipt,dict(key=key,export_seconds=export_seconds,videos=[soft.name,hard.name],hashes=hashes(dest,[soft,hard,dest/'layout.jsonl',*(dest/'subtitles').rglob('*')])))
    alerts=inspect_layout(events,lines(dest/'layout.jsonl'),m)
    print('checking media, packets, tracks and fonts',flush=True)
    media_hashes=read(receipt)['hashes']
    pair=[media_hashes[f.name] for f in (soft,hard)]
    validated=p/'work/verify'/(version+'-validation.json')
    signature=dict(build=key,media=media_hashes,validator=fingerprint(p,['checks.py','film.py','release.py']))
    prior=read(validated) if validated.exists() else {}
    with efficiency.span(p,version,'validate') as metric:
        if prior.get('signature')==signature and all(prior['media'][a]['decode'].get('frames')==prior['media'][a]['video_pts']['packets'] for a in ('mkv','mp4')):
            metric["hits"]=1
            media_result,entries=prior['media'],prior['entries']
            assert [media_result[a]['decode']['sha256'] for a in ('mkv','mp4')]==pair
            print('media and validation inputs unchanged',flush=True)
        else:
            metric["misses"]=1
            media_result=media_checks(p,dest,soft,hard)
            print('checking entry, exit and player',flush=True)
            entries=transitions(v,hard,m,events)
            assert [media_result[a]['decode']['sha256'] for a in ('mkv','mp4')]==pair
            write(validated,dict(signature=signature,media=media_result,entries=entries))
    check=p/'work/verify'/(version+'-samples.json')
    old=read(check) if check.exists() else {}
    config=p/'research/proofs.json'
    custom=read(config) if config.exists() else {}
    with efficiency.span(p,version,'samples') as metric:
        if old.get('pair')==pair and old.get('config')==custom and old.get('iina',{}).get('ok') and verify(dest,old['stills']):
            metric["hits"]=1
            samples=old
        else:
            metric["misses"]=1
            stamps=snapshots(dest,hard,events,m['video']['ms'],custom.get('times'))
            try:
                iina=player.run(soft,hard,check.parent,custom.get('player',min(424,m['video']['ms']/2500)))
            except Exception as e:iina={'ok':False,'reason':str(e)}
            samples=dict(pair=pair,config=custom,iina=iina,times=stamps,stills=hashes(dest,(dest/'stills').glob('*.jpg')))
            write(check,samples)
    # Recheck upstream revisions after potentially long encoding.
    assert events==assemble(p) and key==fingerprint(p,files)
    assert verify(dest,read(receipt)['hashes'])
    if require_ready(p,version,events,(m,v,a))[1]!=review:
        raise ValueError('压制期间复核记录变动，请重新核对')
    package(p,dest,hard,m,version,rows)
    result=dict(version=version,recheck=review,export_seconds=read(receipt).get("export_seconds"),media=media_result,screen=scans,speech=speech,entries=entries,samples=samples,build=key,manifest=sha(p/'manifest.json'))
    result['guide']=allusions.render(dest,guide)
    reports(p,dest,events,alerts,m,result)
    if guide!=allusions.prepare(p,m,events,version) or read(dest/'research/guide.json')!=guide[0]:
        raise ValueError('制作期间典故导览资料变动，请核对后重新暂存')
    efficiency.report(p,version,dest)
    records=hashes(dest)
    write(dest/'files.json',dict(version=version,sha256=records))
    assert verify(dest,read(dest/'files.json')['sha256'])
    if commit:
        efficiency.require_quality(p,version)
        dest=publish(base,dest,version)
    print('published' if commit else 'staged',dest,flush=True)
    return dest

def main(argv=None):
    if not __debug__:raise RuntimeError('do not disable assertions')
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('film',type=Path)
    ap.add_argument('--version',type=int,required=True)
    ap.add_argument('--publish',action='store_true')
    ap.add_argument('--no-download-copy',action='store_true')
    args=ap.parse_args(argv)
    folder=args.film.resolve(strict=True)
    assert args.version>0
    with lock(folder,'release'),lock(folder,'encode'),lock(folder,'assembly'):
        release(folder,args.version,args.publish)
    if args.publish:
        from review_index import combine
        index=combine(folder)
        if index:print('分部复核索引',index)
        if not args.no_download_copy:
            from delivery import deliver
            deliver(folder,args.version)

if __name__=='__main__':main()
