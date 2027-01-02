"""Read-only batch packets, evidence fingerprints and conservative model routing."""
import argparse, collections, hashlib, json, re
from film import Path, read, lines, sha, ROOT
from efficiency import events

def digest(obj):
    return hashlib.sha256(json.dumps(obj,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()

def opt(f):return lines(f) if f.exists() else []
def filekey(f):return sha(f) if f.is_file() else None
def pipeline(p):
    f=p/'work/pipeline.json'
    return read(f) if f.exists() else None
def require_complete(p):
    state=pipeline(p)
    if state and state['state']!='complete':raise ValueError('识别未完成，须续跑 recognize')

def risks(d):
    text=d['ru']
    result=[]
    if d.get('confidence',0)<.8 or d.get('doubt'):result.append('uncertain')
    if re.search(r'\d|[$₽€]|рубл|копе|доллар|pound|元|卢布',text,re.I):result.append('quantity')
    if re.search(r"\b(?:не|нет|ни|нельзя|никак|not|never|no|pas|kein|nicht)\b|n.t\b|不|没|否",text,re.I):result.append('negation')
    if re.search(r'…|\.{3}|—|[-–]$|\n',text):result.append('interruption')
    if re.search(r'бог|рай\b|ноев|совет|революц|цар[ья]|библи|christ|revolution|gospel|典故|双关|反讽|隐喻|同音|抢话|翻面|家信|题卡|手写',text,re.I):result.append('context')
    if re.search(r'\s[A-ZА-ЯЁ][a-zа-яё]',text):result.append('name')
    return result

def route(stage,flags,logs,category='ordinary',strong=False):
    costly={x['id'] for x in logs if x.get('class_id')==category and x['status'] in ('rework','regression')}
    if len(costly)>=2:flags.add('repeated-rework')
    if any(x['status']=='regression' for x in logs):flags.add('quality-hold')
    if stage!='draft' or flags or strong:return 'strong-high'
    return 'light-medium'

def screen_risk(d):
    flags=['visual']
    if d['end']-d['start']<3000:flags.append('brief')
    if re.search(r'letter|翻面|信首|手写|家信',json.dumps(d,ensure_ascii=False),re.I):flags.append('handwriting')
    return flags

class Index:
    def __init__(self,p):
        self.p=p
        self.w=w=p/'work'
        self.r=r=p/'research'
        self.cues=collections.defaultdict(list)
        for d in opt(w/'cues.jsonl'):self.cues[d['batch']].append(d)
        self.names=sorted((f.stem for f in (w/'batches').glob('*.tsv')),key=int)
        self.state=pipeline(p)
        self.manifest=read(p/'manifest.json') if (p/'manifest.json').exists() else {}
        self.shared={key:filekey(p/key) for key in ('manifest.json','research/context.md','work/asr/profile.json',
                    'work/asr/timeline.json','work/asr/retry.json','work/batch-grid.json')}
        self.shared['logic']={k:sha(ROOT/'scripts'/k) for k in ('cues.py','compare.py','asr.py','models.py','screen.py','ScreenVision.swift')}
        self.frames=opt(w/'screen/frames.jsonl')
        self.vision=opt(w/'screen/vision.jsonl')
        self.decisions=opt(w/'screen/decisions.jsonl')
        self.visual=opt(w/'screen/events.jsonl')
        self.gloss=(r/'glossary.tsv').read_text().splitlines()[1:] if (r/'glossary.tsv').exists() else []
        self.links=opt(r/'scene-links.jsonl')
        self.memo={}

    def evidence(self,b):
        if b in self.memo:return self.memo[b]
        i=self.names.index(b)
        selected=self.names[max(0,i-1):i+2]
        links=[x for x in self.links if b in x['batches']]
        scope=sorted(set(selected).union(*(x['batches'] for x in links)))
        if not set(scope)<=set(self.names):raise ValueError('未知关联批号')
        files={}; flags=set()
        for c in scope:
            for folder in ('batches','alternate','compare'):
                key=f'work/{folder}/{c}.tsv'
                f=self.p/key
                files[key]=filekey(f)
                if folder!='batches' and f.exists() and f.stat().st_size:flags.add('asr')
        ds=self.cues.get(b,[])
        windows=[(self.cues[c][0]['start']-2000,self.cues[c][-1]['end']+2000) for c in scope if self.cues.get(c)]
        def near(d):return any(lo<=d['ms']<=hi for lo,hi in windows)
        frames=[x for x in self.frames if near(x)]
        vision=[x for x in self.vision if near(x)]
        seen=[x for x in self.decisions if near(x)]
        screen=[x for x in self.visual if any(lo<x['end'] and x['start']<hi for lo,hi in windows)]
        text='\n'.join(x['ru'] for c in scope for x in self.cues.get(c,[])).casefold()
        terms=[s for s in self.gloss if s and (s.split('\t')[0].casefold() in text or
               any(s.split('\t')[0] in x.get('terms',[]) for x in links))]
        if terms or links:flags.add('context')
        if screen:flags.update(k for x in screen for k in screen_risk(x))
        by_id={}
        for j,d in enumerate(ds):
            tags=risks(d)
            if j and d['raw_start']<ds[j-1]['raw_end']:tags.append('overlap')
            if tags:by_id[d['id']]=tags
            flags.update(tags)
        for x in links:
            for name in x.get('sources',[]):
                f=(self.r/name).resolve()
                if not f.is_relative_to(self.r.resolve()):raise ValueError('仅限本片资料')
                files['research/'+name]=filekey(f)
        if self.manifest.get('language') not in ('ru','en'):flags.add('language-check')
        missing=[k for k,v in files.items() if not v]
        if self.manifest:
            if not ds or not (self.r/'glossary.tsv').is_file():missing.append('cues/glossary')
            if not self.shared['research/context.md']:missing.append('context')
            if not (self.w/'screen/frames.jsonl').exists() or not (self.w/'screen/events.jsonl').exists() or \
               any(sorted(x['ms'] for x in frames)!=sorted(x['ms'] for x in sample) for sample in (vision,seen)):missing.append('visual-review')
        stamp=digest([self.shared,files,{c:self.cues.get(c) for c in scope},links,terms,frames,vision,seen,screen])
        result=dict(evidence=stamp,batches=scope,files=list(files),terms=terms,links=links,
                    windows=windows,screen_ids=[x['id'] for x in screen],frame_count=len(frames),
                    risks=sorted(flags),flagged=by_id,missing=missing)
        self.memo[b]=result
        return result

    def ticket(self,b,stage):
        d=self.evidence(b)
        if d['missing']:raise ValueError(('缺少任务证据',b,d['missing']))
        if self.state and self.state['state']!='complete':
            if self.state['state']!='rolling' or not set(d['batches'])<=set(self.state['ready']):
                raise ValueError('等待差异或恢复识别')
        parent={'draft':'batches','review':'draft','final':'review'}[stage]
        return digest([stage,b,d['evidence'],sha(self.w/parent/(b+'.tsv'))])

def scenes(idx,b,stage,logs,strong):
    """Short continuous shot groups for prioritization, never skip adjacent context."""
    d=idx.evidence(b)
    rows=idx.cues[b]
    conflicts=set()
    for sub in ('alternate','compare'):
        for row in (idx.w/sub/(b+'.tsv')).read_text().splitlines():
            conflicts.add(int(row.split('\t')[0]))
    groups=[]
    for x in rows:
        if not groups or x['raw_start']-groups[-1][-1]['raw_end']>1800 or (
             x.get('shot')!=groups[-1][-1].get('shot') and groups[-1][-1]['ru'].endswith(tuple('.?!…'))):
            groups.append([])
        groups[-1].append(x)
    result=[]
    for g in groups:
        reasons={k for x in g for k in d['flagged'].get(x['id'],[])}
        if 'language-check' in d['risks']:reasons.add('language-check')
        if any(int(x['id'][1:]) in conflicts for x in g):reasons.add('asr')
        if any(x['start']<g[-1]['end']+2000 and x['end']>g[0]['start']-2000 for x in idx.visual):
            reasons.add('visual')
        text=' '.join(x['ru'] for x in g).casefold()
        if any(x.split('\t')[0].casefold() in text for x in d['terms']) or d['links']:reasons.add('context')
        i=idx.names.index(b)
        if g[0]==rows[0] and i and g[0]['raw_start']-idx.cues[idx.names[i-1]][-1]['raw_end']<=1800:
            reasons.add('boundary')
        if g[-1]==rows[-1] and i+1<len(idx.names) and idx.cues[idx.names[i+1]][0]['raw_start']-g[-1]['raw_end']<=1800:
            reasons.add('boundary')
        if not text.strip() or len(text.strip())<5:reasons.add('ambiguous')
        tier=route(stage,reasons,logs,strong=strong)
        result.append(dict(first=g[0]['id'],last=g[-1]['id'],tier=tier,reasons=sorted(reasons)))
    return result

def inspect_batches(p):
    from submit import verified
    index=Index(p)
    out={}
    for b in index.names:
        try:
            index.ticket(b,'draft')
            for stage in ('draft','review','final'):
                if not (index.w/stage/(b+'.tsv')).exists():
                    required=index.r/'require-final.json'
                    out[b]='checked' if stage=='final' and not (required.exists() and b in read(required)) else stage
                    break
                verified(p,b,stage,index)
            else:out[b]='checked'
            if out[b]=='checked' and not (index.w/'review'/(b+'.json')).is_file():
                out[b]='legacy-coverage-unknown'
        except (ValueError,AssertionError,FileNotFoundError,KeyError) as err:
            out[b]='hold '+str(err)[:140]
    return out

def packet(p,b,stage,v,strong=False):
    from submit import verified
    idx=Index(p)
    if b not in idx.names:raise ValueError('batch')
    d=idx.evidence(b)
    flags=set(d['risks'])
    if stage!='draft':
        prev='draft' if stage=='review' else 'review'
        verified(p,b,prev,idx)
        d['read_parent']=f'work/{prev}/{b}.tsv'
    logs=events(p,v)
    ticket=idx.ticket(b,stage)
    groups=scenes(idx,b,stage,logs,strong)
    tier=route(stage,flags,logs,strong=strong)
    if any(g['tier']=='strong-high' for g in groups):tier='strong-high'
    return dict(**d,stage=stage,batch=b,version=v,ticket=ticket,tier=tier,scenes=groups,
                reasons=sorted(flags),full=['research/context.md','research/glossary.tsv','work/cues.jsonl',
                 'work/screen/decisions.jsonl','work/screen/events.jsonl','work/audio.wav','manifest.json'])

if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('p',type=Path)
    ap.add_argument('version')
    ap.add_argument('stage',choices=['draft','review','final','status'])
    ap.add_argument('batch',nargs='?')
    ap.add_argument('--strong',action='store_true')
    a=ap.parse_args()
    print(json.dumps(inspect_batches(a.p) if a.stage=='status' else packet(a.p,a.batch,a.stage,a.version,a.strong),ensure_ascii=False))
