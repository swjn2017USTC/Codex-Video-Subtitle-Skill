"""Bind a human/Codex draft or review to an exact batch. Input lines: number zh|ru|doubt|reason."""
from film import Path,sha,write,lines,read,jsonl
import argparse,sys,re,hashlib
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
def submit(p,stage,b,key,agent,src):
    assert stage in ('draft','review','final') and re.fullmatch('[A-Za-z0-9_-]+',agent)
    work=p/'work'
    k,ru=batch(p,b)
    assert k==key,(k,key)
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
    content=f'# {key} {agent} {sha(parent)}\n'
    for i in ru:
        old=prev[i]
        new=updates.get(i,['']*4)
        zh,text,doubt=[old[n] if new[n] in ('','-') else ('' if n==2 and new[n]=='!' else new[n]) for n in range(3)]
        reason=new[3] or ('通过' if stage!='draft' and i not in updates else '语境校订' if text!=old[1] else '译文调整' if stage!='draft' else '初译')
        if not text or not zh or zh in ('-','?') or (zh=='[SKIP]' and not doubt):raise ValueError(i)
        content+='\t'.join([str(i),zh,text,doubt,reason])+'\n'
    if out.exists() and out.read_text()!=content:
        write(work/'history'/stage/(b+'-'+sha(out)[:12]+'.tsv'),out.read_text())
    write(out,content)
    print(stage,b,len(ru),agent,'ok')
def verified(p,b,stage='review'):
    key,base=batch(p,b)
    parent=p/'work/batches'/(b+'.tsv')
    rows={};agents=set()
    for k in ('draft','review','final'):
        target=p/'work'/k/(b+'.tsv')
        head,items=get(target)
        assert head[0]==key and head[1] not in agents and head[2]==sha(parent) and list(items)==list(base),(k,b,head)
        assert all(len(v)==4 and v[0] and v[1] for v in items.values())
        agents.add(head[1]);rows[k]=(head[1],items)
        parent=target
        if stage==k:break
    return rows
if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('film',type=Path,help='影片、分部或剪辑的目录')
    parser.add_argument('stage',choices=('draft','review','final'))
    parser.add_argument('batch',help='批次，如 01')
    parser.add_argument('key',help='来自对应 batches 文件的首行第二列')
    parser.add_argument('agent',help='实际提交者的唯一标识')
    args=parser.parse_args()
    if not re.fullmatch('[0-9]+',args.batch):parser.error('请使用数字批号')
    submit(args.film,args.stage,args.batch,args.key,args.agent,sys.stdin.read())
