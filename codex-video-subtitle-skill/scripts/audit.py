"""Validate the coverage of the recognition and independent review records, including omissions."""
from film import *
from cues import tokens,clock
from assemble import optional,length,span
from collections import Counter
from models import pins
from compare import norm
def intervals(grid,length):
    assert grid[0][0]==0 and grid[-1][1]==length and all(a<b for a,b in grid)
    assert all(a[1]==b[0] for a,b in zip(grid,grid[1:]))
def check_speech(p,events):
    w=p/'work';r=w/'asr'
    m=read(p/'manifest.json')
    index=read(r/'timeline.json')
    assert index['sig']==sha(w/'audio.wav')==read(w/'pcm.json')['pcm']
    assert read(w/'pcm.json')['audio']==m['audio']['sha256']
    cues=lines(w/'cues.jsonl');dialogue=[d for d in events if d['kind']=='dialogue']
    speech=lines(r/'speech.jsonl')
    assert [[s['start'],s['end']] for s in speech]==index['spans']
    actual={d['id'] for d in dialogue}
    last={d['id']:d for d in lines(w/'reviews.jsonl')}
    skipped={d['id'] for d in cues if last[d['id']].get('zh')=='[SKIP]' and last[d['id']]['doubt']}
    assert {d['id'] for d in cues}=={i for i in actual if i.startswith('D')}|skipped
    primary=read(r/'profile.json') if (r/'profile.json').is_file() else dict(main='p',other='w',retry='p')
    intervals(index['main'],index['ms'])
    ranges=read(r/'retry.json')
    intervals(ranges,index['ms'])
    summary={};allgroups={}
    for label,engine,mode,grid in [('base',primary['main'],'main',index['main']),('alt',primary['retry'],'retry',ranges),(primary['other'],primary['other'],'main',index['main'])]:
        duration=0
        for i,(lo,hi) in enumerate(grid):
            packet=read(r/mode/engine/f'{i:03}.json')
            sig=packet['sig']
            assert sig[:4]==[index['sig'],m['language'],lo,hi] and sig[6]==list(pins.values())[int(engine=='w')]
            duration+=packet.get('elapsed',0)
        words=tokens(p,engine,mode)
        if label=='base':
            refs=[ref for c in cues for ref in c['refs']]
            for d in cues:
                assert d['id'] in actual|skipped
        else:
            paired=lines(r/(label+'-evidence.jsonl'))
            assert [c['id'] for c in cues]==[c['id'] for c in paired]
            groups=lines(r/(label+'-extra.jsonl'))
            allgroups.update({label+'-'+row['id']:row for row in groups})
            refs=[ref for row in paired+groups for ref in row['words']]
        assert Counter(refs)==Counter(x[-1] for x in words) and len(set(refs))==len(refs),label
        summary[label]={'engine':engine,'windows':len(grid),'tokens':len(refs),'seconds':round(duration,2)}
    audit=[];coverage=[]
    decisions={a['id']:a for a in optional(p/'research/resolutions.jsonl')}
    assert len(decisions)==len(optional(p/'research/resolutions.jsonl'))
    for ident,g in allgroups.items():
        if ident not in decisions:raise ValueError('需判读 '+ident+' '+g['text'])
        decision=decisions.pop(ident)
        assert decision['text']==g['text'] and decision['reason'] and (decision.get('target') in actual or not decision.get('target')),decision
        audit.append(dict(g,**decision))
    for s in speech:
        hits=[d['id'] for d in dialogue if d['start']<s['end']+200 and d['end']>s['start']-200]
        if hits:
            coverage.append(dict(s,events=hits,reason='对应成片事件'))
        else:
            decision=decisions.pop(s['id'],None)
            if not decision or not decision.get('reason'):raise ValueError('待判读 '+s['id'])
            target=decision.get('target')
            assert not target or target in actual
            coverage.append(dict(s,events=[target] if target else [],reason=decision['reason']))
    assert not any('-X' in k for k in decisions),list(decisions)
    jsonl(w/'coverage.jsonl',coverage);jsonl(w/'extra-review.jsonl',audit)
    final={e['id']:e for e in dialogue}
    changed=sum(norm(d['ru'])!=norm(final[d['id']]['ru']) for d in cues if d['id'] in actual)
    summary.update(vad=len(speech),unresolved_vad=sum(not a['events'] for a in coverage),extra=len(audit),excluded=sum(not a.get('target') for a in audit),
                   skipped=len(skipped),changed=changed,base_count=len(cues),batches=len({d['batch'] for d in cues}))
    return summary

def inspect_layout(events,layouts,m):
    alerts=[];prev=None
    w=round(1080*m['video']['width']/m['video']['height'])
    active=[]
    for e,d in zip(events,layouts,strict=True):
        assert e['id']==d['id']
        reasons=[]
        dur=e['end']-e['start']
        rate=lambda size:round(size*1000/dur,2)
        z=rate(length(e['zh']));r=rate(len(e['ru'])) if e['kind']=='dialogue' else 0
        if dur<840:reasons.append('短于0.84秒')
        if dur>7000:reasons.append('长于7秒')
        if z>9:reasons.append('中文读速')
        if r>17:reasons.append('原文读速')
        if max(map(length,e['zh'].splitlines()))>16:reasons.append('中文行长')
        if e['kind']=='dialogue':
            if len(e['ru'])>42:reasons.append('原文行长')
            if prev and e['start']-prev['end']<80:reasons.append('间隔')
            prev=e
        else:
            combined=length(e['zh'])+sum(length(k['zh'])*span(e,k)/(k['end']-k['start']) for k in events if k['kind']=='dialogue')
            if rate(combined)>9:reasons.append('同屏中文读速')
        active=[x for x in active if x[1]>e['start']]
        heights=sum(row[0] for row in d['sizes'])+12
        band=d['region'];y=e.get('pos_y',{'bottom':1030,'mid':538,'top':49,'side':995}[band])
        y0={'top':y,'bottom':y-heights,'mid':y-heights//2,'side':y-heights}[band]
        y1=y0+heights
        assert 0<y0<y1<1080 and max(row[-1] for row in d['sizes'])<w-45,(d,y0,y1)
        assert all(lo>=y1 or hi<=y0 for _,_,lo,hi in active),(e['id'],active)
        active.append((e['id'],e['end'],y0,y1))
        if min(x[0] for x in d['sizes'])<34:reasons.append('缩排字号')
        if reasons:alerts.append({'id':e['id'],'time':clock(e['start']),'ms':dur,'zhCPS':z,'ruCPS':r,'alerts':reasons})
    return alerts

def screen_check(p,events,m):
    folder=p/'work/screen'
    audit=read(folder/'audit.json');rows=lines(folder/'decisions.jsonl')
    target={e['id']:e for e in events if e['kind']=='screen'}
    assert audit['video_sha256']==m['video']['sha256']
    assert audit['event_count']==len(target)
    assert len(rows)==len({d['frame'] for d in rows})==audit['sampled']==audit['decisions']
    assert all(d.get('decision') and set(d['events'])<=set(target) for d in rows)
    for k,d in target.items():
        assert sha(p/d['evidence'])==audit['evidence_sha256'][k]
    return {k:v for k,v in audit.items() if k in ['decoded','last_frame_ms','sampled','frames_with_hits','hits','decisions','event_count','flagged','biggest_gap_ms']}
if __name__=='__main__':
    p=Path(sys.argv[1]).resolve()
    preview='--preview' in sys.argv
    m=read(p/'manifest.json')
    events=lines(p/('work/preview-events.jsonl' if preview else 'work/events.jsonl'))
    print(screen_check(p,events,m))
    if preview:
        a=inspect_layout(events,lines(p/'work/preview/layout.jsonl'),m)
        print('alerts',Counter(z for y in a for z in y['alerts']))
        print('high CPS',[(d['id'],d['zhCPS']) for d in a if d['zhCPS']>9])
    else:print(check_speech(p,events))
