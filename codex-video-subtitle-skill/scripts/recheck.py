"""Collect *all* open readings before export. Codex assigns the actual listening and reading."""
from collections import Counter
from pathlib import Path
import hashlib
import json
import re
import tempfile

from PIL import Image
from film import read, write, lines, sha, media
from recheck_media import packets


def digest(obj):
    data = json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
    return hashlib.sha256(data.encode()).hexdigest()


def home(p, version):
    if not re.fullmatch(r'v\d{3,}', version):
        raise ValueError('版本号无效')
    return p/'work/recheck'/version


def inventory(p, events, *, previous=False):
    """D/U = spoken cues, V = on-screen cues, B = objects not fully read, even off-screen."""
    current = {}
    cues = {d['id']: d for d in events}
    if len(cues) != len(events):
        raise ValueError('合稿出现重复编号')
    src = (p/'deliveries/current' if previous else p)/'research/unreadable.jsonl'
    unread = lines(src) if src.exists() else []
    ms = read(p/'manifest.json')['video']['ms']
    marked = [(d, {'dialogue': '[DU]', 'screen': 'V'}.get(d.get('kind')))
              for d in events if d.get('doubt')]
    for d, prefix in marked + [(d,'B') for d in unread]:
        k = d['id']
        if (not prefix or not re.fullmatch(prefix+r'[0-9]+', k) or k in current or
                not all(type(d[t]) is int for t in ('start','end')) or
                not 0 <= d['start'] < d['end'] <= ms or
                not str(d.get('reason' if prefix == 'B' else 'doubt') or '').strip()):
            raise ValueError('复核编号、时段或疑因错误 '+k)
        current[k] = d
    return current


def intake_items(p, events):
    """Carry forward open IDs even when an editor has already cleared them before a revision."""
    prior = p/'deliveries/current'
    current = inventory(p,events)
    if not prior.exists():
        return current
    if read(prior/'验收报告.json')['manifest'] != sha(p/'manifest.json'):
        raise ValueError('上一版与本次复核的片源不同，需核对分部和剪辑')
    old = inventory(p,lines(prior/'evidence/events.jsonl'),previous=True)
    return old | {k:d for k,d in current.items() if k not in old}


def asset(base, file):
    path = base/file
    if (Path(file).is_absolute() or '..' in Path(file).parts or path.is_symlink()
            or not path.is_file() or base.resolve() not in path.resolve().parents):
        raise ValueError(f'证据文件缺失或路径不合法 {file}')
    return path


def ticket(queue, entry):
    return digest([queue['source'], queue['version'], entry['old'],
                   entry['times_ms'], entry['assets']])


def load_queue(p, version):
    base = home(p, version)
    q = read(base/'queue.json')
    if (q['source'] != sha(p/'manifest.json') or q['version'] != version
            or q['fingerprint'] != digest(q['items'])):
        raise ValueError('复核清单与片源、版本或原始快照不符')
    for k, t in q['items'].items():
        if t['old']['id'] != k or t['ticket'] != ticket(q, t):
            raise ValueError('复核取证记录已改变 '+k)
    return q


def collect(p, version, events, sources=None):
    """Append discoveries. A cleared doubt is never dropped from the original queue."""
    base = home(p, version)
    m, v, a = sources if sources else media(p)
    qfile = base/'queue.json'
    if (p/'deliveries'/version).exists():
        raise FileExistsError('已发布，请为修订选择新编号')
    if qfile.exists():
        q = load_queue(p, version)
    else:
        q = dict(source=sha(p/'manifest.json'), version=version, items={})
    for sub in ['observations', 'details']:
        (base/sub).mkdir(parents=True, exist_ok=True)
    current = intake_items(p, events)
    items = q['items']
    # Persist the intake before extracting anything, even if ffmpeg is interrupted.
    intake = base/'intake.json'
    old = read(intake) if intake.exists() else {}
    if old and (old['source'] != q['source'] or old['version'] != version):
        raise ValueError('复核任务来自其他片源或版本')
    initial = old.get('items', {})
    if not set(items) <= set(initial):
        raise ValueError('复核原始清单丢失')
    for k, row in initial.items():
        if k in items and items[k]['old'] != row:
            raise ValueError('复核前的记录发生变化 '+k)
    for k, row in current.items():
        initial.setdefault(k, row)
    write(intake, dict(source=q['source'], version=version, items=initial))
    def save():
        q['fingerprint'] = digest(items)
        write(qfile, q)
    save()
    # Only restore missing/damaged original assets when fresh extraction matches the
    # exact packet previously heard or seen. Never replace a specialist's own detail.
    repair = []
    for k, task in items.items():
        try:
            checked_assets(base, task)
        except ValueError:
            repair.append((task['old'], k[0] in 'DU'))
    if repair:
        with tempfile.TemporaryDirectory(dir=base) as folder:
            scratch = Path(folder)
            for d, stamps, assets in packets(m, v, a, repair, scratch):
                k = d['id']
                if stamps != items[k]['times_ms'] or assets != items[k]['assets']:
                    raise ValueError('重取证据与原始记录不一致，需重新复核 '+k)
                for info in assets:
                    dst = base/info['file']
                    if base.resolve() not in dst.resolve().parents or dst.is_symlink():
                        raise ValueError('原始复核文件路径不合法 '+k)
                    if not dst.exists() or sha(dst)!=info['sha256']:
                        dst.parent.mkdir(parents=True,exist_ok=True)
                        (scratch/info['file']).replace(dst)
                print('已从原片恢复并核对取证文件', k, flush=True)
    todo = [(d, k[0] in 'DU') for k, d in initial.items() if k not in items]
    for d, stamps, assets in packets(m, v, a, todo, base):
        k = d['id']
        t = dict(old=d, times_ms=stamps, assets=assets)
        t['ticket'] = ticket(q, t)
        items[k] = t
        save()
        print('已备原声与口型' if k[0] in 'DU' else '已备前后帧', k, flush=True)
    return q


def checked_assets(base, item):
    for a in item['assets']:
        if sha(asset(base, a['file'])) != a['sha256']:
            raise ValueError('原始复核证据校验失败 '+a['file'])


def observations(base, k, t):
    f = base/'observations'/f'{k}.json'
    if not f.is_file():
        raise ValueError(f'缺少子智能体逐项记录 {f}')
    if f.is_symlink():
        raise ValueError('子智能体记录不能使用符号链接 '+k)
    d = read(f)
    required = ['agent', 'title', 'frames', 'suggestion']
    if k[0] in 'DU':
        required += ['raw', 'slow']
    if d.get('id') != k or d.get('ticket') != t['ticket']:
        raise ValueError('子智能体记录对应其他证据 '+k)
    for key in required:
        if not isinstance(d.get(key), str) or not d[key].strip() or d[key].strip() in {'-', '待复核', 'TODO'}:
            raise ValueError(f'{k} 复核记录缺少 {key}')
    if d['agent'].strip().casefold() in {'root', '/root', 'main', '主对话'}:
        raise ValueError('需由实际复听或看图的子智能体署名 '+k)
    extras = []
    for pic in d.get('images', []):
        rel = pic['file']
        if (not rel.startswith(f'details/{k}/') or Path(rel).suffix.lower() not in {'.png','.jpg','.jpeg','.webp'}
                or not pic['label'].strip()):
            raise ValueError('补图请放在对应编号的 details 目录 '+k)
        path = asset(base, rel)
        with Image.open(path) as image:
            image.verify()
        extra = dict(file=rel, label=pic['label'], sha256=sha(path))
        if 'ms' in pic:
            if type(pic['ms']) is not int or pic['ms']<0:
                raise ValueError('补图时间必须是本部片源的毫秒数 '+k)
            extra['ms'] = pic['ms']
        extras.append(extra)
    return d, extras


def choices(base):
    file = base/'decisions.jsonl'
    rows = lines(file) if file.is_file() else []
    result = {d['id']: d for d in rows}
    if len(result) != len(rows):
        raise ValueError('复核裁定编号重复')
    return result


def check_result(k, row, pending, cues):
    voice = k[0] in 'DU'
    allowed = {'已核定','仍有疑点','排除'} if voice else {'核清','部分','未辨','排除'}
    status = row.get('status')
    if (status not in allowed or not isinstance(row.get('decision'), str)
            or row['decision'].strip() in {'','-','TODO','待复核'}):
        raise ValueError('裁定缺少结论或依据 '+k)
    links = row.get('links', [])
    if not isinstance(links,list) or any(i not in cues for i in links):
        raise ValueError('关联字幕不存在 '+k)
    ids = list(dict.fromkeys(([k] if k in cues else []) + links))
    related = [cues[i] for i in ids]
    if status == '排除' and k in cues:
        raise ValueError('排除的原条目仍在字幕中 '+k)
    if k[0] != 'B' and status != '排除' and not any(
            x['kind'] == ('dialogue' if voice else 'screen') for x in related):
        raise ValueError('请关联实际定稿条目 '+k)
    if (status in {'仍有疑点','部分','未辨'}) != (k in pending):
        raise ValueError('复核结论与现存疑点不一致，请核对 doubt 或 unreadable.jsonl '+k)
    return related


def compile_review(p, version, events, draft=False):
    """Validate source, coverage, raw evidence, specialist notes, decisions and the actual final text."""
    base = home(p, version)
    queue = load_queue(p, version)
    items = queue['items']
    initial = read(base/'intake.json')
    pending = inventory(p, events)
    if (initial != dict(source=queue['source'], version=version,
                        items={k:t['old'] for k,t in items.items()}) or not set(intake_items(p,events)) <= set(items)):
        raise ValueError('发现新增或缺少的疑点，先用 flow.py recheck 补齐取证')
    cues = {d['id']:d for d in events}
    decisions = choices(base)
    answers = {f.stem for f in (base/'observations').glob('*.json')}
    if not draft:
        for label, ids in [('子智能体复核', answers), ('主对话裁定', set(decisions))]:
            if ids != set(items):
                raise ValueError(label+'缺项或多项 '+', '.join(sorted(ids ^ set(items))))
    rows = []
    for k, task in items.items():
        checked_assets(base, task)
        old = task['old']
        voice = k[0] in 'DU'
        rec = dict(id=k, kind='audio' if voice else 'visual', old=old,
                   ticket=task['ticket'], times_ms=task['times_ms'], assets=task['assets'],
                   title=old.get('zh') or old.get('reason',k)[:32],
                   status='待复核', decision='', new=[])
        if k in answers:
            obs, extras = observations(base, k, task)
            if any('ms' in pic and pic['ms']>=read(p/'manifest.json')['video']['ms'] for pic in extras):
                raise ValueError('补图时刻超出片长 '+k)
            rec.update(observation=obs, title=obs['title'], assets=task['assets']+extras,
                       decision=obs['suggestion'], status='待裁定')
        if k in decisions and k in answers:
            choice = decisions[k]
            related = check_result(k, choice, pending, cues)
            # Reusing a number for a different scene must not transfer a prior listening decision.
            now = pending.get(k, cues.get(k))
            if now and min(old['end'],now['end']) <= max(old['start'],now['start']):
                raise ValueError('同一编号已移至另一时段，另立编号并复核 '+k)
            rec.update(status=choice['status'], decision=choice['decision'], new=related)
        rows.append(rec)
    rows.sort(key=lambda r:(r['old']['start'],r['id']))
    binding = dict(source=queue['source'], version=version, queue=queue['fingerprint'],
                   events=digest(events), pending=digest(pending), records=digest(rows))
    return rows, binding

def summary(rows, binding):
    audio = [x for x in rows if x['kind']=='audio']
    return dict(binding=binding, dialogue=len(audio), visual=len(rows)-len(audio),
                counts=dict(Counter(x['status'] for x in rows)))


def prepare_review(p, version, events, finalize=False, sources=None):
    from review_index import preview
    base = home(p, version)
    q = collect(p, version, events, sources)
    seal = finalize or not q['items']
    rows, binding = compile_review(p, version, events, draft=not seal)
    result = summary(rows,binding)
    page = preview(base, read(p/'manifest.json'), version, rows)
    print('复核索引', page, '对白', result['dialogue'], '画面', result['visual'], result['counts'])
    if seal:
        write(base/'ready.json', result)
        print('已绑定本次合稿、证据和裁定，可以暂存成片。')
    else:
        for status in ('待复核','待裁定'):
            ids = [d['id'] for d in rows if d['status']==status]
            if ids:
                print(status, ' '.join(ids))
        print('按项目技能分派并逐项裁定，更新合稿后运行 flow.py recheck ... --finalize。')
    return rows, result


def require_ready(p, version, events, sources):
    """Used by stage and publish before the encoder, including cache hits."""
    base = home(p, version)
    if not (base/'ready.json').is_file():
        prepare_review(p, version, events, sources=sources)
        if not (base/'ready.json').is_file():
            raise ValueError(f'成片前请先完成子智能体复核和裁定，再用 flow.py recheck ... --finalize。见 {base}')
    rows, binding = compile_review(p, version, events)
    result = summary(rows,binding)
    if result != read(base/'ready.json'):
        raise ValueError('复核后合稿或证据已变，请重新核对变更并运行 recheck --finalize')
    from review_index import preview
    preview(base, sources[0], version, rows)
    return rows, result


def advice(p, version, events):
    base = home(p,version)
    if not (base/'queue.json').exists():
        n = len(intake_items(p, events))
        return f'成片前运行 recheck。当前 {n} 项，分派子智能体逐项复听和核读。'
    try:
        rows, binding = compile_review(p, version, events, draft=True)
        for label in ('待复核','待裁定'):
            ids = [x['id'] for x in rows if x['status']==label]
            if ids:
                return f'{label} {len(ids)} 项，见 {base}  '+', '.join(ids)
        if not (base/'ready.json').exists() or summary(rows,binding) != read(base/'ready.json'):
            return '核对合稿并执行 recheck --finalize，生成复核索引'
    except (ValueError, OSError, KeyError) as e:
        return '需恢复 recheck '+str(e)
    import allusions
    try:
        guide = allusions.prepare(p, read(p/'manifest.json'), events, version)
    except ValueError as e:
        return '对白与画面逐项复核已完成。请补齐典故导览资料。'+str(e)
    extra = '，暂存后核对典故导览和上屏注释' if guide else ''
    return '逐项复核已完成，抽看样片并进行 stage、publish、verify'+extra
