"""Offline preflight viewer and portable, per-release evidence; no film-specific constants."""
from pathlib import Path
from urllib.parse import quote
from html import escape
import json
import fcntl
import os
import shutil

from cues import clock
from film import read, write, lines, jsonl, sha
from recheck import asset, home, digest


PAGE = '复核索引.html'


def display(out, groups, preview=False):
    """Each group has its own clock, evidence root and optional movie. Never fetch local JSON."""
    entries, parts = [], []
    def url(path):
        return quote(path.relative_to(out.parent).as_posix(), safe='/')
    for m, version, rows, base, movie in groups:
        n = m.get('part', 0)
        label = f"第 {n} 部 · " if n else ''
        label += m['title'] + ' ' + version
        parts.append(dict(n=n, label=label, movie=url(movie) if movie else None,
                          ratio=f"{m['video']['width']}/{m['video']['height']}"))
        for row in rows:
            obs = row.get('observation', {})
            old = row['old']
            pictures, recordings = [], []
            times = iter(row.get('times_ms', []))
            for a in row['assets']:
                path = asset(base, a['file'])
                pair = (a['label'], url(path))
                if path.suffix=='.wav':
                    recordings.append(pair)
                else:
                    stamp = next(times,None) if path.name.startswith('frame-') and a['file'].startswith('media/') else a.get('ms')
                    pictures.append((*pair,stamp))
            voice = row['kind']=='audio'
            if not pictures or len(recordings) != (2 if voice else 0):
                raise ValueError('索引缺少录音或前后帧 '+row['id'])
            notes = '\n\n'.join(f'{label}　{obs[key]}' for key,label in [
                ('agent','复核者'),('raw','原速'),('slow','慢放'),('frames','原画与前后帧'),
                ('suggestion','复核意见')] if key in obs and (key!='suggestion' or row['status']!='待裁定'))
            entries.append(dict(n=n, id=row['id'], key=f"{n}-{row['id']}",
                    voice=voice, title=row['title'], state=row['status'], notes=notes,
                    decision=row['decision'], changes=row['new'], prior=row.get('prior',[old] if old.get('zh') else []),
                    problem=old.get('doubt') or old.get('reason',''), start=old['start'],
                    end=old['end'], pictures=pictures, listen=recordings))
    if len(parts) != len({p['n'] for p in parts}) or len(entries)!=len({x['key'] for x in entries}):
        raise ValueError('重复分部或复核编号')
    m, version = groups[0][:2]
    title = m['title'] if len(parts)==1 else os.path.commonprefix(
        [g[0]['title'] for g in groups]).rstrip(' ··-—（(') or m['id']
    subtitle = version if len(parts)==1 else f'{len(parts)} 个分部'
    if m.get('edition'):
        subtitle += ' · '+m['edition']
    data = dict(title=title, year=m['year'], subtitle=subtitle, preview=preview,
                entries=entries, parts=parts)
    payload = json.dumps(data,ensure_ascii=False,separators=(',',':')).replace('<',r'\u003c')
    template = Path(__file__).with_name('review.html').read_text()
    write(out,template.replace('__REVIEW_DATA__',payload))
    return out


def preview(base, m, version, rows):
    return display(base/PAGE, [(m,version,rows,base,None)], preview=True)


def package(p, dest, movie, m, version, rows):
    """All referenced media travels with the delivery, including original and slowed audio."""
    src = home(p,version)
    target = dest/'evidence/recheck'
    doc = [f"# 《{m['title']}》{version}　成片前逐项复核",
           '[打开交互式复核索引](../复核索引.html)　·　[疑点清单](../疑点清单.md)',
           '对白含补句。画面包括在片中显示的文字和仍无法完整辨认的线索。按复核前编号计数。']
    if not rows:
        doc.append('本次没有需要逐项复核的疑点。')
    if target.is_symlink() or (dest/'evidence').is_symlink():
        raise ValueError('暂存复核附件不可指向外部目录')
    prior = dest/'research/recheck.jsonl'
    managed = {a['file'] for r in lines(prior) for a in r['assets']} if prior.is_file() else set()
    keep = set()
    for row in rows:
        k = row['id']
        old = row['old']
        doc.append(f"## [{k}](../复核索引.html#{m.get('part',0)}-{k})　{clock(old['start'])}　{row['title']}　·　{row['status']}")
        def text(d):
            return '　'.join(filter(None, [d.get('ru'),d.get('zh'),d.get('doubt') or d.get('reason')]))
        doc.append('原记录　'+text(old))
        obs = row.get('observation', {})
        for key,label in [('agent','复核者'),('raw','原速'),('slow','慢放'),
                          ('frames','原画与前后帧'),('suggestion','复核意见')]:
            if key in obs:
                doc.append(label+'　'+obs[key])
        doc.append('裁定　'+row['decision'])
        for e in row['new']:
            doc.append('本版　'+e['id']+'　'+text(e))
        links = []
        for a in row['assets']:
            path = asset(src,a['file'])
            dst = target/a['file']
            if dst.is_symlink() or target.resolve() not in dst.resolve().parents or dest.resolve() not in dst.resolve().parents:
                raise ValueError('复核附件路径不合法')
            if not dst.is_file() or sha(dst)!=a['sha256']:
                dst.parent.mkdir(parents=True,exist_ok=True)
                temp = dst.with_name(dst.name+'.copying')
                if temp.is_symlink():
                    raise ValueError('暂存附件路径不合法')
                shutil.copyfile(path,temp)
                if sha(temp)!=a['sha256']:
                    raise ValueError('复核附件与原记录不一致 '+a['file'])
                temp.replace(dst)
            keep.add(a['file'])
            label = escape(a['label']).replace('[','（').replace(']','）')
            links.append(f"[{label}](../{quote(dst.relative_to(dest).as_posix(),safe='/')})")
        doc.append('　·　'.join(links))
    # Remove only obsolete managed files inside the uncommitted staging area.
    if dest.name == '.building-'+version:
        for rel in managed - keep:
            if (target/rel).is_file():
                asset(target,rel).unlink()
    jsonl(dest/'research/recheck.jsonl',rows)
    write(dest/'research/recheck.md','\n\n'.join(doc)+'\n')
    return display(dest/PAGE,[(m,version,rows,target,movie)])


def combine(p):
    """Rebuild the cross-part index using installed versions, keeping cuts separate."""
    p = p.resolve()
    m = read(p/'manifest.json')
    if not m.get('part'):
        return
    edition = m.get('edition')
    root = (p.parents[1] if edition else p).parents[1]
    # Simultaneous part releases must see the latest set of published siblings.
    with (root/'.review-index.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        return combined_page(root,m,edition)


def combined_page(root,m,edition):
    groups = []
    for folder in sorted((root/'parts').glob('part-*'), key=lambda f:int(f.name.split('-')[1])):
        q = folder/'editions'/edition if edition else folder
        link = q/'deliveries/current'
        if not link.exists():
            continue
        d = link.resolve(strict=True)
        if d.parent != (q/'deliveries').resolve():
            raise ValueError('无效的分部交付目录')
        if not (d/PAGE).is_file():
            continue  # Historical versions have their own stable links.
        report = read(d/'验收报告.json')
        rows = lines(d/'research/recheck.jsonl')
        meta = read(q/'manifest.json')
        if (meta['id']!=m['id'] or meta.get('edition')!=edition or
            report['manifest']!=sha(q/'manifest.json') or report['version']!=d.name or
            digest(rows)!=report['recheck']['binding']['records']):
            raise ValueError('请核对分部复核版本 '+str(q))
        movie, = d.glob('*.mp4')
        groups.append((meta,d.name,rows,d/'evidence/recheck',movie))
    if groups:
        suffix = '-'+edition if edition else ''
        out = root/f'复核索引-合辑{suffix}.html'
        return display(out, groups)
