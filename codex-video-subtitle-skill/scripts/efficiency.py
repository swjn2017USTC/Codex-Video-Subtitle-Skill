"""Local production ledger. No transcript, URLs, credentials or session scraping."""
import argparse, collections, contextlib, fcntl, json, math, re, sys, time, uuid
from film import Path, read, write, lines

METRICS=('input_tokens','output_tokens','cached_tokens','images','audio_seconds','quota')
TEXT=('id','stage','kind','batch','role','requested_model','actual_model','requested_effort',
      'actual_effort','reason','scope','class_id','retry_of','quota_unit','mode','resolved_id')
KINDS={'machine','agent','transfer','wait','human','total','policy'}
def home(p,v):
    if not re.fullmatch(r'v\d{3,}',v):raise ValueError('version')
    folder=p/'efficiency'/v
    if any(x.is_symlink() for x in (p/'efficiency',folder,folder/'events')):raise ValueError('记录目录不可为符号链接')
    return folder

def validate(x):
    if set(x)-set(TEXT+METRICS+('start','end','status','hits','misses')):raise ValueError('unknown fields')
    for k in TEXT:
        if k in x and not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_.-]{0,79}',x[k]):raise ValueError(k)
    if not x.get('id') or not x.get('stage') or x.get('kind') not in KINDS:raise ValueError('identity')
    if x['status'] not in ('ok','failed','interrupted','rework','regression'):raise ValueError('status')
    for k in ('start','end',*METRICS,'hits','misses'):
        if k in x and (type(x[k]) not in (int,float) or not math.isfinite(x[k]) or x[k]<0):raise ValueError(k)
    if x['end']<x['start']:raise ValueError('time')
    if x.get('scope','unknown') not in ('unknown','exclusive','inclusive'):raise ValueError('scope')
    if 'resolved_id' in x and (x['kind']!='policy' or x['status']!='ok' or x['stage']!='reverified'):raise ValueError('resolution')
    if x['kind']=='total' and x.get('scope')!='inclusive':raise ValueError('total scope')
    if 'quota' in x and (not x.get('quota_unit') or x.get('scope','unknown')=='unknown'):raise ValueError('quota provenance')

def record(p,v,x):
    validate(x)
    d=home(p,v)/'events'
    d.mkdir(parents=True,exist_ok=True)
    f=d/(x['id']+'.json')
    with (d/'.lock').open('a') as lf:
        fcntl.flock(lf,fcntl.LOCK_EX)
        if f.exists():
            if read(f)!=x:raise ValueError('duplicate event id with changed data')
            return
        if 'resolved_id' in x:
            prior=read(d/(x['resolved_id']+'.json'))
            if prior['status']!='regression' or prior['end']>x['start']:raise ValueError('original regression required')
        write(f,x)

def events(p,v):
    return sorted((read(f) for f in (home(p,v)/'events').glob('*.json')),key=lambda x:(x['start'],x['id']))

@contextlib.contextmanager
def span(p,v,stage,kind='machine',**tags):
    row=dict(id=uuid.uuid4().hex,stage=stage,kind=kind,start=time.time(),status='ok',**tags)
    try:yield row
    except BaseException as err:
        row.update(status='interrupted' if isinstance(err,KeyboardInterrupt) else 'failed',reason=type(err).__name__)
        raise
    finally:
        row['end']=max(time.time(),row['start'])
        record(p,v,row)

def union(rows):
    cut=duration=0
    for x in sorted(rows,key=lambda x:x['start']):
        duration+=max(0,x['end']-max(cut,x['start']))
        cut=max(cut,x['end'])
    return round(duration,3)

def holds(rows):
    return {x['id'] for x in rows if x['status']=='regression'}-{x['resolved_id'] for x in rows if 'resolved_id' in x}

def require_quality(p,v):
    if holds(events(p,v)):raise ValueError('有尚未补审的质量退步，先回退受影响的优化并重新验收')

def summarize(rows):
    data=[x for x in rows if x['kind'] not in ('policy','total')]
    work=[x for x in data if x['kind'] not in ('wait','human')]
    wall=round(max(x['end'] for x in data)-min(x['start'] for x in data),3) if data else None
    active=union(work)
    external=round(union(data)-active,3)
    totals=[x for x in rows if x['kind']=='total']
    agents=[x for x in rows if x['kind']=='agent']
    # A total is a whole-version observation. Never add descendants or superseded totals.
    total=max(totals,key=lambda x:x['end'],default=None)
    if total and any(x['end']>total['end'] or x['start']<total['start'] for x in agents):total=None
    exclusive=[x for x in agents if x.get('scope')=='exclusive']
    usage={k:total.get(k) if total else None for k in (*METRICS,'quota_unit')}
    visible={k:sum(x[k] for x in exclusive if k in x) if any(k in x for x in exclusive) else None for k in METRICS}
    units={x['quota_unit'] for x in exclusive if 'quota' in x}
    if len(units)!=1:visible['quota']=None
    else:visible['quota_unit']=next(iter(units))
    stages={}
    for key in sorted({x['stage'] for x in data}):
        xs=[x for x in data if x['stage']==key]
        stages[key]=dict(seconds=union(xs),calls=len(xs),hits=sum(x.get('hits',0) for x in xs),
                         misses=sum(x.get('misses',0) for x in xs),failures=sum(x['status']!='ok' for x in xs))
    by_kind={k:union([x for x in data if x['kind']==k]) for k in sorted(KINDS-{'policy','total'})}
    leaf=[x for x in data if x['stage'] not in ('recognize','publish','stage') and not x['stage'].startswith('cache-')]
    return dict(wall=wall,external_only=external,production=round(wall-external,3) if data else None,
        observed=union(data),unobserved=round(wall-union(data),3) if data else None,
        overlap=round(sum(x['end']-x['start'] for x in leaf)-union(leaf),3),by_kind=by_kind,stages=stages,
        version_usage=usage,exclusive_subtotal=visible,agent_events=len(agents),
        retries=sum('retry_of' in x for x in rows),rework_seconds=union([x for x in rows if 'retry_of' in x or x['status']=='rework']),
        incidents=[{k:x[k] for k in ('id','batch','reason','status','stage','class_id','retry_of') if k in x}
                   for x in rows if x['status']!='ok' or 'retry_of' in x])

def profile(m,items):
    counts=collections.Counter(x['kind'] for x in items)
    return dict(film=m['id'],part=m.get('part'),edition=m.get('edition'),language=m['language'],
                seconds=m['video']['ms']/1000,dialogue=counts['dialogue'],screen=counts['screen'],notes=counts['note'])

def report(p,v,dest=None,quality='pending',task=None):
    d=home(p,v)
    with (p/'manifest.json').open() as f:m=json.load(f)
    rows=events(p,v)
    s=summarize(rows)
    source=(dest or p/'deliveries'/v)/'evidence/events.jsonl'
    if not source.exists():source=p/'work/events.jsonl'
    info=profile(m,lines(source) if source.exists() else [])
    task=task or ('first' if v=='v001' else 'revision')
    if holds(rows):quality='rollback'
    usage=s['version_usage']
    n=info['dialogue']
    hours=info['seconds']/3600
    s.update(profile=info,version=v,task=task,quality=quality,scope='preseal' if dest else 'observed',
             modes=sorted({x['mode'] for x in rows if 'mode' in x}),
             seconds_per_hour=round(s['production']/hours,2) if hours and s['production']!=None else None,
             per_100={k:round(usage[k]*100/n,4) if n and usage[k]!=None else None for k in METRICS},
             decision='停用相关改动并补审' if quality=='rollback' else '尚未验证节省，留作同类任务基线')
    top=sorted((k for k in s['stages'] if k not in ('recognize','publish','stage')),key=lambda k:-s['stages'][k]['seconds'])[:3]
    s['longest']=top
    s['open_regressions']=sorted(holds(rows))
    s['assignments']=[{k:x.get(k) for k in ('id','stage','role','batch','class_id','requested_model','actual_model',
                    'requested_effort','actual_effort','status','reason','scope',*METRICS,'quota_unit')} for x in rows if x['kind']=='agent']
    s['density_per_hour']={k:round(info[k]/hours,2) for k in ('dialogue','screen','notes')} if hours else {}
    s['next']='先处理返工和缺证' if s['incidents'] else '先核对耗时最长的环节、并行重叠与外部等待'
    def fmt(x):return '未知' if x is None else str(x)
    md=[f"# {info['film']} · {v} 制作效率",f"{task} · {s['scope']} · 质量 {quality} · {s['decision']}",
        f"片长 {info['seconds']} 秒，对白 {n}，画面文字 {info['screen']}，注释 {info['notes']}。",
        f"记录跨度 {fmt(s['wall'])} 秒，扣明确纯等待后 {fmt(s['production'])} 秒，每小时影片制作耗时  {fmt(s['seconds_per_hour'])} 秒。",
        f"子步骤重叠 {s['overlap']} 秒，未覆盖 {fmt(s['unobserved'])} 秒，重试 {s['retries']} 次，返工及重试记录 {s['rework_seconds']} 秒。",
        f"可归属整版额度 {fmt(usage['quota'])} {usage['quota_unit'] or ''}，每百条对白 {fmt(s['per_100']['quota'])}。",
        '仅统计已记录区间，未记录间隙不扣除。整版用量与互斥分项分列，未知不折算。封版快照仅覆盖生成报告前的步骤。',
        '工作方式 '+'、'.join(s['modes'] or ['未知'])+'。'+s['next']+'。','|阶段|秒|次数|缓存命中|未命中|异常或返工|','|---|---:|---:|---:|---:|---:|']
    md+=['|'+'|'.join(map(str,[k,*s['stages'][k].values()]))+'|' for k in sorted(s['stages'],key=lambda k:-s['stages'][k]['seconds'])]
    md+=['','## 用量与后续检查','',' · '.join(k+' '+str(t)+' 秒' for k,t in s['by_kind'].items()),
         '', '整版可见用量与每百条对白用量','', '|项目|整版|每百条|已知互斥分项小计|','|---|---:|---:|---:|']
    md+=['|'+k+'|'+fmt(usage[k])+'|'+fmt(s['per_100'][k])+'|'+fmt(s['exclusive_subtotal'][k])+'|' for k in METRICS]
    md+=['','分项额度单位 '+fmt(s['exclusive_subtotal'].get('quota_unit'))+'。任务请求与可核实的实际配置见同名 JSON。']
    if s['incidents']:md+=['','异常及补做']+['- '+' · '.join(map(str,x.values())) for x in s['incidents']]
    target=dest or d
    write(target/'效率报告.json',s)
    write(target/'效率报告.md','\n\n'.join(md[:8])+'\n\n'+'\n'.join(md[8:])+'\n')
    return s

def compare_reports(a,b):
    # Caller must check content complexity and coverage before interpreting these raw observations.
    if a['quality']!='passed' or b['quality']!='passed':raise ValueError('须先确认两次质量验收')
    if a['task']!=b['task'] or a['profile']['language']!=b['profile']['language']:raise ValueError('任务或语言不同')
    unit=a['version_usage']['quota_unit']
    quota=bool(unit and unit==b['version_usage']['quota_unit'])
    def pair(key):
        return [a[key],b[key]]
    return dict(profiles=pair('profile'),density=pair('density_per_hour'),wall=pair('wall'),
                production=pair('production'),seconds_per_hour=pair('seconds_per_hour'),
                quota_unit=unit if quota else None,quota=[x['version_usage']['quota'] for x in (a,b)] if quota else None,
                quota_per_100=[x['per_100']['quota'] for x in (a,b)] if quota else None,
                warning='先查未记录时段、复杂度及任务边界，差异仅供观察')

if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('action',choices=['record','report'])
    ap.add_argument('p',type=Path)
    ap.add_argument('version')
    ap.add_argument('--baseline',type=Path)
    ap.add_argument('--quality',choices=['pending','passed','rollback'],default='pending')
    ap.add_argument('--task',choices=['first','revision','restore'])
    a=ap.parse_args()
    if not (a.p/'manifest.json').is_file():ap.error('film directory required')
    if a.action=='record':
        for line in sys.stdin:
            if line.strip():record(a.p,a.version,json.loads(line))
    else:
        summary=report(a.p,a.version,quality=a.quality,task=a.task)
        if a.baseline:print(json.dumps(compare_reports(read(a.baseline),summary),ensure_ascii=False))
        else:print(summary['decision'])
