"""Offline browser smoke test. Use a delivery directory and optionally a local MP4."""
from pathlib import Path
import json
import sys
from playwright.sync_api import sync_playwright

base = Path(sys.argv[1]).resolve()
video = Path(sys.argv[2]).resolve() if len(sys.argv)>2 else next(base.glob('*.mp4'), None)
events = [json.loads(s) for s in (base/'evidence/events.jsonl').read_text().splitlines() if s]
notes = sorted((n for n in events if n['kind']=='note'), key=lambda n:(n['start'],n['id']))
spec = json.loads((base/'research/guide.json').read_text())
with sync_playwright() as tools:
    b = tools.chromium.launch(channel='chrome', headless=True, args=['--mute-audio','--disable-background-networking'])
    page = b.new_page(offline=True, viewport=dict(width=1280,height=800))
    errors = []
    page.on('pageerror',lambda e:errors.append(str(e)))
    page.on('request',lambda r: errors.append(r.url) if r.url.startswith(('http:', 'https:')) else None)
    page.goto((base/'典故导览.html').as_uri())
    cards = page.locator('article:visible')
    assert cards.count() == len(notes),errors
    rows = page.locator('article').evaluate_all('els=>els.map(el=>[el.id,el.querySelector("h2").textContent,el.querySelector(".time").textContent])')
    for (key,zh,time), n in zip(rows,notes):
        h,m,s = time.split(':')
        assert (key,zh)==(n['id'],n['zh'].strip())
        assert round((int(h)*3600+int(m)*60+float(s))*1000)==n['start']
    for t in set(tag for tags in spec['themes'].values() for tag in tags):
        page.locator('#filters button').filter(has_text=t+' ').click()
        assert cards.evaluate_all('els=>els.map(el=>el.id)')==[n['id'] for n in notes if t in spec['themes'][n['id']]]
    page.click('#reset')
    page.set_viewport_size(dict(width=375,height=820))
    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
    if notes:
        n = notes[len(notes)//2]
        page.fill('#q',n['id']+' '+n['zh'].split()[0])
        assert page.locator('#'+n['id']).is_visible()
        page.fill('#q','no-results-876xcv')
        assert not cards.count() and page.is_visible('#empty')
        if spec.get('routes'):
            page.click('#routes summary')
            page.locator('#routes a').first.click()
            assert page.is_visible('#'+spec['routes'][0]['ids'][0])
        page.click('#reset')
        page.locator('#'+n['id']+' .time').click()
        assert page.is_visible('#file')
        if video:
            page.set_input_files('#file',str(video))
            target = max(0,n['start']/1000-4)
            page.wait_for_function('t=>{const v=document.querySelector("video");return v.readyState>0 && !v.seeking && Math.abs(v.currentTime-t)<0.05}',arg=target,timeout=10000)
            page.click('#close')
            assert not page.is_visible('video')
    else:
        assert page.is_visible('#empty')
    assert not errors,errors
    print('offline guide OK',len(notes),'notes',len(spec.get('routes',[])),'routes','video seek',bool(notes and video))
    b.close()
