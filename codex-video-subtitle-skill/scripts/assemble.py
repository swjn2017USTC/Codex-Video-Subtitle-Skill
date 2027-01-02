"""Merge independent reviews, timed insertions, on-screen text and sourced notes."""
from film import Path,read,write,lines,jsonl,media,sha,lock
from cues import frame,clock
from submit import verified
from functools import lru_cache
import argparse,re,hashlib,unicodedata,collections
def optional(file):
    return lines(file) if file.is_file() else []
def length(s):
    return sum((.5 if unicodedata.east_asian_width(x) in ('Na','H') else 1) for x in s if x!='\n')
def span(a,b):
    return max(0,min(a['end'],b['end'])-max(a['start'],b['start']))
def position(notes,dialogue,screen,limit):
    for d in notes:
        orig=frame(d['start']);size=frame(d['end']-d['start'])
        options=[]
        for delta in range(-1960,3041,120):
            a=orig+delta
            if a<0 or a+size>limit:continue
            j={'start':a,'end':a+size}
            if any(span(j,b)>0 for b in screen):continue
            burden=sum(length(b['zh'])*span(j,b)/(b['end']-b['start']) for b in dialogue)
            cps=(length(d['zh'])+burden)/(size/1000)
            options.append((max(0,cps-8.3)*2+.00045*abs(delta),a,round(cps,2)))
        assert options,d
        _,a,cps=min(options)
        d.update(start=a,end=a+size,raw_start=orig,combined_cps=cps,kind='note',doubt='',evidence=d['source'])
        screen.append(d)
def timing(p,events,limit):
    @lru_cache(None)
    def words(engine,n):
        return read(p/f'work/asr/main/{engine}/{n:03}.json')['words']
    prev=0
    for i,d in enumerate(events):
        fixed=d.get('fixed',False)
        s=d['start'];e=d['end']
        if d.get('refs') and not fixed:
            ref=d['refs'][-1]
            n,k=map(int,ref[1:].split(':'))
            a,b,t,c=words(ref[0],n)[k]
            # Some ASR tokens include tens of seconds of room tone.
            last=min(b,a+min(1350,350+72*len(t)))
            e=frame(min(e,last+280,s+6800))
            req=frame(max(960,min(6560,length(d['zh'])*1000/9),min(6560,len(d['ru'])*1000/17)))
            s=max(0,prev+80 if prev else 0,s-min(120,max(0,req-e+s)))
            e=max(e,min(e+720,s+req))
        if i<len(events)-1:e=min(e,events[i+1]['start']-80)
        e=min(e,limit)
        if s>=e or prev>s or (fixed and e!=d['end']):raise ValueError((s,e,d))
        d.update(start=s,end=e)
        prev=e
def assemble(p,preview=False):
    work=p/'work'; r=p/'research'
    m=read(p/'manifest.json');limit=m['video']['ms']
    cues=lines(work/'cues.jsonl');reviews=[];ds=[]
    edits={x['id']:x for x in optional(r/'edits.jsonl')}
    assert len(edits)==len(optional(r/'edits.jsonl'))
    from dispatch import Index,require_complete
    if not preview:require_complete(p)
    idx_cache=Index(p)
    for b in sorted({x['batch'] for x in cues}):
        ids=[d for d in cues if d['batch']==b]
        key=hashlib.sha256((sha(p/'manifest.json')+str(ids)).encode()).hexdigest()[:12]
        assert (work/'batches'/(b+'.tsv')).read_text().split()[1]==key,b
        stage=next((s for s in ['final','review','draft'] if (work/s/(b+'.tsv')).is_file()),None)
        if preview and not stage:continue
        if not preview and stage not in ['final','review']:raise ValueError('待交叉审校 '+b)
        records=verified(p,b,stage,idx_cache)
        assert list(records[stage][1])==[int(i['id'][1:]) for i in ids]
        for d in ids:
            idx=int(d['id'][1:])
            original=d['ru']
            for k,(agent,data) in records.items():
                z,u,q,why=data[idx]
                reviews.append(dict(id=d['id'],batch=b,key=key,stage=k,agent=agent,zh=z,ru=u,doubt=q,reason=why))
            d.update(asr=original,ru=u,zh=z,doubt=q,evidence=f"{d['refs'][0]}–{d['refs'][-1]}")
            if d['id'] in edits:
                ed=edits.pop(d['id']).copy()
                why=ed.pop('reason')
                assert why and ed.pop('expected')==d['ru'] and not set(ed)-{'id','zh','ru','doubt','start','end','fixed'}
                d.update(ed);reviews.append(dict(ed,stage='editor',reason=why))
            if d['zh']=='[SKIP]':
                assert d['doubt'];continue
            d['zh']=re.sub('^[-—]','—',re.sub(' [-—]','　—',d['zh']))
            ds.append(d)
    if edits and not preview:raise ValueError(edits.keys())
    for d in optional(r/'additions.jsonl'):
        assert d['zh'] and d['ru'] and d['evidence']
        d.update(kind='dialogue',raw_start=d['start'],raw_end=d['end'],fixed=True)
        ds.append(d);reviews.append(dict(d,stage='insert',reason=d['evidence']))
    ds.sort(key=lambda x:x['start'])
    timing(p,ds,limit)
    keep=r/'keep-clear.json'
    for area in read(keep) if keep.exists() else []:
        assert area['reason'] and 650<=area['pos_y']<1030
        for d in ds:
            if span(d,area):d['pos_y']=min(d.get('pos_y',1030),area['pos_y'])
    screen=[dict(d,kind='screen') for d in lines(work/'screen/events.jsonl')]
    for pos in optional(r/'placements.jsonl'):
        d=next(e for e in screen if e['id']==pos['id'])
        assert d['zh']==pos['expected'] and pos['reason']
        d.update(pos=pos['pos'],pos_y=pos['pos_y'])
    notes=optional(r/'notes.jsonl')
    position(notes,ds,screen,limit)
    events=sorted(ds+screen,key=lambda x:(x['start'],x['id']))
    assert len({d['id'] for d in events})==len(events)
    for d in events:
        assert d['zh'].strip() and (d['kind']!='dialogue' or d['ru'].strip())
        assert 0<=d['start']<d['end']<=limit
    if not preview:
        jsonl(work/'events.jsonl',events);jsonl(work/'reviews.jsonl',reviews)
    return events
if __name__=='__main__':
    arg=argparse.ArgumentParser()
    arg.add_argument('film',type=Path);arg.add_argument('--preview',action='store_true')
    a=arg.parse_args()
    with lock(a.film,'assembly'+('-preview' if a.preview else '')):
        events=assemble(a.film,a.preview)
        print(collections.Counter(e['kind'] for e in events),'doubts',sum(bool(e['doubt']) for e in events))
        print([(d['id'],d['start'],d['combined_cps']) for d in events if d['kind']=='note'])
        if a.preview:
            jsonl(a.film/'work/preview-events.jsonl',events)
            from render import render
            render(events,a.film/'work/preview/subtitles',read(a.film/'manifest.json'))
