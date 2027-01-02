"""An entirely local, seekable index of the actual MP4 and editorial evidence."""
from pathlib import Path
from html import escape
from urllib.parse import quote
from film import json,write

def index(dest,m,events,issues):
    rows=[]
    for d in events:
        rows.append([d['start'],d['end'],d['id'],d['kind'],d['zh'],d['ru'],d.get('doubt') or '',d.get('explanation','')])
    for start,end,i,k,ru,zh,why,base,alt,other,ev in issues:
        if k in ['画面','对白']:continue
        rows.append([start,end,i,'extra',k,base or ru,why,''])
    rows.sort()
    title=escape(m['title'])
    video=quote(next(dest.glob('*.mp4')).name)
    payload=json.dumps(rows,ensure_ascii=False,separators=(',',':')).replace('<',r'\u003c')
    page=Path(__file__).with_name('index.html').read_text(encoding='utf-8')
    link='<a href="复核索引.html" style="color:inherit">逐项复核 ↗</a>' if (dest/'复核索引.html').is_file() else ''
    if (dest/'典故导览.html').is_file():link+='<a href="典故导览.html" style="color:inherit">典故导览 ↗</a>'
    page=page.replace('@REVIEW@',link).replace('@VIDEO@',video).replace('@YEAR@',str(m['year'])).replace('@TITLE@',title)
    write(dest/'观影索引.html',page.replace('@DATA@',payload))
