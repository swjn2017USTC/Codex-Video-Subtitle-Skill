"""Assign each recognizer token to one core window. Segment at natural breaks."""
import argparse,re,bisect,hashlib
from pathlib import Path
from film import read,lines,jsonl,write,sha,lock
def tokens(p,engine,mode='main',partial=False,limit=None):
    root=p/'work/asr'
    tl=read(root/'timeline.json')
    cuts=tl[mode] if mode!='retry' else read(root/'retry.json')
    words=[]
    for k,ab in enumerate(cuts[:limit]):
        file=root/mode/engine/f'{k:03}.json'
        if not file.is_file() and partial:break
        d=read(file)
        assert [d['start'],d['end']]==ab and d['sig'][0]==tl['sig']
        for n,w in enumerate(d['words']):
            if ab[0]<=(w[0]+w[1])/2<ab[1]:words.append([*w,f'{engine}{k:03}:{n}'])
    return sorted(words,key=lambda w:w[0])
def frame(t):return round(t/40)*40
def segment(words):
    costs={0:(0,0)}
    badlast='в во из у за а что по о на под с со от для без к не ни и мы я или но как чтобы он она это вы ты'.split()
    for j in range(1,len(words)+1):
        candidates=[]
        start,end,last,*_=words[j-1]
        gap=(words[j][0]-end) if j<len(words) else 2000
        cut=0 if gap>=450 else 1.5 if last[-1] in '.?!…' else 3.5 if last[-1] in ',;:—' else 6 if gap>=220 else 13 if last.lower() in badlast else 7.5
        count=-1
        internal=0
        for k in range(j-1,max(-1,j-20),-1):
            w=words[k]
            count+=len(w[2])+1
            length=end-w[0]
            if k<j-1:
                pause=words[k+1][0]-w[1]
                if length>6400 or count>56 or pause>=850:break
                internal+=3.5*(w[2][-1] in '.?!…')+max(0,pause-180)/60
            score=costs[k][0]+3.8+cut+max(0,count-41)**2*.045+max(0,20-count)*.08
            score+=max(0,1100-length)/125+max(0,count-(length+min(300,gap))*.018)*.18
            candidates.append((score+internal,k))
        costs[j]=min(candidates)
    groups=[]
    j=len(words)
    while j:
        k=costs[j][1]
        groups.append(words[k:j]);j=k
    return list(reversed(groups))
def build(words,limit,shots):
    out=[]
    for group in segment(words):
        t=group[0][0];e=max(w[1] for w in group)
        txt=' '.join(w[2] for w in group)
        out.append(dict(id=f'D{len(out)+1:04}',kind='dialogue',raw_start=t,raw_end=e,start=max(0,frame(t-100)),end=min(limit,frame(max(e+260,t+940))),ru=txt,confidence=min(w[3] for w in group),refs=[w[-1] for w in group],shot=bisect.bisect_right(shots,t)))
    for a,b in zip(out,out[1:]):
        if a['end']>b['start']-80:
            end=frame(min(max(a['raw_end']+40,b['start']-80),b['start']+40))
            end=max(a['start']+80,min(end,b['end']-160))
            a['end'],b['start']=end,end+80
    for d in out:
        if d['end']<=d['start']:raise ValueError(d)
    return out
def group(cues,n=95):
    k=0
    while k<len(cues):
        if len(cues)-k<n+32:end=len(cues)
        else:
            end=max(range(k+n-16,k+n+17),key=lambda i:min(4500,cues[i]['start']-cues[i-1]['end'])+620*(cues[i-1]['ru'][-1] in '?!….')+500*(cues[i]['shot']!=cues[i-1]['shot'])-abs(i-k-n)*45)
        yield cues[k:end]
        k=end
def clock(t):
    return f'{t//3600000:02}:{t//60000%60:02}:{t//1000%60:02}.{t%1000:03}'
def save_batches(p,out):
    dest=p/'work/batches'
    manifest=sha(p/'manifest.json')
    for n,items in enumerate(group(out),1):
        for d in items:d['batch']=f'{n:02}'
        key=hashlib.sha256((manifest+str(items)).encode()).hexdigest()[:12]
        data='# '+key+' '+clock(items[0]['start'])+'–'+clock(items[-1]['end'])+'\n'
        data+=''.join(f"{int(d['id'][1:])}\t{(d['end']-d['start'])/1000:g}\t{d['ru']}\n" for d in items)
        destfile=dest/f'{n:02}.tsv'
        if destfile.exists() and destfile.read_text()!=data:raise ValueError('批次已存在，请另存修订 '+str(destfile))
        write(destfile,data)
        print(n,len(items),items[0]['id'],items[-1]['id'],data.splitlines()[0])
    jsonl(p/'work/cues.jsonl',out)
def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('film',type=Path)
    ap.add_argument('--engine',default='p')
    ap.add_argument('--partial',action='store_true')
    ap.add_argument('--pilot',action='store_true')
    a=ap.parse_args()
    p=a.film
    with lock(p,'segment'):
        screen=p/'work/screen/shots.jsonl'
        basis=p/'work/batch-grid.json'
        # Persist the basis when starting dialogue work while frame selection is running.
        grid=read(basis) if basis.exists() else {'use_shots':screen.exists()}
        if not a.partial and not a.pilot and not basis.exists():write(basis,grid)
        shots=[x['ms'] for x in lines(screen)] if grid['use_shots'] else []
        words=tokens(p,a.engine,'pilot' if a.pilot else 'main',a.partial)
        out=build(words,read(p/'manifest.json')['video']['ms'],shots)
        print(len(words),'words,',len(out),'cues')
        if a.pilot or a.partial:
            jsonl(p/('work/pilot.jsonl' if a.pilot else 'work/preview.jsonl'),out)
            for x in out:print(clock(x['start']),x['ru'])
        else:save_batches(p,out)
if __name__=='__main__':main()
