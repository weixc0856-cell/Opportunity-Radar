"""Concurrent RSS/Atom fetcher for direct high-signal sources (Python stdlib only)."""
from __future__ import annotations

import datetime
import email.utils
import hashlib
import html
import logging
import re
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Dict, List, Optional

from .freshrss_client import Article

PAYWALL_NOISE_PATTERNS = (
    r'subscribe to continue reading',
    r'this post is for paid subscribers',
    r'already a paid subscriber\? sign in',
    r'create a free account to read',
    r'enable javascript and cookies to continue',
    r'403 forbidden',
    r'access denied',
)


def clean_html_text(raw_html: str, max_chars: int = 4500) -> str:
    """Strip HTML tags, decode entities, trim paywall boilerplate, and break on sentence boundaries."""
    if not raw_html:
        return ''
    text = re.sub(r'<(script|style)[^>]*>.*?</\1>', ' ', raw_html, flags=re.DOTALL | re.IGNORECASE)
    text = re.sub(r'</?(p|div|br|li|h[1-6])[^>]*>', '\n', text, flags=re.IGNORECASE)
    text = re.sub(r'<[^>]+>', ' ', text)
    text = html.unescape(text).replace('\xa0', ' ')
    text = re.sub(r'[ \t]+', ' ', text)
    text = re.sub(r'\n{3,}', '\n\n', text).strip()

    lower_text = text.lower()
    for pattern in PAYWALL_NOISE_PATTERNS:
        if re.search(pattern, lower_text):
            if len(text) < 280:
                return ''
            text = re.split(pattern, text, flags=re.IGNORECASE)[0].strip()

    if len(text) > max_chars:
        truncated = text[:max_chars]
        last_period = max(truncated.rfind('。'), truncated.rfind('. '))
        if last_period > max_chars * 0.6:
            return truncated[: last_period + 1].strip()
        return truncated.strip()
    return text


def parse_pub_date(date_str: str) -> Optional[datetime.datetime]:
    """Parse RFC 2822 (RSS) or ISO 8601 (Atom) timestamps into UTC datetime."""
    if not date_str:
        return None
    raw = date_str.strip()
    try:
        dt = email.utils.parsedate_to_datetime(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return dt.astimezone(datetime.timezone.utc)
    except (TypeError, ValueError):
        pass
    try:
        dt = datetime.datetime.fromisoformat(raw.replace('Z', '+00:00'))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return dt.astimezone(datetime.timezone.utc)
    except ValueError:
        return None


def _strip_ns(tag: str) -> str:
    return tag.split('}', 1)[-1] if '}' in tag else tag


def fetch_feed_articles(
    source_id: str,
    source_name: str,
    feed_url: str,
    cutoff_utc: datetime.datetime,
    timeout: int = 20,
    max_chars: int = 4500,
) -> List[Article]:
    """Fetch a single RSS/Atom feed and return Article objects published after cutoff_utc."""
    if not feed_url:
        return []
    req = urllib.request.Request(
        feed_url,
        headers={'User-Agent': 'OpportunityRadar/2.0 (local research RSS reader)'},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            xml_bytes = resp.read()
    except Exception as exc:
        logging.warning('Direct RSS fetch skipped (%s): %s', source_name, exc)
        return []

    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError as exc:
        logging.warning('Direct RSS XML parse skipped (%s): %s', source_name, exc)
        return []

    root_tag = _strip_ns(root.tag).lower()
    if root_tag in ('rss', 'rdf'):
        entries = [el for el in root.iter() if _strip_ns(el.tag) == 'item']
    elif root_tag == 'feed':
        entries = [el for el in root.iter() if _strip_ns(el.tag) == 'entry']
    else:
        entries = []

    now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
    out: List[Article] = []
    for entry in entries:
        title = link = pub_raw = summary_raw = content_raw = ''
        for child in entry:
            tag = _strip_ns(child.tag)
            if tag == 'title' and child.text:
                title = html.unescape(child.text).strip()
            elif tag == 'link':
                href = child.attrib.get('href', '').strip()
                rel = child.attrib.get('rel', 'alternate')
                if href and rel == 'alternate':
                    link = href
                elif child.text and not link:
                    link = child.text.strip()
            elif tag in ('pubDate', 'published', 'updated', 'date') and child.text:
                if not pub_raw or tag in ('pubDate', 'published'):
                    pub_raw = child.text.strip()
            elif tag in ('description', 'summary') and child.text:
                summary_raw = child.text
            elif tag in ('encoded', 'content') and child.text:
                content_raw = child.text

        if not title or not link or not link.startswith(('https://', 'http://')):
            continue
        pub_dt = parse_pub_date(pub_raw)
        if pub_dt is None or pub_dt < cutoff_utc:
            continue

        clean_content = clean_html_text(content_raw, max_chars=max_chars)
        clean_desc = clean_html_text(summary_raw, max_chars=max_chars)
        clean_summary = clean_content if len(clean_content) > len(clean_desc) else clean_desc
        if len(clean_summary) < 40:
            continue

        art = Article(
            article_id=hashlib.sha256(link.encode('utf-8')).hexdigest()[:16],
            title=title,
            url=link,
            summary=clean_summary,
            published=pub_dt.isoformat(),
            source_name=source_name,
            feed_id=f'direct:{source_id}',
            fetched_at=now_iso,
            content_source='rss_direct',
            retrieval_status='ok',
            feed_summary=clean_summary,
        )
        setattr(art, 'source_id', source_id)
        out.append(art)
    return out


def collect_direct_sources(
    sources: List[Any],
    hours_lookback: int = 168,
    max_workers: int = 8,
    timeout: int = 20,
) -> List[Article]:
    """Concurrently fetch all approved RSS/Atom sources that do not have a FreshRSS feed ID."""
    direct = [
        s for s in sources
        if getattr(s, 'enabled', True)
        and str(getattr(s, 'permission_status', 'approved') or 'approved').lower() == 'approved'
        and getattr(s, 'access_method', '') in ('rss', 'atom')
        and getattr(s, 'feed_url', '')
        and (not getattr(s, 'freshrss_feed_id', '') or str(getattr(s, 'freshrss_feed_id', '')).startswith('direct:'))
    ]
    if not direct:
        return []
    cutoff_utc = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(hours=hours_lookback)
    articles: List[Article] = []
    with ThreadPoolExecutor(max_workers=min(max_workers, len(direct))) as pool:
        futures = {
            pool.submit(fetch_feed_articles, s.source_id, s.name, s.feed_url, cutoff_utc, timeout): s.source_id
            for s in direct
        }
        for fut in as_completed(futures):
            try:
                articles.extend(fut.result())
            except Exception as exc:
                logging.warning('Direct RSS collector error (%s): %s', futures[fut], exc)
    articles.sort(key=lambda a: a.published, reverse=True)
    return articles
