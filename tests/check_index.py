"""Optional local-only smoke test with Playwright and a separate temporary profile."""
from pathlib import Path
import sys,json,time
from playwright.sync_api import sync_playwright

base=Path(sys.argv[1]).resolve()
output=base.parent.parent/'work/verify'
output.mkdir(exist_ok=True,parents=True)
report=json.loads((base/'验收报告.json').read_text())
counts=report['counts']
flags=report['issues']
counts.update(all=sum(counts.values()),doubt=flags.get('对白',0)+flags.get('画面',0))
counts['extra']=sum(flags.values())-counts['doubt']
with sync_playwright() as tools:
    browser=tools.chromium.launch(channel='chrome',headless=True,args=['--mute-audio','--disable-background-networking'])
    page=browser.new_page(viewport={'width':1280,'height':780})
    errors=[]
    page.on('pageerror',lambda e:errors.append(str(e)))
    page.on('console',lambda msg: errors.append(msg.text) if msg.type=='error' else None)
    page.route('https://**/*',lambda r:r.abort())
    page.route('http://**/*',lambda r:r.abort())
    page.goto((base/'观影索引.html').as_uri(),wait_until='domcontentloaded')
    def until(fn):
        deadline=time.monotonic()+10
        while time.monotonic()<deadline:
            if page.eval_on_selector('video','v=>'+fn):return
            page.wait_for_timeout(60)
        raise ValueError(fn,errors)
    until('v.readyState>0 || !!v.error')
    print('duration',page.eval_on_selector('video','v=>v.duration'),errors)
    assert not page.eval_on_selector('video','v=>!!v.error')
    for kind,n in counts.items():
        page.click('[data-mode='+kind+']')
        actual=page.locator('.row').count()
        print(kind,actual)
        assert actual==n
    page.click('[data-mode=all]')
    events=[json.loads(x) for x in (base/'evidence/events.jsonl').read_text().splitlines()]
    chosen=next((x for x in events if x['kind']=='screen' and x.get('doubt') and x['end']-x['start']>=4000),events[len(events)//2])
    page.fill('#q',chosen['id'])
    row=page.locator('.row').first
    assert chosen['zh'] in row.inner_text(timeout=2000)
    print(chosen['id'],chosen['start'])
    page.eval_on_selector('video','v=>v.muted=true')
    row.click()
    until('!v.paused && !v.seeking && v.readyState>=2')
    ts=page.eval_on_selector('video','v=>v.currentTime')
    print('seek',ts)
    page.click('#speed')
    assert abs(page.eval_on_selector('video','v=>v.playbackRate')-.85)<.01
    page.click('#locate')
    assert max(0,chosen['start']/1000-1.1)<=ts<chosen['start']/1000+2
    page.wait_for_selector('.row[aria-current=true]',timeout=3500)
    page.eval_on_selector('video','v=>v.pause()')
    assert page.locator('.row').count()==counts['all']
    page.screenshot(path=str(output/'desktop.png'))
    page.set_viewport_size({'width':390,'height':844})
    assert page.evaluate('document.documentElement.scrollWidth<=390')
    page.click('[data-mode=doubt]')
    page.screenshot(path=str(output/'mobile.png'))
    browser.close()
    assert not errors,errors
    print('OK')
