"""Build the local guide from the exact notes used in a delivery."""
import json
import re
from collections import Counter
from film import ROOT, read, write

THEMES = ('宗教', '历史', '政治', '文学', '语言双关')
PAGE = '典故导览.html'
TEMPLATE = ROOT / 'assets/guide.html'


def text(value, key):
    if not isinstance(value, str) or value.strip() in ('', '待核', '待补', 'TODO', '?'):
        raise ValueError(f'典故导览缺少有效的 {key}')
    return value.strip()


def prepare(p, m, events, version):
    path = p / 'research/guide.json'
    if not path.is_file():
        raise ValueError(f'电影须完成五类典故复核，缺少 {path}，见 references/allusions.md')
    spec = read(path)
    if not isinstance(spec, dict) or not isinstance(spec.get('review'), dict):
        raise ValueError('guide.json 缺少五类复核记录 review')
    for category in THEMES:
        text(spec['review'].get(category), f'review.{category}')
    themes = spec.get('themes')
    if not isinstance(themes, dict):
        raise ValueError('guide.json 缺少编号分类表 themes')
    notes, seen, counts = [], set(), Counter()
    for event in events:
        if event['kind'] != 'note':
            continue
        key = text(event.get('id'), 'id')
        if not re.fullmatch(r'N[0-9]+', key) or key in seen or key != event['id']:
            raise ValueError(f'注释编号错误或重复 {key}')
        seen.add(key)
        start, end = event.get('start'), event.get('end')
        if type(start) is not int or type(end) is not int or not 0 <= start < end <= m['video']['ms']:
            raise ValueError(f'注释时间越界 {key}')
        tags = themes.get(key)
        if (not isinstance(tags, list) or not tags or
                any(t not in (*THEMES, '其他') for t in tags) or len(set(tags)) != len(tags)):
            raise ValueError(f'核对 {key} 的主题分类 {tags}')
        counts.update(tags)
        notes.append(dict(id=key, start=start, end=end, tags=tags, **{
            k: text(event.get(k), f'{key}.{k}') for k in ('zh', 'explanation', 'source')}))
    if seen != set(themes):
        raise ValueError(f'分类表有未上屏编号 {sorted(set(themes)-seen)}')
    routes = spec.get('routes', [])
    if not isinstance(routes, list):
        raise ValueError('routes 应为列表')
    for route in routes:
        if not isinstance(route, dict):
            raise ValueError('导读线索格式错误')
        text(route.get('title'), 'routes.title')
        ids = route.get('ids')
        if (not isinstance(ids, list) or not ids or
                any(not isinstance(i, str) or i not in seen for i in ids) or len(set(ids)) != len(ids)):
            raise ValueError(f'导读线索编号错误 {ids}')
    labels = [str(m['year'])]
    if m.get('part') is not None:
        labels.append(f"第 {m['part']} 部")
    if m.get('edition'):
        labels.append(m['edition'])
    labels.append(version)
    data = dict(title=m['title'], edition=' · '.join(labels), routes=routes,
                counts={t: counts[t] for t in (*THEMES, '其他') if counts[t]},
                notes=sorted(notes, key=lambda n: (n['start'], n['id'])))
    for k in ('intro', 'references'):
        data[k] = text(spec[k], k) if k in spec else ''
    return spec, data


def render(dest, prepared):
    page = dest / PAGE
    _, data = prepared
    payload = json.dumps(data, ensure_ascii=False, separators=(',', ':')).replace('<', r'\u003c')
    template = TEMPLATE.read_text()
    if template.count('@GUIDE@') != 1:
        raise ValueError('典故导览模板错误')
    write(page, template.replace('@GUIDE@', payload))
    return dict(file=PAGE, notes=len(data['notes']), themes=data['counts'], routes=len(data['routes']))
