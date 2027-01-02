"""Run local work in order, report explicit tasks to Codex and resume a checked release."""
from film import *
import concurrent.futures
import efficiency
DUAL={'ru','en','fr','it','de','es','pl','nl','pt','uk','cs','sv','fi','da','ro'}
LOCALES={'ru':'ru-RU','fr':'fr-FR','ja':'ja-JP','en':'en-US','zh':'zh-Hans','de':'de-DE','it':'it-IT','es':'es-ES','pt':'pt-BR','ko':'ko-KR',
         'pl':'pl-PL','nl':'nl-NL','uk':'uk-UA','cs':'cs-CZ','sv':'sv-SE','fi':'fi-FI','da':'da-DK','ro':'ro-RO',
         'th':'th-TH','vi':'vi-VT','ar':'ar-SA','tr':'tr-TR','id':'id-ID','no':'no-NO','hi':'hi-IN','ms':'ms-MY'}
def launch(name,p,*args):
    cmd=[sys.executable,'-u',str(ROOT/'scripts'/(name+'.py')),str(p),*map(str,args)]
    print('+',name,*args,flush=True)
    v=os.getenv('FILM_VERSION')
    if not v or name=='release':return subprocess.run(cmd,check=True,cwd=WORKSPACE,env={**os.environ,'FILM_SUBTITLES_HOME':str(WORKSPACE)})
    with efficiency.span(p,v,'-'.join(map(str,[name,*args[:1],*(['retry'] if 'retry' in args else [])]))):
        subprocess.run(cmd,check=True,cwd=WORKSPACE,env={**os.environ,'FILM_SUBTITLES_HOME':str(WORKSPACE)})

class Rolling:
    # Only validated windows from this invocation, never stale files further down the timeline.
    def __init__(self,p):
        self.p=p
        self.ends={}
        self.ready=[]
        for d in lines(p/'work/cues.jsonl'):
            self.ends[d['batch']]=max(d['end'],self.ends.get(d['batch'],0))
    def advance(self,count,end):
        ready=sorted(b for b,t in self.ends.items() if t<end-2000)
        if not ready or ready==self.ready:return
        from compare import compare
        compare(self.p,'w',partial=True,limit=count)
        self.ready=ready
        write(self.p/'work/pipeline.json',dict(state='rolling',ready=ready))
        print('差异已就绪至批次',ready[-1],flush=True)

def voice(p,lang,prepare_batches=None):
    profile=dict(main='p' if lang in DUAL else 'w',retry='p' if lang in DUAL else 'w',other='w')
    folder=p/'work/asr'
    out=folder/'profile.json'
    if out.exists() and read(out)!=profile:raise ValueError('识别配置不同，保留原有证据')
    if not out.exists():write(out,profile)
    with lock(p,'speech'):
        launch('asr',p,profile['main'])
        if prepare_batches:
            with concurrent.futures.ThreadPoolExecutor(1) as pool:
                early=pool.submit(prepare_batches,profile['main'])
                launch('asr',p,profile['retry'],'--mode','retry')
                early.result()
            launch('compare',p,'alt')
        else:launch('asr',p,profile['retry'],'--mode','retry')
        if profile['other']!=profile['main']:
            if prepare_batches:os.environ['FILM_ROLLING']='1'
            try:launch('asr',p,profile['other'])
            finally:os.environ.pop('FILM_ROLLING',None)
        if prepare_batches:launch('compare',p,profile['other'])
    return profile
def visual(p,lang,args):
    out=p/'work/screen'
    with lock(p,'screen'):
        marker=out/'source.sha256'
        if marker.exists() and marker.read_text().strip()!=read(p/'manifest.json')['video']['sha256']:
            raise ValueError('画面来源冲突')
        if (out/'audit.json').exists():
            launch('screen',p,'audit');return
        if not (out/'metrics.npz').is_file() or not marker.exists():launch('screen',p,'scan')
        if not (out/'frames.jsonl').is_file():
            launch('screen',p,'choose','--head',args.head,'--tail',args.tail,'--interval',args.interval)
        launch('screen',p,'extract')
        loc=args.vision or LOCALES.get(lang)
        if not loc:raise ValueError('请按本机 Vision 支持情况指定 --vision 或另行核读')
        launch('screen',p,'ocr','--languages',*dict.fromkeys([loc,'en-US']))
        for mode in ('all','hits','shot','control'):launch('screen',p,'sheets','--subset',mode)
def recognize(p,args):
    with lock(p,'prepare'):prepare(p)
    m=read(p/'manifest.json')
    if shutil.disk_usage(p).free<2**30:raise OSError('暂存空间不足')
    statusfile=p/'work/pipeline.json'
    write(statusfile,dict(state='running',ready=[]))
    def cut(main):
        while not (p/'work/screen/shots.jsonl').exists() and not v.done():
            concurrent.futures.wait([v],timeout=2)
        if v.done():v.result()
        launch('cues',p,'--engine',main)
        launch('compare',p,'vad')
        write(statusfile,dict(state='preparing',ready=[]))
    try:
        if args.conservative:
            visual(p,m['language'],args)
            a=voice(p,m['language'])
            launch('cues',p,'--engine',a['main'])
            for mode in ('alt',a['other'],'vad'):launch('compare',p,mode)
        else:
            with concurrent.futures.ThreadPoolExecutor(2) as pool:
                v=pool.submit(visual,p,m['language'],args)
                voice(p,m['language'],cut)
                v.result()
        write(statusfile,dict(state='complete',ready=sorted({d['batch'] for d in lines(p/'work/cues.jsonl')})))
    except BaseException:
        write(statusfile,dict(state='interrupted',ready=[]))
        raise
    print('本机识别完成，请 Codex 按项目技能继续核读与独立译校。')
def check(p):
    dest=(p/'deliveries/current').resolve(strict=True)
    from release import verify
    sums=read(dest/'files.json')['sha256']
    assert verify(dest,sums),'交付文件缺失或内容已改变'
    assert sha(p/'manifest.json')==read(dest/'验收报告.json')['manifest']
    media(p)
    print(dest,len(sums),'files verified')
def new_version(p):
    versions=[int(d.name[1:]) for d in (p/'deliveries').glob('v*') if d.is_dir() and d.name[1:].isdigit()]
    return max(versions,default=0)+1

def guide_spec(p):
    path=p/'research/guide.json'
    return read(path) if path.is_file() else None

def next_step(p,number=None):
    status(p)
    w=p/'work'
    from dispatch import pipeline,Index
    state=pipeline(p)
    if state and state['state']!='complete':
        return 'recognize '+state['state']+' 已齐差异批次 '+','.join(state['ready'])+'，确认进程状态再续跑'
    if not all((w/file).is_file() for file in ('cues.jsonl','asr/w-extra.jsonl','asr/alt-extra.jsonl','asr/speech.jsonl','screen/vision.jsonl')):
        return 'recognize'
    if not (p/'research/context.md').exists():return '联网核查、建立术语表'
    if not (w/'screen/decisions.jsonl').exists():return '画面判读并核销所有样本'
    from submit import verified
    idx_cache=Index(p)
    required=p/'research/require-final.json'
    third=set(read(required)) if required.exists() else set()
    for f in sorted((w/'batches').glob('*.tsv')):
        for stage in ('draft','review'):
            if not (w/stage/f.name).is_file():return f'{stage} {f.stem}'
            verified(p,f.stem,stage,idx_cache)
        if (w/'final'/f.name).is_file():verified(p,f.stem,'final',idx_cache)
        elif f.stem in third:return 'final '+f.stem
    if not (p/'research/resolutions.jsonl').exists():return '判读额外候选与声音空段'
    from assemble import assemble,optional
    from recheck import advice,home
    version=f'v{number or new_version(p):03}'
    events=assemble(p)
    if (p/'deliveries/current').exists() and not home(p,version).exists():
        current=p/'deliveries/current'
        if (events==lines(current/'evidence/events.jsonl') and
            guide_spec(p)==guide_spec(current) and
            optional(p/'research/unreadable.jsonl')==optional(current/'research/unreadable.jsonl')):
            check(p)
            from render import fontkey
            if json.loads(json.dumps(fontkey()))==read(current/'验收报告.json')['fonts']:
                return '本机已发布，字幕、导览资料、未辨线索及字体无变化。'
    return version+' '+advice(p,version,events)
if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('action',choices=['recognize','next','recheck','stage','publish','copy','review-index','verify'])
    ap.add_argument('name')
    ap.add_argument('--edition')
    ap.add_argument('--part',type=int)
    ap.add_argument('--conservative',action='store_true')
    ap.add_argument('--vision')
    ap.add_argument('--head',type=int,default=180000)
    ap.add_argument('--tail',type=int,default=120000)
    ap.add_argument('--interval',type=int,default=3600)
    ap.add_argument('--version',type=int)
    ap.add_argument('--finalize',action='store_true',help='确认逐项复核并绑定本版合稿')
    ap.add_argument('--no-download-copy',action='store_true',help='本次发布仅保留项目交付')
    a=ap.parse_args()
    if a.finalize and a.action!='recheck':ap.error('--finalize 仅用于 recheck')
    if a.version is not None and a.version<1:ap.error('版本号必须是正整数')
    folder=resolve(a.name,a.edition,a.part).resolve()
    if not __debug__:raise RuntimeError('do not disable assertions')
    measured=a.action in ('recognize','recheck','stage','publish')
    if measured:
        ver=f'v{a.version or new_version(folder):03}'
        os.environ['FILM_VERSION']=ver
    cm=efficiency.span(folder,ver,a.action,**({'mode':'serial' if a.conservative else 'rolling'} if a.action=='recognize' else {})) if measured else contextlib.nullcontext()
    try:
        with cm:
            if a.action=='recognize':
                with lock(folder,'recognize'):recognize(folder,a)
            elif a.action=='copy':
                from delivery import deliver
                deliver(folder,a.version)
            elif a.action=='verify':check(folder)
            elif a.action=='next':print(next_step(folder,a.version))
            elif a.action=='recheck':
                from assemble import assemble
                from recheck import prepare_review
                with lock(folder,'recheck'),lock(folder,'assembly'):
                    version=f'v{a.version or new_version(folder):03}'
                    prepare_review(folder,version,assemble(folder),a.finalize)
            elif a.action=='review-index':
                from review_index import combine
                check(folder)
                index=combine(folder) or folder/'deliveries/current/复核索引.html'
                if not index.is_file():
                    raise FileNotFoundError('当前交付没有通用复核索引。旧版保留原有记录，下一版制作时自动生成。')
                print(index)
            else:
                n=a.version or new_version(folder)
                launch('release',folder,'--version',n,*(['--publish'] if a.action=='publish' else []),*(['--no-download-copy'] if a.no_download_copy else []))

    finally:
        if measured and (folder/'manifest.json').is_file():efficiency.report(folder,ver)
