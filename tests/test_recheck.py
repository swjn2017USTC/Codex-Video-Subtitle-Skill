"""Local synthetic fixtures only. No production review record or download is touched."""
import argparse
from contextlib import redirect_stdout
import io
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
import wave

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'codex-video-subtitle-skill/scripts'))
import film, recheck, release, review_index
from film import jsonl, lines, media, read, sha, write


class Review(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp=tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.clip=Path(tmp.name)/'fixture.mp4'
        subprocess.run(['ffmpeg','-nostdin','-v','error','-f','lavfi','-i',
            'testsrc2=size=320x240:rate=24:duration=3','-f','lavfi','-i',
            'anullsrc=r=44100:cl=stereo:d=3','-c:v','libx264','-g','24','-c:a','aac',
            '-shortest',cls.clip],check=True)

    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name).resolve()
        self.enterContext(mock.patch.object(film,'FILMS',self.root))
        self.enterContext(redirect_stdout(io.StringIO()))
        args=argparse.Namespace(name='test-1999',title='测试片',note='',url=None,lang='ru',
            alias=['Test'],edition=None,video=self.clip,audio=None,vi=None,ai=None)
        film.init(args)
        self.p=film.resolve(args.name)
        self.base=recheck.home(self.p,'v001')
        self.events=[
            dict(id=k,start=t,end=t+400,kind='screen' if k[0]=='V' else 'dialogue',
                 zh='测试',ru='Проба',doubt='测试用疑点',evidence='test')
            for k,t in [('D0001',0),('U0001',1150),('V0001',1350)]]
        self.b=dict(id='B0001',start=2300,end=3000,reason='测试用未辨线索',evidence='test')
        self.unread=self.p/'research/unreadable.jsonl'
        jsonl(self.unread,[self.b])

    def prepare(self,final=False):
        return recheck.prepare_review(self.p,'v001',self.events,final)

    def ready(self):
        return recheck.require_ready(self.p,'v001',self.events,media(self.p))

    def note(self,k):
        return self.base/'observations'/(k+'.json')

    def fixtures(self):
        for k,t in recheck.load_queue(self.p,'v001')['items'].items():
            d=dict(id=k,ticket=t['ticket'],agent='test-fixture',title='安全 </script> 示例',
                   frames='测试帧',suggestion='模拟记录，仅用于合成片测试')
            if k[0] in 'DU':d.update(raw='测试静音',slow='慢放测试静音')
            write(self.note(k),d)
        self.events[0]['doubt']=''
        self.events.append(dict(self.events[-1],id='V0002',doubt='',zh='新增画面字幕'))
        jsonl(self.unread,[])
        self.choices=[
            dict(id='D0001',status='已核定',decision='测试已确认'),
            dict(id='U0001',status='仍有疑点',decision='测试保留'),
            dict(id='V0001',status='部分',decision='测试部分'),
            dict(id='B0001',status='核清',decision='测试已补',links=['V0002'])]
        self.decisions=self.base/'decisions.jsonl'
        jsonl(self.decisions,self.choices)

    def test_before_any_export_and_on_resume(self):
        with mock.patch.object(release,'assemble',return_value=self.events), \
             mock.patch.object(release,'export') as encode, mock.patch.object(release,'check_speech') as downstream:
            for publish in (False,True):
                with self.assertRaisesRegex(ValueError,'子智能体'):
                    release.release(self.p,1,publish)
            encode.assert_not_called()
            downstream.assert_not_called()
        self.assertFalse((self.p/'deliveries/current').exists())
        rows,summary=self.prepare()
        self.assertEqual(summary['counts'],{'待复核':4})
        self.assertTrue((self.base/review_index.PAGE).exists())
        self.assertFalse((self.base/'ready.json').exists())
        self.assertIn('待复核 4',recheck.advice(self.p,'v001',self.events))
        for row in rows:
            times=row['times_ms']
            self.assertEqual(times,sorted(set(times)))
            if row['old']['start']:self.assertLess(times[0],row['old']['start'])
            if row['old']['end']<3000:self.assertGreaterEqual(times[-1],row['old']['end'])
        d=self.base/'media/D0001'
        with wave.open(str(d/'raw.wav')) as raw,wave.open(str(d/'slow.wav')) as slow:
            self.assertAlmostEqual(slow.getnframes()/raw.getnframes(),4/3,delta=.035)
        self.assertGreater(len(list((self.base/'media/B0001').glob('*.png'))),2)
        with self.assertRaisesRegex(ValueError,'子智能体'):self.prepare(True)
        self.fixtures()
        old=read(self.note('D0001'))
        for patch in [dict(agent='main'),dict(slow=''),dict(raw=''),dict(frames=''),dict(ticket='stale')]:
            write(self.note('D0001'),{**old,**patch})
            with self.assertRaises(ValueError):self.prepare(True)
        write(self.note('D0001'),old)
        for choices in [self.choices[:-1],self.choices*2,[*self.choices[:-1],dict(self.choices[-1],links=['V9999'])]]:
            jsonl(self.decisions,choices)
            with self.assertRaises(ValueError):self.prepare(True)
        jsonl(self.decisions,self.choices)
        self.events[0]['doubt']='不应保留'
        with self.assertRaisesRegex(ValueError,'不一致'):self.prepare(True)
        self.events[0]['doubt']=''
        rows,summary=self.prepare(True)
        self.assertEqual(summary['dialogue'],2)
        self.assertEqual(summary['visual'],2)
        self.assertEqual(rows[-1]['new'][0]['id'],'V0002')
        self.assertEqual((rows,summary),self.ready())
        self.assertNotIn('</script> 示例',(self.base/review_index.PAGE).read_text())
        self.assertIn('复核已完成',recheck.advice(self.p,'v001',self.events))
        self.events[0]['zh']='已变'
        with self.assertRaisesRegex(ValueError,'合稿或证据已变'):self.ready()
        self.events[0]['zh']='测试'
        write(self.note('D0001'),dict(old,suggestion='已变'))
        with self.assertRaises(ValueError):self.ready()
        write(self.note('D0001'),old)
        (d/'raw.wav').write_bytes(b'bad')
        with self.assertRaisesRegex(ValueError,'校验失败'):self.ready()
        self.prepare()
        self.assertEqual((rows,summary),self.ready())
        m=read(self.p/'manifest.json')
        write(self.p/'manifest.json',dict(m,title='不同片名'))
        with self.assertRaisesRegex(ValueError,'片源'):self.ready()

    def test_extra_item_interruption_and_assets(self):
        seen=[]
        take=recheck.packets
        def interrupted(*args):
            first=next(take(*args))
            seen.append(first[0]['id'])
            yield first
            raise OSError('test interruption')
        with mock.patch.object(recheck,'packets',interrupted),self.assertRaises(OSError):
            self.prepare()
        self.assertEqual(len(read(self.base/'intake.json')['items']),4)
        self.assertEqual(list(recheck.load_queue(self.p,'v001')['items']),seen)
        with self.assertRaises(ValueError):recheck.compile_review(self.p,'v001',self.events)
        self.prepare()
        self.fixtures()
        record=read(self.note('B0001'))
        extra='details/B0001/局部 放大图.png'
        write(self.note('B0001'),dict(record,images=[dict(file=extra,label='测试图')]))
        with self.assertRaises(ValueError):self.prepare(True)
        (self.base/extra).parent.mkdir()
        shutil.copyfile(next((self.base/'media/B0001').glob('*.png')),self.base/extra)
        self.prepare(True)
        jsonl(self.unread,[dict(self.b,id='B0002')])
        with self.assertRaisesRegex(ValueError,'新增'):self.ready()
        rows,info=self.prepare()
        self.assertEqual(info['counts']['待复核'],1)
        self.assertEqual(len(rows),5)
        self.assertEqual(rows[-2]['assets'][-1]['file'],extra)
        with self.assertRaises(ValueError):self.ready()
        jsonl(self.unread,[self.b,self.b])
        with self.assertRaises(ValueError):self.prepare()

    def test_packaged_review_and_part_clocks(self):
        self.prepare()
        self.fixtures()
        rows,summary=self.prepare(True)
        for cut in (None,'cut-b'):
            group=self.root/'multi'
            for n in (1,2):
                p=group/'parts'/f'part-{n}'
                if cut:p=p/'editions'/cut
                v='v001'
                d=p/'deliveries'/('.building-'+v)
                m=dict(read(self.p/'manifest.json'),title='测试·'+str(n),part=n,edition=cut)
                write(p/'manifest.json',m)
                hard=d/'文字 & 空格.mp4'
                d.mkdir(parents=True)
                shutil.copyfile(self.clip,hard)
                review_index.package(self.p,d,hard,m,v,rows)
                write(d/'验收报告.json',dict(version=v,manifest=sha(p/'manifest.json'),recheck=summary))
                files=release.hashes(d)
                folder=release.publish(d.parent,d,v)
                self.assertTrue(release.verify(folder,files))
                self.assertNotIn('.building-',(folder/review_index.PAGE).read_text())
                self.assertEqual(lines(folder/'research/recheck.jsonl'),rows)
                self.assertIn('慢放测试静音',(folder/'research/recheck.md').read_text())
                for r in rows:
                    for a in r['assets']:
                        self.assertEqual(sha(folder/'evidence/recheck'/a['file']),a['sha256'])
            index=review_index.combine(p)
            self.assertEqual(index.parent,group)
            html=index.read_text()
            self.assertIn('1-D0001',html)
            self.assertIn('2-D0001',html)
            self.assertIn('parts/part-1/'+('editions/cut-b/' if cut else '')+'deliveries/v001/',html)
            self.assertNotIn('current/',html)
            if cut:self.assertTrue((group/'复核索引-合辑.html').is_file())
            jsonl(folder/'research/recheck.jsonl',[])
            with self.assertRaises(ValueError):review_index.combine(p)

    def test_no_doubts(self):
        self.events=[]
        jsonl(self.unread,[])
        rows,result=self.ready()
        self.assertEqual(rows,[])
        self.assertEqual(result['counts'],{})
        self.assertTrue((self.base/review_index.PAGE).is_file())
        self.assertFalse((self.base/'media').exists())
        (self.p/'deliveries/v001').mkdir(parents=True)
        with self.assertRaises(FileExistsError):self.prepare()
        self.assertNotEqual(recheck.home(self.p,'v002'),self.base)

    def test_stage_then_publish_and_verify(self):
        """Exercise real assembly, review, encoding, media checks, reports and cached publish."""
        import flow
        p=self.p
        w=p/'work'
        for name in ('cues','coverage','extra-review','asr/alt-evidence','asr/w-evidence'):
            jsonl(w/(name+'.jsonl'),[])
        jsonl(w/'screen/events.jsonl',[dict(self.events[-1],pos='top')])
        jsonl(p/'research/additions.jsonl',[self.events[1]])
        jsonl(p/'research/recheck.jsonl',[dict(id='old',kind='visual')])
        write(p/'research/recheck.md','stale report')
        events=release.assemble(p)
        recheck.prepare_review(p,'v001',events)
        for k,t in recheck.load_queue(p,'v001')['items'].items():
            write(self.note(k),dict(id=k,agent='test-fixture',ticket=t['ticket'],title=k,
                frames='合成片测试',raw='静音',slow='静音',suggestion='测试候选'))
        jsonl(w/'screen/events.jsonl',[dict(self.events[-1],pos='top',doubt='')])
        jsonl(self.base/'decisions.jsonl',[
            dict(id='U0001',status='仍有疑点',decision='保留测试'),
            dict(id='V0001',status='核清',decision='已读测试'),
            dict(id='B0001',status='部分',decision='测试补图',links=['V0001'])])
        events=release.assemble(p)
        rows,summary=recheck.prepare_review(p,'v001',events,True)
        # No recognition models or GUI player are involved in a synthetic silent fixture.
        speech=dict(vad=0,unresolved_vad=0,extra=0,excluded=0,skipped=0,changed=0,base_count=0,
                    batches=0,base=dict(engine='w',windows=0,tokens=0,seconds=0))
        screen=dict(decoded=72,sampled=1,frames_with_hits=0,hits=0,decisions=1,biggest_gap_ms=0)
        self.enterContext(mock.patch.object(release,'check_speech',return_value=speech))
        self.enterContext(mock.patch.object(release.screen,'audit'))
        self.enterContext(mock.patch.object(release,'screen_check',return_value=screen))
        self.enterContext(mock.patch.object(release.player,'run',return_value={'ok':False,'reason':'test'}))
        import allusions
        with self.assertRaisesRegex(ValueError,'五类典故'):
            release.release(p,1)
        guide=dict(review={t:'合成静音测试片无此类典故' for t in allusions.THEMES},themes={})
        write(p/'research/guide.json',guide)
        staged=release.release(p,1)
        self.assertTrue((staged/allusions.PAGE).is_file())
        self.assertIn('典故导览',recheck.advice(p,'v001',events))
        self.assertEqual(flow.guide_spec(p),flow.guide_spec(staged))
        guide['intro']='暂存后的导读修订'
        write(p/'research/guide.json',guide)
        self.assertNotEqual(flow.guide_spec(p),flow.guide_spec(staged))
        self.assertTrue((staged/review_index.PAGE).is_file())
        self.assertFalse((p/'deliveries/current').exists())
        # Even a verified cached pair cannot publish if a specialist note has disappeared.
        note=read(self.note('U0001'))
        self.note('U0001').unlink()
        with self.assertRaisesRegex(ValueError,'子智能体'):
            release.release(p,1,True)
        write(self.note('U0001'),note)
        with mock.patch('timed.export',side_effect=AssertionError('unexpected repeat encode')):
            out=release.release(p,1,True)
        self.assertIn(guide['intro'],(out/allusions.PAGE).read_text())
        metrics=read(out/'效率报告.json')
        self.assertEqual(metrics['stages']['export']['hits'],1)
        self.assertEqual(metrics['stages']['validate']['hits'],1)
        self.assertIn('效率报告.md',read(out/'files.json')['sha256'])
        self.assertIsNone(metrics['version_usage']['quota'])
        self.assertIn(allusions.PAGE,read(out/'files.json')['sha256'])
        for name in ('观影索引.html','随片译注.md','验收报告.md'):
            self.assertIn(allusions.PAGE,(out/name).read_text())
        flow.check(p)
        self.assertEqual((p/'deliveries/current').resolve(),out)
        report=read(out/'验收报告.json')
        self.assertEqual(report['recheck'],summary)
        self.assertEqual(report['issues'],{'对白':1,'画面部分可辨':1})
        self.assertEqual(lines(out/'research/recheck.jsonl'),rows)
        self.assertIn('复核索引.html#0-B0001',(out/'疑点清单.md').read_text())
        for f in ['观影索引.html','随片译注.md','验收报告.md','research/recheck.md']:
            self.assertIn('复核索引.html',(out/f).read_text())
        for suffix in ['mp4','mkv']:
            self.assertTrue(report['media'][suffix]['decode']['full'])
        self.assertIn('evidence/recheck/media/U0001/raw.wav',read(out/'files.json')['sha256'])
        # Clearing both old concerns before starting v002 cannot silently erase them.
        jsonl(self.unread,[])
        for e in events:e['doubt']=''
        with self.assertRaisesRegex(ValueError,'子智能体'):
            recheck.require_ready(p,'v002',events,media(p))
        self.assertEqual(set(recheck.load_queue(p,'v002')['items']),{'U0001','B0001'})
        flow.check(p)
