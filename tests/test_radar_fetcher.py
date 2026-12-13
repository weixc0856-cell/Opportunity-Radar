import datetime
import io
import unittest
from types import SimpleNamespace
from unittest import mock

from opportunity_radar import radar_fetcher


RSS_SAMPLE = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:content="http://purl.org/rss/1.0/modules/content/">
  <channel>
    <title>Test Feed</title>
    <item>
      <title>Rich Content Post</title>
      <link>https://example.org/post-1</link>
      <pubDate>Thu, 10 Dec 2026 08:00:00 GMT</pubDate>
      <description>Short teaser description that is just over 120 characters long to verify we still prefer the much richer full content:encoded payload instead of stopping here.</description>
      <content:encoded><![CDATA[<p>Full analysis paragraph with concrete numbers: enterprise AI renewals rose 42% year over year across 180 accounts, driven by workflow integration rather than model benchmarks.</p><p>Second paragraph with customer retention metrics and unit economics details that matter for founders.</p>]]></content:encoded>
    </item>
    <item>
      <title>Old Post</title>
      <link>https://example.org/old</link>
      <pubDate>Mon, 01 Dec 2026 08:00:00 GMT</pubDate>
      <description>Old article body that should be filtered out by the cutoff timestamp.</description>
    </item>
  </channel>
</rss>
"""


class _FakeResp(io.BytesIO):
    def __enter__(self):
        return self
    def __exit__(self, *args):
        return False


class RadarFetcherTests(unittest.TestCase):
    def test_clean_html_text_strips_tags_and_paywall_tail(self):
        raw = '<p>Useful analysis about cloud margins and enterprise contracts.</p>' * 6 + '<p>Subscribe to continue reading this paid post.</p>'
        cleaned = radar_fetcher.clean_html_text(raw, max_chars=500)
        self.assertIn('Useful analysis about cloud margins', cleaned)
        self.assertNotIn('Subscribe to continue reading', cleaned)

    def test_fetch_feed_articles_prefers_richer_content_encoded_and_filters_cutoff(self):
        cutoff = datetime.datetime(2026, 12, 9, 0, 0, tzinfo=datetime.timezone.utc)
        with mock.patch('urllib.request.urlopen', return_value=_FakeResp(RSS_SAMPLE)):
            arts = radar_fetcher.fetch_feed_articles('test-src', 'Test Source', 'https://example.org/feed', cutoff)
        self.assertEqual(len(arts), 1)
        self.assertEqual(arts[0].title, 'Rich Content Post')
        self.assertIn('enterprise AI renewals rose 42%', arts[0].summary)
        self.assertEqual(arts[0].feed_id, 'direct:test-src')
        self.assertEqual(getattr(arts[0], 'source_id', ''), 'test-src')

    def test_collect_direct_sources_picks_direct_prefix_sources_only(self):
        sources = [
            SimpleNamespace(source_id='fr1', name='FR', access_method='rss', feed_url='https://a.invalid/rss', freshrss_feed_id='12'),
            SimpleNamespace(source_id='dir1', name='Dir', access_method='rss', feed_url='https://b.invalid/rss', freshrss_feed_id='direct:dir1'),
        ]
        seen = []
        def fake_fetch(sid, name, url, cutoff, timeout):
            seen.append(sid)
            return []
        with mock.patch.object(radar_fetcher, 'fetch_feed_articles', side_effect=fake_fetch):
            radar_fetcher.collect_direct_sources(sources, hours_lookback=72)
        self.assertEqual(seen, ['dir1'])

    def test_clean_html_text_retains_long_essay_up_to_4500_chars(self):
        para = '<p>Enterprise AI spending rose 48% in Q3 across 200 surveyed CFOs with verified contract renewals. </p>'
        raw = para * 40  # ~3800 chars
        cleaned = radar_fetcher.clean_html_text(raw)
        self.assertGreater(len(cleaned), 3000)
        self.assertLessEqual(len(cleaned), 4500)

    def test_filter_recent_articles_drops_stale_freshrss_items(self):
        from opportunity_radar.cli import _filter_recent_articles
        now = datetime.datetime(2026, 12, 12, 6, 0, tzinfo=datetime.timezone.utc)
        fresh = SimpleNamespace(published='2026-12-10T08:00:00+00:00', title='fresh')
        stale = SimpleNamespace(published='2026-11-17T08:00:00+00:00', title='stale')
        undated = SimpleNamespace(published='', title='undated')
        kept = _filter_recent_articles([fresh, stale, undated], max_age_days=14, now=now)
        self.assertEqual([a.title for a in kept], ['fresh', 'undated'])
        self.assertEqual(len(_filter_recent_articles([fresh, stale], max_age_days=0, now=now)), 2)

    def test_needs_reanalysis_skips_model_only_switch_by_default(self):
        from opportunity_radar.analyzer import analysis_input_hash
        from opportunity_radar.cli import _needs_reanalysis

        art = SimpleNamespace(
            url='https://example.invalid/post',
            title='Grid AI Pilot',
            summary='Utilities cut peak congestion by 18% across 12 substations.',
        )
        prev_meta = {
            'model': 'claude-sonnet-5',
            'input_hash': analysis_input_hash(art.url, art.title, art.summary, 'claude-sonnet-5'),
        }
        # Same model & content -> skip
        self.assertFalse(_needs_reanalysis(art, prev_meta, 'claude-sonnet-5'))
        # Model switched to local Qwen, content & prompt unchanged -> skip by default
        self.assertFalse(_needs_reanalysis(art, prev_meta, 'Qwen4-35B-A3B'))
        # Explicit opt-in flag forces re-analysis on model switch
        self.assertTrue(_needs_reanalysis(art, prev_meta, 'Qwen4-35B-A3B', reanalyze_on_model_change=True))
        # Genuine content update still triggers re-analysis even when model also changed
        edited = SimpleNamespace(url=art.url, title=art.title, summary=art.summary + ' Updated with Q4 data.')
        self.assertTrue(_needs_reanalysis(edited, prev_meta, 'Qwen4-35B-A3B'))
        # Prompt change still triggers re-analysis
        old_prompt_meta = {
            'model': 'claude-sonnet-5',
            'input_hash': analysis_input_hash(art.url, art.title, art.summary, 'claude-sonnet-5', prompt_version='v9', prompt_hash='oldhash'),
        }
        self.assertTrue(_needs_reanalysis(art, old_prompt_meta, 'Qwen4-35B-A3B'))


if __name__ == '__main__':
    unittest.main()
