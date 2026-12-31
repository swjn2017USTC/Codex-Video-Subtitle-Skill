"""Verify file:// review pages, locally with muted Chrome. Accepts one or more HTML paths."""
from pathlib import Path
import sys
import time
from playwright.sync_api import sync_playwright


def check(browser, path):
    page = browser.new_page(viewport={'width': 1392, 'height': 908})
    errors = []
    page.on('pageerror',lambda e: errors.append(str(e)))
    page.on('console',lambda m: errors.append(m.text) if m.type=='error' else None)
    page.route('https://**/*',lambda r:r.abort())
    page.route('http://**/*',lambda r:r.abort())
    page.set_default_timeout(8000)

    def until(expr):
        start=time.monotonic()
        while not page.evaluate('()=>('+expr+')'):
            page.wait_for_timeout(75)
            if time.monotonic()-start>12:
                raise AssertionError((expr,page.evaluate('[player.error?.message,player.currentTime,current?.id,player.readyState,player.seeking]')))

    try:
        page.goto(path.resolve().as_uri(),wait_until='domcontentloaded')
        count,preview,parts=page.evaluate('[entries.length,preview,parts]')
        print(path,count,'preview' if preview else 'final',flush=True)
        assert page.locator('.entry').count()==count
        if not count:
            assert page.locator('#nothing').is_visible() and page.locator('#q').is_disabled()
            assert not errors
            return
        voices=images=0
        for i in range(count):
            if i:
                page.locator('.entry').nth(i).click()
            assert page.evaluate("i=>current===entries[i] && '#'+current.key===location.hash",i)
            until("$('#shot').complete && $('#shot').naturalWidth>0")
            assert page.evaluate("$('#shot').src===$('#full').href")
            if preview:
                assert not page.locator('video').is_visible() and not page.evaluate("player.src")
            else:
                until('player.readyState>=2 && !player.seeking')
                assert page.evaluate("player.src===new URL(film(current.n).movie,location.href).href")
                assert page.evaluate("Math.abs(player.currentTime-Math.max(0,current.start/1000-1.1))<.13")
            voice=page.evaluate('current.voice')
            assert page.locator('audio').count()==(2 if voice else 0)
            if voice:
                until("[...document.querySelectorAll('audio')].every(a=>a.readyState>=1&&a.duration>0)")
                if not voices:
                    page.evaluate("async()=>{for (let a of document.querySelectorAll('audio')) await a.play()}")
                    assert page.evaluate("document.querySelectorAll('audio')[0].paused")
                    page.evaluate('stop()')
                voices+=1
            images+=page.evaluate("""async()=>{
                for(const [name,path] of current.pictures){
                    const im=new Image();im.src=path;await im.decode();
                    if(!im.naturalWidth||!im.naturalHeight)throw Error(path)
                }
                return current.pictures.length;
            }""")
            supplemental=page.locator('#supplements button')
            if supplemental.count():
                supplemental.last.click()
                until("$('#shot').complete && $('#shot').naturalWidth>0")
                assert page.evaluate("$('#shot').src.includes('details/'+current.id+'/')")
                assert supplemental.last.get_attribute('aria-pressed')=='true'
            if i==0 and not preview:
                page.locator('#pace').click()
                assert page.evaluate('player.playbackRate===.5')
                page.locator('#pace').click()
                page.locator('#forward').click()
                page.locator('#jump').click()
                until('!player.seeking')
                assert page.evaluate("Math.abs(player.currentTime-Math.max(0,current.start/1000-1.1))<.13")
        key=page.evaluate('current.key')
        page.reload(wait_until='domcontentloaded')
        assert page.evaluate('current.key')==key
        page.locator('#q').fill('zzz__unmatched__zzz')
        assert page.locator('#nothing').is_visible() and not page.locator('#detail').is_visible()
        page.locator('#q').fill('')
        for g,n in [('voice',voices),('visual',count-voices),('clear',page.evaluate('entries.filter(clear).length'))]:
            page.locator('#group').select_option(g)
            assert page.locator('.entry').count()==n
        page.locator('#group').select_option('')
        if len(parts)>1:
            for part in parts:
                n=part['n']
                page.locator('#part').select_option(str(n))
                assert page.locator('.entry').count()==page.evaluate('n=>entries.filter(e=>e.n===n).length',n)
            page.locator('#part').select_option('')
        page.locator('#q').fill(page.evaluate('entries[0].id').lower())
        assert page.locator('.entry').count()>=1
        page.locator('#q').fill('')
        if count>1:
            page.locator('.entry').first.click()
            page.locator('#next').click()
            page.locator('#prev').click()
            assert page.evaluate('current===entries[0]')
        if not preview:
            # A single item can refer to several appearances of the same object.
            index=page.evaluate("entries.findIndex(e=>e.changes.length>1)")
            if index<0:
                index=page.evaluate("entries.findIndex(e=>e.changes.length>0)")
            if index>=0:
                page.locator('.entry').nth(index).click()
                until('player.readyState>=2 && !player.seeking')
                key,identifier,start,end,pictures=page.evaluate("""()=>{
                    const c=current.changes.at(-1)
                    return [current.key,c.id,c.start,c.end,current.pictures]
                }""")
                page.locator('#text .quote button').last.click()
                until('player.readyState>=2 && !player.seeking')
                target='#'+key+'/'+identifier
                assert page.evaluate('location.hash')==target
                assert abs(page.evaluate('player.currentTime')-max(0,start/1000-1.1))<.13
                page.reload(wait_until='domcontentloaded')
                until('player.readyState>=2 && !player.seeking')
                midpoint=(start+end)//2
                frames=[p[2] for p in pictures if len(p)>2 and p[2] is not None and start<=p[2]<end]
                expected=min(frames,key=lambda t:abs(t-midpoint)) if frames else midpoint
                assert page.evaluate('location.hash')==target and page.evaluate('player.paused')
                assert abs(page.evaluate('player.currentTime')-expected/1000)<.13
                if frames:
                    assert page.evaluate("current.pictures[+$('#choices').value][2]")==expected
        page.set_viewport_size({'width':390,'height':844})
        if count>voices:
            page.locator('#group').select_option('visual')
            if page.locator('#choices option').count()>1:
                page.locator('#choices').select_option('1')
                until("$('#shot').complete && $('#shot').naturalWidth>0")
                assert page.evaluate("$('#full').href===new URL(current.pictures[1][1],location.href).href")
                if not preview and page.evaluate('current.pictures[1][2]!=null'):
                    page.locator('#picseek').click()
                    until('!player.seeking')
                    assert page.evaluate("Math.abs(player.currentTime-current.pictures[1][2]/1000)<.1")
        for selector in (('visual','voice') if 0<voices<count else ('',)):
            page.locator('#group').select_option(selector)
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth"),'narrow-screen overflow'
        assert not errors,errors[:5]
        print('OK',count,'positions;',voices*2,'WAVs;',images,'images',flush=True)
    finally:
        if errors:print('Page errors',errors[:5])
        page.close()


if __name__=='__main__':
    if len(sys.argv)<2:raise SystemExit('Pass one or more paths to 复核索引.html')
    with sync_playwright() as p:
        browser=p.chromium.launch(channel='chrome',headless=True,args=['--mute-audio','--disable-background-networking'])
        try:
            for path in sys.argv[1:]:
                check(browser,Path(path))
        finally:
            browser.close()
