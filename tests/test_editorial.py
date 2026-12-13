import hashlib
import unittest
from unittest.mock import Mock, patch

from opportunity_radar import cli
from opportunity_radar.analyzer import analysis_input_hash
from opportunity_radar.digest import _email_copy, email_funnel
from opportunity_radar.freshrss_client import Article
from opportunity_radar.store import Store


class EditorialTests(unittest.TestCase):
    def article(self, name, source):
        return Article(name, name, 'https://example.org/' + name, 'text', '', feed_id=source)

    def test_direct_slice_rotates_sources_and_preserves_corrections(self):
        articles = [self.article(k, feed) for k, feed in zip('abcdef', 'aaabcd')]
        store = Mock()
        store.analyzed_inputs.return_value = {
            Store.key(articles[0].url): ('a', hashlib.sha256(b'text').hexdigest()),
            Store.key(articles[4].url): ('e', 'older')}
        chosen = cli._direct_slice(articles + [articles[1]], [articles[-1]], store, limit=4)
        self.assertEqual([a.title for a in chosen], ['e', 'b', 'd', 'c'])

    def test_only_unchanged_v10_is_reused_for_pinned_edit(self):
        a = self.article('a', 'x')
        old = '95b2bc2166d8'
        meta = dict(model='prior', prompt_hash=old, input_hash=analysis_input_hash(
            a.url, a.title, a.summary, 'prior', '10', old))
        with patch.object(cli, 'PROMPT_VERSION', '11'), patch.object(cli, 'PROMPT_HASH', 'c1dd7b1756a0'):
            self.assertFalse(cli._needs_reanalysis(a, meta, 'qwen4'))
            self.assertTrue(cli._needs_reanalysis(a, meta, 'qwen4', reanalyze_on_model_change=True))
            a.summary += ' correction'
            self.assertTrue(cli._needs_reanalysis(a, meta, 'qwen4'))

    def test_unlocated_text_cannot_replace_a_headline(self):
        x = {'analysis': {'action_title': '9%成为行业基准', 'so_what': '已形成行业基准',
                          'summary_zh': '平台披露调整。', 'gaps': [{'missing': '适用范围'}],
                          'facts': [{'status': 'not_found', 'text': '9%是全行业基准'},
                                    {'status': 'located', 'text': '甲平台佣金降至9%'}]}}
        self.assertEqual(_email_copy(x), ('甲平台佣金降至9%', '平台披露调整。', '待确认', '适用范围'))

    def test_brief_prefers_reported_change_and_omits_title_only(self):
        x = {'analysis': {'action_title': '甲平台调整费率', 'summary_zh': '公司披露费率由11%降至9%。',
                          'so_what': '行业将洗牌。'}, 'evidence_level': 'title', 'status': 'priority'}
        self.assertEqual(_email_copy(x, brief=True)[1], '公司披露费率由11%降至9%。')
        result = email_funnel([x])
        self.assertFalse(result['t1'] or result['t2'])

    def test_regulatory_inference_is_not_an_obligation(self):
        x = {'analysis': {'action_title': '监管推动平台降费', 'so_what': '平台需调整费率以满足监管要求',
                          'facts': [{'status': 'located', 'text': '甲平台下调信息服务费上限'}],
                          'gaps': [{'missing': '新费率何时适用'}]}}
        self.assertEqual(_email_copy(x), ('甲平台下调信息服务费上限', '', '待确认', '新费率何时适用'))

    def test_current_prompt_requires_located_evidence_for_email(self):
        x = {'meta': {'prompt_version': '11'}, 'status': 'priority', 'evidence_level': 'summary',
             'analysis': {'action_title': '甲平台调整费率', 'facts': []}}
        result = email_funnel([x])
        self.assertFalse(result['t1'] or result['t2'])
