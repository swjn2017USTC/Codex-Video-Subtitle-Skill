"""Create or find a film, store immutable inputs and resume local steps."""
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit
import argparse,os,re,shutil,subprocess,hashlib,json,sys,fcntl,contextlib,time
ROOT=Path(__file__).resolve().parents[1]
WORKSPACE=Path(os.environ.get('FILM_SUBTITLES_HOME') or Path.cwd()).expanduser().resolve()
if WORKSPACE == ROOT or ROOT in WORKSPACE.parents:
    raise ValueError('请在技能包之外设置 FILM_SUBTITLES_HOME 或切换到影片工作区')
FILMS=WORKSPACE/'films'
def sha(file):
    with Path(file).open('rb') as f:
        h=hashlib.sha256()
        for buf in iter(lambda:f.read(2**20),b''):h.update(buf)
        return h.hexdigest()
def read(p):return json.loads(p.read_text())
def write(p,data):
    p.parent.mkdir(parents=True,exist_ok=True)
    t=p.with_name(p.name+'.tmp.'+str(os.getpid()))
    t.write_text(data if isinstance(data,str) else json.dumps(data,ensure_ascii=False,indent=2)+'\n')
    t.replace(p)
def lines(p):return [json.loads(x) for x in p.read_text().splitlines() if x]
def jsonl(p,xs):write(p,''.join(json.dumps(x,ensure_ascii=False)+'\n' for x in xs))
def slug(s,film=False):
    if not re.fullmatch(r'[a-z0-9]+(?:-[a-z0-9]+)*'+(r'-[0-9]{4}' if film else ''),s):raise ValueError('use lowercase romanized-title-year')
    return s
def catalog():
    return sorted([*FILMS.glob('*/manifest.json'),*FILMS.glob('*/parts/part-*/manifest.json')])
def find(q,part=None):
    matches=[]
    for path in catalog():
        m=read(path)
        if part is not None and m.get('part')!=part:continue
        if q.casefold() in [x.casefold() for x in [m['id'],m['title'],*m['aliases']]]:matches.append(path.parent)
    if len(matches)!=1:raise ValueError('未找到或同名，请指定片名及分部 --part N  '+str(matches))
    return matches[0]
def resolve(q,edition=None,part=None):
    p=find(q,part)
    return p/'editions'/slug(edition) if edition else p
@contextlib.contextmanager
def lock(d,step):
    p=d/'progress';p.mkdir(parents=True,exist_ok=True)
    with (p/(step+'.lock')).open('a') as f:
        fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
        ts=time.time()
        status=p/(step+'.json')
        write(status,dict(state='running',start=ts,step=step))
        try:yield
        except BaseException as ex:
            write(status,dict(state='interrupted',step=step,error=str(ex)[:500],start=ts,elapsed=time.time()-ts))
            raise
        else:write(status,dict(state='ok',step=step,start=ts,elapsed=time.time()-ts))
def probe(p):
    return json.loads(subprocess.check_output(['ffprobe','-v','error','-show_streams','-show_format','-of','json',str(p)]))
def track(meta,typ,idx=None):
    valid=[s for s in meta['streams'] if s['codec_type']==typ and not s.get('disposition',{}).get('attached_pic') and (idx is None or s['index']==idx)]
    if len(valid)!=1:raise ValueError(f'需明确 {typ} 轨号，候选 {[s["index"] for s in valid]}')
    return valid[0]
def archive(src,p):
    src=src.expanduser().resolve(strict=True)
    h=sha(src)
    out=p/'source'/src.name
    if out.exists() and sha(out)!=h:out=out.with_name(h[:10]+'-'+src.name)
    if not out.exists():
        temp=out.with_name(out.name+'.copying')
        if temp.exists():temp.unlink()
        if sys.platform!='darwin' or subprocess.call(['cp','-c',src,temp]):shutil.copyfile(src,temp)
        if sha(temp)!=h:raise ValueError('复制校验失败')
        temp.chmod(0o444);temp.replace(out)
    if sha(out)!=h:raise ValueError('片源指纹不匹配')
    probe_info=probe(out)
    write(out.with_name(out.name+'.probe.json'),probe_info)
    return dict(path=str(out.relative_to(p)),sha256=h,origin=str(src)),probe_info
def media(p,check=True):
    m=read(p/'manifest.json')
    for typ in ['video','audio']:
        spec=m[typ]
        if check and sha(p/spec['path'])!=spec['sha256']:raise ValueError('片源被改动，须另建版本')
    return m,p/m['video']['path'],p/m['audio']['path']
def prepare(p):
    m,v,a=media(p)
    wav=p/'work/audio.wav';meta=p/'work/pcm.json'
    if wav.is_file() and meta.is_file() and read(meta)=={'audio':m['audio']['sha256'],'stream':m['audio']['index'],'pcm':sha(wav)}:return
    tmp=wav.with_suffix('.partial.wav')
    subprocess.run(['ffmpeg','-v','error','-y','-i',a,'-map','0:'+str(m['audio']['index']),'-vn','-ac','1','-ar','16000','-c:a','pcm_s16le',tmp],check=True)
    if wav.exists() and sha(wav)!=sha(tmp):raise ValueError('识别音频不一致，请核对旧版')
    tmp.replace(wav)
    write(meta,{'audio':m['audio']['sha256'],'stream':m['audio']['index'],'pcm':sha(wav)})
def check_public_url(url):
    parsed=urlsplit(url)
    if parsed.scheme not in ('http','https') or not parsed.hostname:
        raise ValueError('需要 HTTP(S) 链接')
    keys={k.lower().replace('-','_') for k,_ in parse_qsl(parsed.query,keep_blank_values=True)}
    if (parsed.username is not None or parsed.password is not None
            or any(re.search(r'(^|_)(token|auth|authorization|key|signature|credential|password|cookie|sig|secret|session|sessionid)($|_)',k) for k in keys)):
        raise ValueError('请提供不附带凭据或临时签名的公开入口，或使用已获准的本地文件')

def download(url,p,language):
    check_public_url(url)
    cache=p/'work'/'download'/hashlib.sha256((language+'|'+url).encode()).hexdigest()[:16];cache.mkdir(parents=True,exist_ok=True)
    binary=Path(sys.executable).parent/'yt-dlp'
    base=[str(binary) if binary.is_file() else 'yt-dlp','--ignore-config','--no-playlist','--js-runtimes','node','--abort-on-unavailable-fragments','--retries','4','--fragment-retries','4','--continue']
    data=json.loads(subprocess.check_output(base+['--dump-single-json','--',url]))
    safe=['format_id','height','width','fps','tbr','language','acodec','vcodec','abr','format_note']
    formats=[{k:f.get(k) for k in safe} for f in data.get('formats',[])]
    write(cache/'formats.json',formats)
    # HLS alternative audio often omits its codec until the stream is opened.
    langs={f['language'] for f in formats if f['acodec']!='none' and f['language'] not in (None,'','und')}
    if langs and not any(x.split('-')[0]==language for x in langs):raise ValueError(f'复核原声语言 {langs}')
    filt='[language^='+language+']' if langs else ''
    fmt='bv+ba'+filt+'/b'+filt
    args=base+['--no-simulate','--no-overwrites','-f',fmt,'-S','res,fps,quality,br','--merge-output-format','mkv','-o',str(cache/'source.%(ext)s'),'--print','after_move:filepath','--print-to-file','before_dl:%(format_id)s',str(cache/'selection.txt'),'--',url]
    out=Path(subprocess.check_output(args,text=True).strip().splitlines()[-1])
    probe(out)
    return out
def init(a):
    p=FILMS/slug(a.name,True)
    part=getattr(a,'part',None)
    if part is not None:
        if part < 1:raise ValueError('分部序号须为正整数')
        p=p/'parts'/f'part-{part}'
    if a.edition:
        if not (p/'manifest.json').exists():raise ValueError('先登记主版本')
        p=p/'editions'/slug(a.edition)
    for sub in ('source','work','progress','research','deliveries'):(p/sub).mkdir(parents=True,exist_ok=True)
    with lock(p,'prepare'):
        manifest=p/'manifest.json'
        if a.url:
            if a.video or a.audio:raise ValueError('链接与本地文件只能选其一')
            if manifest.exists() and read(manifest).get('origin_url')==a.url:
                old,_,_=media(p)
                if old['language']!=a.lang:raise ValueError('不同语言，请另建版本')
                prepare(p);print(p);return
            from efficiency import span
            with span(p,'v001','download','transfer'):
                a.video=download(a.url,p,a.lang)
        if not a.video:raise ValueError('缺少画面')
        for typ,src in [('video',a.video),('audio',a.audio or a.video)]:
            if manifest.exists() and sha(src.expanduser())!=read(manifest)[typ]['sha256']:raise ValueError('不同片源，请使用 --edition')
        v,mv=archive(a.video,p)
        s,ma=archive(a.audio,p) if a.audio and a.audio!=a.video else (v.copy(),mv)
        for rec,stream,info in [(v,track(mv,'video',a.vi),mv),(s,track(ma,'audio',a.ai),ma)]:
            rec.update({k:stream.get(k) for k in ('index','codec_name','start_time','time_base','channels','sample_rate','width','height','avg_frame_rate') if k in stream})
            rec['ms']=round(float(stream.get('duration') or info['format']['duration'])*1000)
        if abs(v['ms']-s['ms'])>1500 or any(abs(float(x.get('start_time',0)))>.1 for x in (v,s)):raise ValueError('音画时轴冲突，保留原件单独核验')
        m=dict(id=a.name,edition=a.edition,title=a.title,aliases=a.alias,year=int(a.name[-4:]),language=a.lang,video=v,audio=s,origin_url=a.url,offset_ms=0,rate=1,source_note=a.note)
        if part is not None:m['part']=part
        if manifest.exists():
            old=read(manifest)
            if any(m[t]['index']!=old[t]['index'] for t in ['video','audio']) or m['language']!=old['language']:raise ValueError('不同轨道或语言，请使用 --edition')
        else:
            for path in catalog():
                old=read(path)
                if path.parent!=p and not a.edition and all(old[k]['sha256']==m[k]['sha256'] for k in ('audio','video')):raise ValueError('相同片源已登记 '+old['id'])
            write(manifest,m)
            write(p/'work/strict-review','1')
        prepare(p)
    print(p)
def status(p):
    m,v,a=media(p)
    print(m['title'],m['id'],m['edition'] or '',m['video']['ms'],'ms',p)
    for x in sorted((p/'progress').glob('*.json')):
        j=read(x);state=j.get('state')
        if state=='running':
            try:
                with x.with_suffix('.lock').open('rb') as f:
                    fcntl.flock(f,fcntl.LOCK_SH|fcntl.LOCK_NB)
                    state='stale (可恢复)'
            except FileNotFoundError:state='stale (锁文件缺失)'
            except BlockingIOError:pass
        print(x.stem,state,j.get('error',''))
    for pat in ['asr/main/p/*.json','asr/main/w/*.json','batches/*.tsv','draft/*.tsv','review/*.tsv','final/*.tsv','screen/events.jsonl','parts/*/receipt.json']:
        print(pat,len(list((p/'work').glob(pat))))
    print('current:',(p/'deliveries/current').resolve() if (p/'deliveries/current').exists() else '未交付')
def cli():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=['init','status','prepare'])
    parser.add_argument('name')
    for key in ('edition','title','url','note'):parser.add_argument('--'+key)
    parser.add_argument('--part',type=int)
    parser.add_argument('--lang',help='原声语言代码，如 ru 或 en。登记新片时必填')
    parser.add_argument('--alias',action='append',default=[])
    for key in ('video','audio'):parser.add_argument('--'+key,type=Path)
    for key in ('vi','ai'):parser.add_argument('--'+key,type=int)
    a=parser.parse_args()
    if a.action=='init':
        if not re.fullmatch('[a-z]{2,3}',a.lang or ''):parser.error('请指定原声语言 --lang')
        if not a.title or any(c in a.title for c in '/\\\n'):parser.error('请指定安全的 --title')
        init(a)
    else:globals()[a.action](resolve(a.name,a.edition,a.part))
if __name__=='__main__':cli()
