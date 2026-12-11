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


if __name__ == '__main__':
    unittest.main()
