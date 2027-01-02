import contextlib,functools,http.server,io,sys,tempfile,threading,unittest
from pathlib import Path
from unittest import mock
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'codex-video-subtitle-skill/scripts'))
import film,submit,encode,release,checks,flow
from film import *

class AV1Remux(unittest.TestCase):
    def test_temporal_delimiters_and_timing(self):
        encoders=subprocess.check_output(['ffmpeg','-hide_banner','-encoders'],text=True)
        if 'libsvtav1' not in encoders:
            self.skipTest('requires libsvtav1 to synthesize the input')
        with tempfile.TemporaryDirectory() as tmp:
            source=Path(tmp)/'source.ivf'
            soft=Path(tmp)/'video.mkv'
            cmd=['ffmpeg','-nostdin','-v','error']
            subprocess.run(cmd+['-f','lavfi','-i','testsrc2=size=128x128:rate=8:duration=1',
                '-c:v','libsvtav1','-preset','12',source],check=True,capture_output=True)
            subprocess.run(cmd+['-i',source,'-c','copy',soft],check=True)
            self.assertEqual(checks.streams(source,[0]),checks.streams(soft,[0],av1_td='insert'))
            self.assertEqual(checks.streams(soft,[0]),checks.streams(source,[0],av1_td='remove'))
            self.assertEqual(checks.pts(source,0).tolist(),checks.pts(soft,0).tolist())


class InsertPlacement(unittest.TestCase):
    def test_position_and_tracks(self):
        from render import compose
        item=dict(id='V0029',start=1000,end=2400,kind='screen',zh='售票处',pos='top',pos_y=78)
        self.assertIn(r'\pos(1268,78)',compose(item,0,2537)[0])
        item['pos_x']=545
        for track in range(3):
            line,region,dims=compose(item,track,2537)
            self.assertIn(r'\pos(545,78)',line)
            self.assertEqual(region,'top')
            self.assertLessEqual(dims[0][1],2*545-96)
        self.assertIsNone(compose(item,3,2537))

    def test_reject_unreadable_position(self):
        from render import compose
        item=dict(id='V0030',start=1000,end=2400,kind='screen',zh='售票处',pos_x=305)
        for change in [dict(pos_x=-10),dict(pos_x=2532),dict(pos_x=420.7),
                       dict(side=True),dict(kind='note'),dict(zh='字'*60)]:
            with self.subTest(change=change),self.assertRaises(ValueError):
                compose({**item,**change},0,2537)

class Local(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.base=Path(t.name)
        patch=mock.patch.object(film,'FILMS',self.base/'films')
        patch.start()
        self.addCleanup(patch.stop)
        self.movie=self.base/'silent.mp4'
        self.ff('-f','lavfi','-i','testsrc2=size=320x240:rate=25:duration=2','-f','lavfi','-i','anullsrc=r=44100:cl=stereo:d=2','-c:v','libx264','-g','25','-c:a','aac','-shortest',self.movie)
    def ff(self,*args):
        subprocess.run(['ffmpeg','-nostdin','-y','-v','error',*args],check=True,cwd=self.base)
    def intake(self,**kw):
        arg=dict(name='film-1999',title='片名',note='',url=None,lang='ru',alias=['Кино','Film'],edition=None,video=self.movie,audio=None,vi=None,ai=None)
        arg.update(kw)
        with contextlib.redirect_stdout(io.StringIO()):init(argparse.Namespace(**arg))
        return resolve(arg['name'],arg['edition'],arg.get('part'))
    def test_parts_independent(self):
        a=self.intake(part=1,title='片名·上部')
        other=self.base/'next.mp4'
        self.ff('-i',self.movie,'-map','0','-c','copy','-t','1.5',other)
        b=self.intake(part=2,title='片名·下部',video=other)
        self.assertEqual(a.parent,b.parent)
        self.assertEqual(a.name,'part-1')
        self.assertEqual(b,resolve('film',part=2))
        self.assertEqual(a,resolve('片名·上部'))
        with self.assertRaises(ValueError):resolve('film')
        with self.assertRaises(ValueError):self.intake(part=3)
        self.assertEqual(b,self.intake(part=2,title='片名·下部',video=other))
    def test_split_clock(self):
        from timed import export
        v=self.base/'clock.mp4'
        a=self.base/'sound.m4a'
        self.ff('-f','lavfi','-i','testsrc2=size=320x240:rate=24:duration=2','-an','-vf','setpts=PTS+2','-fps_mode','passthrough','-c:v','libx264','-video_track_timescale','90000',v)
        self.ff('-f','lavfi','-i','anullsrc=r=48000:cl=stereo:d=2','-c:a','aac','-avoid_negative_ts','make_zero',a)
        p=self.intake(video=v,audio=a)
        d=p/'deliveries'
        ev=[dict(id='D0001',start=200,end=1400,kind='dialogue',zh='测试',ru='Проба')]
        soft,hard=export(p,d,ev)
        result=checks.media_checks(p,d,soft,hard)
        for fmt in ('mp4','mkv'):
            self.assertAlmostEqual(result[fmt]['video_pts']['start'],2/24,delta=.001)
            self.assertLessEqual(result[fmt]['audio_pts']['max_ms'],1)
    def test_short_final_interval(self):
        v=self.base/'tail.mp4'
        self.ff('-f','lavfi','-i','testsrc2=size=320x240:rate=24:duration=2',
                '-f','lavfi','-i','anullsrc=r=48000:cl=stereo:d=2',
                '-vf',"settb=1/90000,setpts='if(eq(N,47),172590,N*3750)'",
                '-fps_mode:v','passthrough','-enc_time_base:v','1:90000',
                '-c:v','libx264','-bf','0','-video_track_timescale','90000','-c:a','aac',v)
        original=checks.pts(v,0)
        self.assertEqual(len(original),48)
        self.assertAlmostEqual(original[-1]-original[-2],.001,places=5)
        self.assertEqual(checks.decode_stats(v)['frames'],48)
        self.assertRaises(AssertionError,checks.compare_pts,original[:-1],original)
    def test_source_and_restart(self):
        p=self.intake()
        self.assertEqual(p,find('Кино'));self.assertEqual(p,find('Film'))
        pcm=p/'work/audio.wav'
        stamp=pcm.stat().st_mtime_ns
        self.assertEqual(self.intake(),p);self.assertEqual(stamp,pcm.stat().st_mtime_ns)
        self.assertRaises(ValueError,self.intake,name='other-1999')
        with self.assertRaisesRegex(RuntimeError,'模拟'):
            with lock(p,'job'):raise RuntimeError('模拟中断')
        self.assertEqual(read(p/'progress/job.json')['state'],'interrupted')
        with lock(p,'job'):
            with self.assertRaises(BlockingIOError):
                with lock(p,'job'):pass
        self.assertEqual(read(p/'progress/job.json')['state'],'ok')
        video=self.base/'video.mp4';audio=self.base/'sound.m4a'
        self.ff('-i',self.movie,'-an','-c','copy',video)
        self.ff('-i',self.movie,'-vn','-c','copy',audio)
        self.assertRaises(ValueError,self.intake,video=video,audio=audio)
        second=self.intake(edition='cut-b',video=video,audio=audio)
        self.assertEqual(second,p/'editions/cut-b');self.assertNotEqual(second,p)
        self.assertEqual(sha(pcm),sha(second/'work/audio.wav'))
        self.intake(name='film-2001',video=video,audio=audio)
        self.assertRaises(ValueError,find,'片名')
        archived=media(p)[1]
        archived.chmod(0o600);archived.write_bytes(b'broken')
        self.assertRaises(ValueError,media,p)
        self.assertTrue(probe(self.movie)['streams'])
    def test_chain(self):
        p=self.base;f=p/'work/batches/01.tsv'
        write(f,'# abc 00\n1\t1\tДа.\n2\t2\tНет.\n')
        write(p/'work/alternate/01.tsv','')
        write(p/'work/compare/01.tsv','')
        def accept(role,agent,src):
            submit.submit(p,role,'01','abc',agent,src,ticket=submit.Index(p).ticket('01',role),covered='1-2')
        self.assertRaises(ValueError,accept,'draft','one','1 是')
        self.assertRaises(ValueError,accept,'draft','one','1 是\n1 否')
        accept('draft','one','1 是\n2 否')
        self.assertRaises(ValueError,accept,'review','one','')
        accept('review','two','2 不是|||语境')
        submit.verified(p,'01')
        accept('draft','one','1 对\n2 否')
        self.assertRaises(AssertionError,submit.verified,p,'01')
        self.assertTrue(list((p/'work/history/draft').glob('*.tsv')))
    def test_localized_change(self):
        one=dict(id='D0001',start=720,end=1440,ru='Да',zh='是',kind='dialogue')
        two=dict(one,id='D0002',start=80320,end=81200)
        def keys(font):
            return [encode.key_for([font],encode.part_ass([one,two],s,s+80000,1440),s,s+80000) for s in (0,80000)]
        before=keys('face-a');one['zh']='对'
        after=keys('face-a')
        self.assertNotEqual(before[0],after[0]);self.assertEqual(before[1],after[1])
        self.assertTrue(all(a!=b for a,b in zip(after,keys('face-b'))))
        stamp=self.base/'stamp.json'
        write(stamp,dict(key=after[0],sha256=sha(self.movie)))
        self.assertTrue(encode.valid(self.movie,stamp,after[0]))
        self.movie.write_bytes(b'interrupted')
        self.assertFalse(encode.valid(self.movie,stamp,after[0]))
    def test_preserve_versions(self):
        for i in [1,2]:
            d=self.base/'.building';d.mkdir()
            shutil.copyfile(self.movie,d/'clip.mp4')
            write(d/'edition',str(i))
            release.publish(self.base,d,f'v{i:03}')
        self.assertEqual((self.base/'current/edition').read_text(),'2')
        self.assertEqual((self.base/'v001/edition').read_text(),'1')
        checks.decode(self.base/'v001/clip.mp4')
        self.assertRaises(FileExistsError,release.publish,self.base,d,'v001')
    def test_empty_primary_and_false_positive(self):
        import compare
        p=self.base
        root=p/'work/asr'
        write(root/'timeline.json',dict(sig='test',main=[[0,2000]],spans=[]))
        write(root/'main/w/000.json',dict(sig=['test'],start=0,end=2000,
              words=[[0,500,'Thank',.01],[500,750,'you.',.01]]))
        jsonl(p/'work/cues.jsonl',[])
        compare.compare(p,'w')
        self.assertEqual(lines(root/'w-evidence.jsonl'),[])
        unmatched=lines(root/'w-extra.jsonl')
        self.assertEqual(len(unmatched),1)
        self.assertEqual(unmatched[0]['words'],['w000:0','w000:1'])
        self.assertEqual(unmatched[0]['text'],'Thank you.')
    def test_local_movie_exports(self):
        # Bilingual fixtures exercise both encoding paths independently of ASR.
        for rate in ['25','24000/1001']:
            with self.subTest(rate=rate):
                if rate=='25':
                    p=self.intake(lang='en')
                else:
                    other=self.base/'24.mp4'
                    self.ff('-f','lavfi','-i','testsrc2=size=320x240:rate='+rate+':duration=2',
                            '-f','lavfi','-i','anullsrc=r=44100:cl=stereo:d=2','-c:v','libx264','-g','24',
                            '-c:a','aac','-shortest',other)
                    p=self.intake(lang='en',edition='cinema',video=other)
                d=p/'deliveries'
                events=[dict(id='D0001',start=200,end=1200,kind='dialogue',zh='灯亮了',ru='A light.'),
                        dict(id='V0001',start=260,end=1600,kind='screen',zh='剧院',ru='Theatre',pos='top'),
                        dict(id='N0001',start=1640,end=1880,kind='note',zh='试映',ru='')]
                soft,hard=encode.export(p,d,events)
                result=checks.media_checks(p,d,soft,hard)
                self.assertEqual(result['tracks'],['双语完整版','双语精简版','简体中文','英语'])
                self.assertEqual(result['mkv']['stream_sha256'],result['source_stream_sha256'])
                for k in ('mkv','mp4'):
                    self.assertTrue(result[k]['decode']['full'])
                    self.assertEqual(result[k]['stream_sha256'][1],result['source_stream_sha256'][1])
                    self.assertLessEqual(result[k]['video_pts']['max_ms'],1)
    def test_publish_copy_default(self):
        p=self.intake()
        args=[str(p),'--version','2']
        with mock.patch.object(release,'release') as build,mock.patch('delivery.deliver') as copy:
            release.main(args)
            release.main(args+['--publish','--no-download-copy'])
            copy.assert_not_called()
            release.main(args+['--publish'])
            copy.assert_called_once_with(p.resolve(),2)
            build.side_effect=ValueError('验收失败')
            with self.assertRaises(ValueError):release.main(args+['--publish'])
            copy.assert_called_once_with(p.resolve(),2)
    def test_verified_download_copy(self):
        from delivery import deliver
        p=self.intake()
        d=p/'deliveries/v001'
        d.mkdir(parents=True)
        (p/'deliveries/current').symlink_to('v001',target_is_directory=True)
        vid=d/'片名（1999）.mp4'
        shutil.copyfile(self.movie,vid)
        report=d/'验收报告.json'
        write(report,dict(version='v001',manifest=sha(p/'manifest.json'),
              media={'mp4':{'decode':dict(full=True,sha256=sha(vid))}}))
        write(d/'files.json',dict(version='v001',sha256={vid.name:sha(vid),report.name:sha(report)}))
        folder=self.base/'Downloads'
        with mock.patch.object(Path,'home',return_value=self.base):
            first=deliver(p)
        self.assertEqual(first,folder/vid.name)
        self.assertFalse(first.samefile(vid))
        self.assertEqual(sha(first),sha(vid))
        self.assertEqual(deliver(p,1,folder),first)
        self.assertEqual(len(list(folder.iterdir())),1)
        first.write_bytes(b'keep')
        second=deliver(p,folder=folder)
        self.assertEqual(second.name,'片名（1999）-v001.mp4')
        self.assertEqual(first.read_bytes(),b'keep')
        self.assertEqual(sha(second),sha(self.movie))
        second.unlink()
        second.symlink_to(vid)
        third=deliver(p,folder=folder)
        self.assertTrue(second.is_symlink())
        self.assertEqual(third.name,'片名（1999）-v001-2.mp4')
        self.assertEqual(read(p/'work/verify/downloads-v001.json')['file'],third.name)
        self.assertEqual(sha(third),sha(vid))
        vid.write_bytes(b'corrupt')
        self.assertRaises(ValueError,deliver,p,1,folder)
        self.assertEqual(sha(third),sha(self.movie))
        self.assertEqual(len(list(folder.iterdir())),3)
    def test_download(self):
        for size,name in [('160:120','low'),('320:240','high')]:
            self.ff('-i',self.movie,'-vf','scale='+size,'-c:v','libx264','-g','25','-c:a','aac','-hls_time','1','-hls_list_size','0',name+'.m3u8')
        write(self.base/'ladder.m3u8','#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=100000,RESOLUTION=160x120\nlow.m3u8\n#EXT-X-STREAM-INF:BANDWIDTH=400000,RESOLUTION=320x240\nhigh.m3u8\n')
        class Handler(http.server.SimpleHTTPRequestHandler):
            def log_message(self,*a):pass
        with http.server.ThreadingHTTPServer(('127.0.0.1',0),functools.partial(Handler,directory=str(self.base))) as srv:
            thread=threading.Thread(target=srv.serve_forever,daemon=True)
            thread.start()
            try:
                url='http://127.0.0.1:'+str(srv.server_port)+'/'
                out=download(url+'ladder.m3u8',self.base,'ru')
                self.assertEqual(track(probe(out),'video')['height'],240)
                self.assertEqual(track(probe(out),'audio')['sample_rate'],'44100')
                for name,hz in [('english','44100'),('russian','32000')]:
                    self.ff('-i',self.movie,'-vn','-ar',hz,'-ac','1','-c:a','aac','-hls_time','1','-hls_list_size','0',name+'.m3u8')
                self.ff('-i',self.movie,'-an','-c:v','copy','-hls_time','1','-hls_list_size','0','picture.m3u8')
                write(self.base/'tracks.m3u8','''#EXTM3U
#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="aud",NAME="English",DEFAULT=YES,AUTOSELECT=YES,LANGUAGE="en",URI="english.m3u8"
#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="aud",NAME="Russian",DEFAULT=NO,AUTOSELECT=YES,LANGUAGE="ru",URI="russian.m3u8"
#EXT-X-STREAM-INF:BANDWIDTH=550000,RESOLUTION=320x240,CODECS="avc1.64000c,mp4a.40.2",AUDIO="aud"
picture.m3u8
''')
                out=download(url+'tracks.m3u8',self.base,'ru')
                self.assertEqual(track(probe(out),'audio')['sample_rate'],'32000')
                self.assertRaisesRegex(ValueError,'原声语言',download,url+'tracks.m3u8',self.base,'it')
                broken=(self.base/'high.m3u8').read_text().replace('high1.ts','gone.ts')
                self.assertIn('gone.ts',broken)
                write(self.base/'broken.m3u8',broken)
                self.assertRaises(subprocess.CalledProcessError,download,url+'broken.m3u8',self.base,'ru')
            finally:srv.shutdown();thread.join()
if __name__=='__main__':unittest.main()
