"""Align ASR words on the film clock, expose missing speech and record per-token provenance."""
from pathlib import Path
from film import read,lines,write,jsonl
from cues import tokens,clock
import bisect,re,sys,argparse,collections,difflib

def norm(s):return re.sub(r'[\W_]+','',s.replace('ё','е').lower())
def closest(cues,starts,w):
    # A silent primary pass has no nearest neighbour. Preserve every
    # alternative token as an unmatched candidate for explicit review.
    if not cues:return None,float('inf')
    t=(w[0]+w[1])/2
    i=bisect.bisect_right(starts,t)
    def dist(k):
        x=cues[k]
        return max(0,x['raw_start']-t,t-x['raw_end'])
    idx=min(range(max(0,i-2),min(len(cues),i+2)),key=dist)
    return idx,dist(idx)
def compare(p,engine,partial=False,limit=None):
    w=p/'work';r=w/'asr'
    mode='retry' if engine=='alt' else 'main'
    profile=read(r/'profile.json') if (r/'profile.json').is_file() else {'retry':'p'}
    eng=profile['retry'] if engine=='alt' else engine
    folder='alternate' if mode=='retry' else 'compare'
    cuts=read(r/'retry.json') if mode=='retry' else read(r/'timeline.json')[mode]
    count=next((i for i in range(len(cuts)) if not (r/mode/eng/f'{i:03}.json').exists()),len(cuts))
    if limit is not None:count=min(count,limit)
    if not partial and count!=len(cuts):raise ValueError('识别片段尚未齐全')
    if not count and partial:return
    end=cuts[count-1][1] if count else 0
    other=tokens(p,eng,mode,partial,count)
    cs=lines(w/'cues.jsonl')
    first=[d['raw_start'] for d in cs]
    linked=collections.defaultdict(list)
    unmatched=[]
    for word in other:
        k,dist=closest(cs,first,word)
        if dist>510:
            if not unmatched or word[0]-unmatched[-1][-1][1]>850:unmatched.append([])
            unmatched[-1].append(word)
        else:linked[k].append(word)
    out=collections.defaultdict(str)
    evidence=[]
    for k,d in enumerate(cs):
        text=' '.join(x[2] for x in linked[k])
        evidence.append(dict(id=d['id'],source=engine,words=[v[-1] for v in linked[k]],text=text,similarity=round(difflib.SequenceMatcher(None,norm(text),norm(d['ru'])).ratio(),3)))
        if norm(text)!=norm(d['ru']):
            out[d['batch']]+=f"{int(d['id'][1:])}\t{text or '—'}\n"
    for b in {d['batch'] for d in cs}:
        if count==len(cuts) or max(d['end'] for d in cs if d['batch']==b)<end-2000:write(w/folder/(b+'.tsv'),out[b])
    if partial:return
    extra=[]
    for i,row in enumerate(unmatched):
        extra.append(dict(id=f'X{i+1:04}',start=row[0][0],end=row[-1][1],text=' '.join(x[2] for x in row),words=[v[-1] for v in row]))
    jsonl(r/(engine+'-evidence.jsonl'),evidence)
    jsonl(r/(engine+'-extra.jsonl'),extra)
    print(count,'of',len(cuts),'chunks',len(other),'words',len(extra),'unmatched groups')
def vad(p):
    r=p/'work/asr'
    cs=lines(p/'work/cues.jsonl')
    spans=read(r/'timeline.json')['spans']
    candidates=[]
    for i,(a,b) in enumerate(spans):
        refs=[c['id'] for c in cs if c['start']<b+200 and c['end']>a-200]
        if not refs:print(i+1,clock(a),b-a)
        candidates.append(dict(id=f'A{i+1:04}',start=a,end=b,links=refs))
    jsonl(r/'speech.jsonl',candidates)
if __name__=='__main__':
    p=Path(sys.argv[1])
    if sys.argv[2]=='vad':vad(p)
    else:compare(p,sys.argv[2],'--partial' in sys.argv)
