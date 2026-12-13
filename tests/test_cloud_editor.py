import json
import unittest
from unittest.mock import Mock, patch

from opportunity_radar.editor import edit_brief


class EditorTests(unittest.TestCase):
    def setUp(self):
        self.items = [dict(url='private' + str(i), analysis={'facts': [
            dict(status='located', text='费率9%', quote='rate 9%'),
            dict(status='missing', text='不可用', quote='不应外发')]}) for i in range(4)]
        self.data = dict(t1=[dict(url=x['url'], source='src', published='today',
                                  title='原稿') for x in self.items[:3]],
                         t2=[dict(headline='速览')])
        stub = patch('opportunity_radar.editor.email_funnel', return_value=self.data)
        stub.start()
        self.addCleanup(stub.stop)

    def test_one_call_bounded_and_no_invented_figures_or_links(self):
        edits = [dict(id=i, title=t, summary='费率9%', insight='需核对范围', label='待确认',
                      url='changed') for i, t in enumerate(['新稿', '涨到19%', 'https://invalid/'])]
        call = Mock(return_value=json.dumps(edits))
        output, count = edit_brief(self.items, 'today', call)
        call.assert_called_once()
        payload = call.call_args.args[1]
        self.assertEqual(len(json.loads(payload)), 3)
        for secret in ('private', '不应外发', '速览'):
            self.assertNotIn(secret, payload)
        self.assertEqual(count, 1)
        self.assertEqual([x['title'] for x in output['t1']], ['新稿', '原稿', '原稿'])
        self.assertEqual(output['t1'][0]['url'], 'private0')

    def test_failure_keeps_local_output(self):
        for call in (Mock(side_effect=TimeoutError), Mock(return_value='invalid')):
            data, count = edit_brief(self.items, 'today', call)
            self.assertEqual(count, 0)
            self.assertEqual(data, self.data)

    def test_source_name_does_not_authorize_a_new_figure(self):
        for card in self.data['t1']:
            card['source'] = 'a16z (Andreessen Horowitz)'
        edits = [dict(id=i, title=t, summary='据a16z披露，费率9%', insight='需核对范围', label='待确认')
                 for i, t in enumerate(['费率变动', '新增16家'])]
        with self.assertLogs(level='WARNING') as logs:
            output, count = edit_brief(self.items, 'today', lambda *_: json.dumps(edits))
        self.assertEqual(count, 1)
        self.assertEqual(output['t1'][1]['title'], '原稿')
        self.assertIn('unsupported numbers: 16', logs.output[0])


class UsageTests(unittest.TestCase):
    @patch('urllib.request.urlopen')
    def test_daily_and_weekly_with_empty_retry(self, request):
        from types import SimpleNamespace
        from opportunity_radar.cli import _weekly_llm_caller
        from opportunity_radar.editor import caller
        from opportunity_radar.digest import render_digest
        from opportunity_radar.render_html import render_html
        settings = SimpleNamespace(editor_model='test', editor_api_key='k')
        rows = []
        request.return_value.__enter__.return_value.read.side_effect = [
            json.dumps(dict(content=[dict(type='text', text=t)] if t else [],
                            usage=dict(input_tokens=i, output_tokens=20, cache_read_input_tokens=7))).encode()
            for i, t in [(1, 'daily'), (2, ''), (3, 'weekly')]]
        with self.assertLogs(level='INFO') as logs:
            self.assertEqual(caller(settings, usage_log=rows)('s', 'u'), 'daily')
            self.assertEqual(_weekly_llm_caller(settings, rows)('s', 'u'), 'weekly')
        self.assertEqual(sum('Cloud usage' in line for line in logs.output), 3)
        self.assertTrue(any('input_tokens=2 output_tokens=20' in line for line in logs.output))
        stats = dict(fetched=0, analyzed=0, failed=0, cloud_usage=rows)
        note = '云端 Token（日报 1 次 · 周报 2 次）输入 6 · 输出 60 · 缓存读 21'
        self.assertTrue(render_digest([], stats, include_appendix=False)[1].endswith(note))
        self.assertIn(note, render_html([], stats, include_appendix=False))
