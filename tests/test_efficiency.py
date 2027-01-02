import contextlib,io,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'codex-video-subtitle-skill/scripts'))
import dispatch,flow,submit,efficiency as ef
from film import read,write,lines,jsonl

class Cases(unittest.TestCase):
    def setUp(self):
        self.p=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.w=self.p/'work'
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.v='v002'
        self.m=dict(id='test-1999',video=dict(ms=60000,sha256='video'),audio=dict(sha256='audio'),
                    language='ru',part=2,edition='cut')
        write(self.p/'manifest.json',self.m)
    def record(self,ident,start,end,kind='agent',**fields):
        x=dict(id=ident,stage=kind,start=start,end=end,status='ok',kind=kind)
        x.update(fields)
        ef.record(self.p,self.v,x)
        return x
    def test_overlap_and_total(self):
        self.record('worker',0,10,scope='exclusive',quota=4,quota_unit='points',status='failed')
        row=self.record('repeat',7,13,scope='exclusive',quota=3,quota_unit='points',retry_of='worker')
        ef.record(self.p,self.v,row)
        self.assertRaises(ValueError,ef.record,self.p,self.v,dict(row,end=20))
        self.record('net',11,17,'transfer')
        self.record('wait',12,22,'wait')
        self.record('user',13,20,'human')
        self.record('parent',0,22,'total',scope='inclusive',quota=8,quota_unit='points')
        result=ef.report(self.p,self.v)
        self.assertEqual((result['wall'],result['production'],result['external_only']),(22,17,5))
        self.assertEqual((result['retries'],result['agent_events']),(1,2))
        self.assertEqual(result['version_usage']['quota'],8)
        self.assertEqual(result['exclusive_subtotal']['quota'],7)
        self.assertIsNone(result['version_usage']['input_tokens'])
        self.assertEqual(result['stages']['agent']['failures'],1)
        self.assertIsNone(result['assignments'][0]['actual_model'])
        self.assertRaises(ValueError,ef.compare_reports,result,result)
        self.record('another',22,25)
        self.assertIsNone(ef.report(self.p,self.v)['version_usage']['quota'])
    def test_unknown_privacy_recovery(self):
        self.assertRaises(ValueError,self.record,'bad',0,1,reason='/private/filename')
        self.assertRaises(ValueError,self.record,'bad',0,1,transcript='text')
        self.assertRaises(ValueError,self.record,'bad',0,1,quota=10)
        self.assertRaises(ValueError,self.record,'bad',1,0)
        with self.assertRaises(KeyboardInterrupt),ef.span(self.p,self.v,'test'):
            raise KeyboardInterrupt()
        self.assertEqual(ef.events(self.p,self.v)[0]['status'],'interrupted')
        self.record('hold',0,1,'policy',status='regression')
        self.assertRaises(ValueError,ef.require_quality,self.p,self.v)
        ef.require_quality(self.p,'v003')
        self.record('resolved',2,3,'policy',resolved_id='hold',stage='reverified')
        ef.require_quality(self.p,self.v)
        s=ef.report(self.p,self.v,quality='passed')
        self.assertIsNone(ef.compare_reports(s,s)['quota'])
        self.assertRaises(ValueError,ef.compare_reports,s,dict(s,task='first'))
    def setup_batches(self):
        ds=[]
        for i in range(1,6):
            b=f'{i:02}'
            write(self.w/'batches'/f'{b}.tsv',f'# key 00\n{i}\t1\tПривет.\n')
            for sub in ('alternate','compare'):write(self.w/sub/f'{b}.tsv','')
            ds.append(dict(batch=b,id=f'D{i:04}',start=i*10000,end=i*10000+1000,raw_start=i*10000,
                           raw_end=i*10000+1000,ru='Привет.',confidence=.95))
        jsonl(self.w/'cues.jsonl',ds)
        write(self.p/'research/context.md','context')
        write(self.p/'research/glossary.tsv','ru\tzh\n')
        for sub in ('frames','vision','decisions'):jsonl(self.w/'screen'/f'{sub}.jsonl',[dict(ms=30000,hits=[])])
        jsonl(self.w/'screen/events.jsonl',[])
        write(self.w/'strict-review','1')
    def ticket(self,b='01',stage='draft'):
        return dispatch.Index(self.p).ticket(b,stage)
    def send(self,role,who,src='',covered=None,ticket=None):
        submit.submit(self.p,role,'01','key',who,src,ticket=ticket or self.ticket(stage=role),covered=covered)
    def test_explicit_zero_changes(self):
        self.setup_batches()
        self.send('draft','one','1 你好||留疑')
        for invalid in (None,'','2','1,1','1-0'):
            self.assertRaises(ValueError,self.send,'review','two','',invalid)
        self.assertRaises(ValueError,self.send,'review','one','','1')
        self.assertRaises(ValueError,self.send,'review','two','1 你好啊','1')
        self.send('review','two','','1')
        self.assertEqual(read(self.w/'review/01.json')['doubts'],[1])
        self.assertRaises(ValueError,self.send,'final','one','','1')
        self.send('final','third','1 -|-|!|原声确认','1')
        self.assertEqual(submit.verified(self.p,'01','final')['final'][1][1][2],'')
        (self.w/'review/01.json').unlink()
        self.assertRaises(ValueError,submit.verified,self.p,'01')
    def test_late_and_scope(self):
        self.setup_batches()
        before=[self.ticket(f'{n:02}') for n in range(1,6)]
        write(self.p/'research/guide.json',{'intro':'new'})
        self.assertEqual(before[0],self.ticket())
        self.send('draft','one','1 你好')
        self.send('review','two','','1')
        write(self.w/'compare/02.tsv','2\tДругая\n')
        self.assertRaises(ValueError,submit.verified,self.p,'01')
        self.assertRaises(ValueError,self.send,'draft','one','1 你好',None,before[0])
        self.assertEqual(dispatch.inspect_batches(self.p)['05'],'draft')
        after=[self.ticket(f'{n:02}') for n in range(1,6)]
        self.assertEqual([i+1 for i,pair in enumerate(zip(before,after)) if pair[0]!=pair[1]],[1,2,3])
        jsonl(self.p/'research/scene-links.jsonl',[dict(batches=['01','05'],terms=['test'])])
        self.assertNotEqual(after[-1],self.ticket('05'))
        stamp=self.ticket('04')
        write(self.p/'research/glossary.tsv','ru\tzh\ntest\t测试\n')
        self.assertEqual(stamp,self.ticket('04'))
        write(self.p/'manifest.json',dict(self.m,video={'sha256':'new'}))
        self.assertNotEqual(stamp,self.ticket('04'))
    def test_stale_parent(self):
        self.setup_batches()
        self.send('draft','one','1 你好')
        old=self.ticket(stage='review')
        self.send('draft','one','1 你好啊')
        self.assertRaises(ValueError,self.send,'review','two','','1',old)
    def test_route_and_no_ocr(self):
        self.setup_batches()
        def packet():return dispatch.packet(self.p,'03','draft',self.v)
        self.assertEqual(packet()['frame_count'],1)
        self.assertEqual(packet()['tier'],'light-medium')
        jsonl(self.w/'screen/decisions.jsonl',[])
        self.assertRaises(ValueError,packet)
        jsonl(self.w/'screen/decisions.jsonl',[dict(ms=30000,hits=[])])
        for n in range(2):self.record('retry'+str(n),0,1,status='rework',class_id='ordinary')
        self.assertEqual(packet()['tier'],'strong-high')
        self.assertEqual(dispatch.route('review',set(),[]),'strong-high')
        for text in ['Нет','не могу','100','— а…','двойной бог','同音','家信翻面','抢话']:
            self.assertTrue(dispatch.risks(dict(ru=text,confidence=1)))
    def test_rolling_and_no_stale_extra(self):
        self.setup_batches()
        write(self.w/'asr/timeline.json',dict(sig='x',main=[[0,24000],[24000,60000]]))
        for n,(lo,hi) in enumerate([(0,24000),(24000,60000)]):
            write(self.w/f'asr/main/w/{n:03}.json',dict(sig=['x'],start=lo,end=hi,words=[[10000,10100,'Привет.',1]] if n==0 else []))
        roll=flow.Rolling(self.p)
        roll.advance(1,24000)
        self.assertEqual(read(self.w/'pipeline.json')['ready'],['01','02'])
        self.assertFalse((self.w/'asr/w-extra.jsonl').exists())
        with patch('compare.compare') as fn:
            roll.advance(1,24000)
            fn.assert_not_called()
        self.ticket('01')
        self.assertRaises(ValueError,self.ticket,'02')
        self.assertRaises(ValueError,dispatch.require_complete,self.p)
        write(self.w/'pipeline.json',dict(state='interrupted',ready=[]))
        self.assertRaises(ValueError,self.ticket,'01')
        write(self.w/'pipeline.json',dict(state='complete',ready=['01','02','03','04','05']))
        self.ticket('02')
        dispatch.require_complete(self.p)
    def test_pipeline_order_and_failure(self):
        self.setup_batches()
        args=type('Args',(),dict(conservative=False))()
        for lang in ('ru','ja'):
            write(self.p/'manifest.json',dict(self.m,language=lang))
            calls=[]
            with patch('flow.prepare'),patch('flow.visual'),patch('flow.launch',side_effect=lambda *a:calls.append((a[0],*a[2:]))):
                flow.recognize(self.p,args)
            self.assertIn(('compare','alt'),calls)
            self.assertIn(('compare','vad'),calls)
            self.assertEqual(calls[-1],('compare','w'))
            if lang=='ru':self.assertLess(calls.index(('compare','alt')),calls.index(('asr','w')))
            (self.w/'asr/profile.json').unlink()
        with patch('flow.prepare'),patch('flow.visual'),patch('flow.launch',side_effect=RuntimeError):
            self.assertRaises(RuntimeError,flow.recognize,self.p,args)
        self.assertRaises(ValueError,dispatch.require_complete,self.p)
    def test_actual_cached_asr_subprocess(self):
        import hashlib,os,subprocess,wave
        from models import pins
        self.setup_batches()
        audio=self.w/'audio.wav'
        with wave.open(str(audio),'wb') as f:
            f.setparams((1,2,16000,0,'NONE','NONE'))
            f.writeframes(bytes(32000*60))
        key=hashlib.sha256(audio.read_bytes()).hexdigest()
        cuts=[[0,24000],[24000,60000]]
        write(self.w/'asr/timeline.json',dict(sig=key,ms=60000,main=cuts,spans=[],pilot=[]))
        for i,(lo,hi) in enumerate(cuts):
            signature=[key,'ru',lo,hi,max(0,lo-1840),min(60000,hi+1840),pins['whisper-large-v3-mlx'],'1']
            write(self.w/f'asr/main/w/{i:03}.json',dict(sig=signature,start=lo,end=hi,raw=[],words=[]))
        env=dict(os.environ,FILM_VERSION=self.v,FILM_ROLLING='1')
        subprocess.run([sys.executable,Path(flow.__file__).with_name('asr.py'),self.p,'w','--mode','main'],
                       env=env,check=True,stdout=subprocess.DEVNULL)
        self.assertEqual(read(self.w/'pipeline.json')['ready'],['01','02'])
        self.assertEqual(ef.events(self.p,self.v)[0]['hits'],2)
        self.assertFalse((self.w/'asr/w-evidence.jsonl').exists())

    def test_coauthor_cannot_approve(self):
        self.setup_batches()
        submit.submit(self.p,'draft','01','key','first','1 你好',ticket=self.ticket(),contributors=['other'])
        self.assertRaises(ValueError,self.send,'review','other','','1')
        self.send('review','second','','1')
        self.assertRaises(ValueError,self.send,'final','other','','1')

    def test_legacy_never_claims_new_coverage(self):
        from film import sha
        self.setup_batches()
        (self.w/'strict-review').unlink()
        prior=self.w/'batches/01.tsv'
        for role in ('draft','review'):
            target=self.w/role/'01.tsv'
            write(target,f'# key {role} {sha(prior)}\n1\t你好\tПривет.\t\t通过\n')
            prior=target
        self.assertEqual(dispatch.inspect_batches(self.p)['01'],'legacy-coverage-unknown')
        write(self.w/'strict-review','1')
        self.assertRaises(ValueError,submit.verified,self.p,'01')
