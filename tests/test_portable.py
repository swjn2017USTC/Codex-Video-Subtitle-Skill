"""Exercise a standalone skill installed away from the film workspace."""
import contextlib
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import numpy as np

SCRIPTS = Path(__file__).resolve().parents[1] / 'codex-video-subtitle-skill' / 'scripts'
sys.path.insert(0, str(SCRIPTS))
import film
import fonts
import render
import screen


class Standalone(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='subtitle test ')
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()

    def test_home_and_guard(self):
        for home in [None, self.base / 'project files', SCRIPTS.parent, SCRIPTS]:
            with self.subTest(home=home):
                env = dict(os.environ, PYTHONPATH=str(SCRIPTS), PYTHONDONTWRITEBYTECODE='1')
                env.pop('FILM_SUBTITLES_HOME', None)
                if home:
                    env['FILM_SUBTITLES_HOME'] = str(home)
                proc = subprocess.run([sys.executable, '-c', 'import film; print(film.FILMS)'],
                                      cwd=self.base, env=env, capture_output=True, text=True)
                if home in (SCRIPTS.parent, SCRIPTS):
                    self.assertNotEqual(proc.returncode, 0)
                    self.assertIn('FILM_SUBTITLES_HOME', proc.stderr)
                else:
                    self.assertEqual(proc.returncode, 0, proc.stderr)
                    self.assertEqual(Path(proc.stdout.strip()), (home or self.base) / 'films')

    def test_status_does_not_create_missing_lock(self):
        film.write(self.base / 'progress/one.json', {'state': 'running'})
        m = {'title': 'Sample', 'id': 'sample-2000', 'edition': None, 'video': {'ms': 500}}
        out = io.StringIO()
        with mock.patch.object(film, 'media', return_value=(m, None, None)), contextlib.redirect_stdout(out):
            film.status(self.base)
        self.assertIn('stale', out.getvalue())
        self.assertFalse((self.base / 'progress/one.lock').exists())

    def test_public_entry_only(self):
        film.check_public_url('https://example.org/watch?v=example&t=34')
        for url in ['file:///tmp/a', 'https://user@example.org/watch',
                    'https://example.org/?access_token=example',
                    'https://example.org/?X-Amz-Signature=example']:
            with self.subTest(url=url), self.assertRaises(ValueError):
                film.check_public_url(url)

    def test_audio_first_uses_the_same_pcm_after_registration(self):
        import argparse
        import early_audio
        source, video = self.base/'sound.m4a', self.base/'picture.mp4'
        for inputs, output in [('sine=frequency=340:duration=1',source),
                               ('color=blue:s=320x240:d=1:r=25',video)]:
            subprocess.run(['ffmpeg','-nostdin','-v','error','-f','lavfi','-i',inputs,output],check=True)
        name='station-2000'
        with mock.patch.object(film,'FILMS',self.base/'projects'):
            folder=film.FILMS/name
            early_audio.ready(folder,source,'ru')
            pcm=folder/'work/audio.wav'
            initial=(film.sha(pcm),pcm.stat().st_mtime_ns)
            options=argparse.Namespace(name=name,title='Station',note='',url=None,lang='ru',
                alias=[],edition=None,video=video,audio=source,vi=None,ai=None)
            film.init(options)
            self.assertEqual((film.sha(pcm),pcm.stat().st_mtime_ns),initial)
            self.assertEqual(film.read(folder/'manifest.json')['audio']['sha256'],film.sha(source))

    def test_font_source_and_no_clobber(self):
        source, target = self.base / 'source', self.base / 'target'
        source.write_bytes(b'first')
        fonts.install(source, target)
        fonts.install(source, target)
        other = self.base / 'other'
        other.write_bytes(b'second')
        with self.assertRaises(ValueError):
            fonts.install(other, target)
        link = self.base / 'link'
        link.symlink_to(target)
        with self.assertRaises(ValueError):
            fonts.install(other, link)
        self.assertEqual(target.read_bytes(), b'first')
        with mock.patch.dict(os.environ, FILM_ORIGINAL_FONT=str(source), FILM_ORIGINAL_FONT_LICENSE=''):
            with self.assertRaises(ValueError):
                render.license_file('Ru')
            os.environ['FILM_ORIGINAL_FONT_LICENSE'] = str(other)
            self.assertEqual(render.license_file('Ru'), other)

    def test_frame_id_and_temporal_evidence(self):
        out = self.base / 'screen'
        out.mkdir()
        video = self.base / 'test.bin'
        video.write_bytes(b'test')
        frame = self.base / 'sample.jpg'
        frame.write_bytes(b'test frame bytes')
        np.savez(out / 'metrics.npz', ms=[0, 40, 80])
        film.jsonl(out / 'shots.jsonl', [])
        sample = dict(file=frame.name, frame=1, ms=40)
        ocr = dict(file=frame.name, ms=40, hits=[], sha256=film.sha(frame))
        decision = dict(**sample, sha256=ocr['sha256'], decision='read', hits=0, events=['V0001'])
        event = dict(id='V0001', start=0, end=80, zh='车站', ru='Station', pos='top',
                     evidence=frame.name, doubt='')
        for name, data in [('frames',sample), ('vision',ocr), ('events',event), ('decisions',decision)]:
            film.jsonl(out / (name+'.jsonl'), [data])
        screen.audit(self.base, out, video)
        film.jsonl(out / 'events.jsonl', [dict(event, end=40)])
        with self.assertRaisesRegex(ValueError, 'in-interval'):
            screen.audit(self.base, out, video)
        film.jsonl(out / 'decisions.jsonl', [dict(decision, frame=2)])
        with self.assertRaisesRegex(ValueError, 'mismatch'):
            screen.audit(self.base, out, video)


if __name__ == '__main__':
    unittest.main()
