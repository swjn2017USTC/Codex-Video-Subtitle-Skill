"""Bind a human/Codex draft or review to an exact batch. Input lines: number zh|ru|doubt|reason."""
from film import Path,sha,write,read,lock
import sys,re,argparse
from dispatch import Index,digest
def batch(p,b):
    src=(p/'work/batches'/f'{b}.tsv').read_text().splitlines()
    key=src[0].split()[1]
    return key,{int(i):(float(t),ru) for i,t,ru in [ln.split('\t',2) for ln in src[1:]]}
def parse(src):
    updates={}
    for line in src.splitlines():
        if not line.strip():continue
        key,data=line.strip().split(maxsplit=1)
        i=int(key.strip('D'))
        if i in updates:raise ValueError(f'重复 {i}')
        fields=[x.strip() for x in data.split('|')]
        if len(fields)>4 or any(x in data for x in ['{','}','\\','\t']):raise ValueError(line)
        updates[i]=fields+['']*(4-len(fields))
    return updates
def get(f):
    lines=f.read_text().splitlines()
    assert lines[0].startswith('# ')
    return lines[0][2:].split(),{int(x.split('\t')[0]):x.split('\t')[1:] for x in lines[1:]}
def coverage(spec,base):
    ids=set()
    for span in (spec or '').split(','):
        if not re.fullmatch(r'[0-9]+(-[0-9]+)?',span):raise ValueError('须明确已审编号范围')
        a,z=int(span.split('-')[0]),int(span.split('-')[-1])
        if a>z or z-a>=len(base):raise ValueError('范围错误')
        for n in range(a,z+1):
            if n in ids:raise ValueError('重复确认')
            ids.add(n)
    if ids!=set(base):raise ValueError('覆盖缺失或越界')
    return spec

def submit(p,stage,b,key,agent,src,*,ticket,covered=None,contributors=()):
    if not re.fullmatch(r'[0-9]+',b):raise ValueError('batch')
    with lock(p,'submit-'+b):
        return commit(p,stage,b,key,agent,src,ticket,covered,contributors)

def commit(p,stage,b,key,agent,src,ticket,covered,contributors):
    assert stage in ('draft','review','final') and re.fullmatch('[A-Za-z0-9_-]+',agent)
    if contributors and (stage!='draft' or agent in contributors or len(set(contributors))!=len(contributors or []) or
                         any(not re.fullmatch('[A-Za-z0-9_-]+',x) for x in contributors)):
        raise ValueError('仅初译可登记其他实际参与者')
    work=p/'work'
    k,ru=batch(p,b)
    assert k==key,(k,key)
    idx=Index(p)
    if ticket!=idx.ticket(b,stage):raise ValueError('所读版本已经失效')
    if stage!='draft':
        coverage(covered,ru)
        chain=verified(p,b,'review' if stage=='final' else 'draft',idx)
        authors={row[0] for row in chain.values()}
        draft_receipt=work/'draft'/(b+'.json')
        if draft_receipt.exists():authors.update(read(draft_receipt).get('contributors',[]))
        if agent in authors:raise ValueError('同人自审')
    out=work/stage/(b+'.tsv')
    prev={i:['',x,'',''] for i,(sec,x) in ru.items()}
    parent=work/'batches'/(b+'.tsv')
    if stage!='draft':
        parent=work/('review' if stage=='final' else 'draft')/(b+'.tsv')
        head,prev=get(parent)
        if head[0]!=key or head[1]==agent or set(prev)!=set(ru):raise ValueError('独立审校及版本要求')
    updates=parse(src)
    if (stage=='draft' and set(updates)!=set(ru)) or set(updates)-set(ru):
        raise ValueError(f'缺 {sorted(set(ru)-set(updates))} 多 {sorted(set(updates)-set(ru))}')
    content=''
    doubts=[]
    if stage!='draft' and any(not fields[3] for fields in updates.values()):raise ValueError('修改须给出审校依据')
    for i in ru:
        old=prev[i]
        new=updates.get(i,['']*4)
        zh,text,doubt=[old[n] if new[n] in ('','-') else ('' if n==2 and new[n]=='!' else new[n]) for n in range(3)]
        reason=new[3] or ('通过' if stage!='draft' and i not in updates else '语境校订' if text!=old[1] else '译文调整' if stage!='draft' else '初译')
        if not text or not zh or zh in ('-','?') or (zh=='[SKIP]' and not doubt):raise ValueError(i)
        if doubt:doubts.append(i)
        content+='\t'.join([str(i),zh,text,doubt,reason])+'\n'
    receipt=dict(ticket=ticket,actor=agent,contributors=sorted(contributors),covered=covered,doubts=doubts,body=digest(content),
                 evidence=idx.evidence(b)['evidence'],changes=sorted(updates))
    content=f'# {key} {agent} {sha(parent)} {digest(receipt)}\n'+content
    meta=out.with_suffix('.json')
    if out.exists() and out.read_text()!=content:
        write(work/'history'/stage/(b+'-'+sha(out)[:12]+'.tsv'),out.read_text())
        if meta.exists():write(work/'history'/stage/(b+'-'+sha(out)[:12]+'.json'),read(meta))
    write(meta,receipt)
    write(out,content)
    print(stage,b,len(ru),agent,'ok')
def verified(p,b,stage='review',idx=None):
    key,base=batch(p,b)
    parent=p/'work/batches'/(b+'.tsv')
    rows={};agents=set()
    for k in ('draft','review','final'):
        target=p/'work'/k/(b+'.tsv')
        head,items=get(target)
        assert head[0]==key and head[1] not in agents and head[2]==sha(parent) and list(items)==list(base),(k,b,head)
        assert all(len(v)==4 and v[0] and v[1] for v in items.values())
        meta=target.with_suffix('.json')
        if len(head)!=3 or meta.exists() or (p/'work/strict-review').exists():
            if len(head)!=4 or not meta.is_file():raise ValueError(('缺审校凭据',b,k))
            idx=idx or Index(p)
            item=read(meta)
            if digest(item)!=head[3] or item['actor']!=head[1] or item['ticket']!=idx.ticket(b,k) or item['body']!=digest(target.read_text().split('\n',1)[1]) or item['doubts']!=[i for i,r in items.items() if r[2]]:
                raise ValueError(('版本或凭据失效，重查本批和关联场景',b,k))
            if k!='draft':coverage(item['covered'],base)
            else:agents.update(item.get('contributors',[]))
        agents.add(head[1]);rows[k]=(head[1],items)
        parent=target
        if stage==k:break
    return rows
if __name__=='__main__':
    if not __debug__:raise RuntimeError('do not disable assertions')
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('p',type=Path)
    for k in ('stage','batch','key','agent'):ap.add_argument(k)
    ap.add_argument('--ticket',required=True)
    ap.add_argument('--covered')
    ap.add_argument('--contributor',action='append',default=[])
    a=ap.parse_args()
    submit(a.p,a.stage,a.batch,a.key,a.agent,sys.stdin.read(),ticket=a.ticket,covered=a.covered,contributors=a.contributor)
