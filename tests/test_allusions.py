import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'codex-video-subtitle-skill/scripts'))
import allusions as guide
from film import write


class TestGuide(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.p = self.root / 'parts/part-2/editions/long'
        self.m = dict(title='测试', year=2026, part=2, edition='long', video=dict(ms=6050))
        self.spec = dict(review={t: '已核对测试样本' for t in guide.THEMES},
                         themes={'N0010': ['文学', '语言双关']},
                         routes=[dict(title='词义转换', ids=['N0010'])])
        self.note = dict(kind='note', id='N0010', zh='短注', explanation='原义和戏仿',
                         source='</script><img src=x>', raw_start=4000, start=3980, end=6000)

    def build(self, *notes):
        write(self.p / 'research/guide.json', self.spec)
        prepared = guide.prepare(self.p, self.m, [{'kind':'dialogue'}, *notes], 'v002')
        return guide.render(self.p, prepared)

    def test_exact_times_multitag_and_safety(self):
        summary = self.build(self.note)
        self.assertEqual(summary['themes'], {'文学':1, '语言双关':1})
        html = (self.p / guide.PAGE).read_text()
        self.assertNotIn('</script><img', html)
        data = json.loads(html.split('id="data">')[1].split('</script>')[0])
        self.assertEqual(data['notes'][0]['start'], 3980)
        self.assertEqual(data['edition'], '2026 · 第 2 部 · long · v002')
        self.assertEqual(data['notes'][0]['source'], self.note['source'])

    def test_missing_guide_rejected(self):
        with self.assertRaisesRegex(ValueError,'五类典故'):
            guide.prepare(self.p, self.m, [], 'v002')

    def test_no_invented_notes(self):
        self.spec.update(themes={}, routes=[])
        self.assertEqual(self.build()['notes'], 0)
        del self.spec['review']['政治']
        with self.assertRaisesRegex(ValueError, '政治'):
            self.build()

    def test_bad_links_and_incomplete_notes(self):
        for fields in (dict(source=''), dict(explanation='待补'), dict(zh=' '),
                       dict(start=-10), dict(end=6051), dict(id='N0002')):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                self.build(dict(self.note, **fields))
        with self.assertRaisesRegex(ValueError, '重复'):
            self.build(self.note, self.note)
        with self.assertRaisesRegex(ValueError, '未上屏'):
            self.build()
        self.spec['routes'][0]['ids'] = ['N0001']
        with self.assertRaisesRegex(ValueError, '线索'):
            self.build(self.note)
        for tags in ([], ['历史', '历史'], ['政治与历史']):
            self.spec['themes']['N0010'] = tags
            with self.assertRaisesRegex(ValueError, '主题'):
                self.build(self.note)
