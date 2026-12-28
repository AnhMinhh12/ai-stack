"""Dated discovery for public news. Never send the user's query to a feed."""
import asyncio
import html
import json
import logging
import re
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import urlsplit

VN = timezone(timedelta(hours=7))
log = logging.getLogger(__name__)


def topic_for(query, today, catalog):
    text = ' '.join(query.lower().split())
    if text.startswith('tin ') and not text.startswith(('tin tức ', 'tin mới ')):
        text = 'tin tức ' + text[4:]
    if not re.search(r'\b(news|headlines|tin tức|bản tin|tin mới|thời sự)\b', text):
        return None
    if re.search(r'\b(yesterday|last|week|month|tomorrow|hôm qua|tuần|tháng trước|ngày mai|site:)\b', text):
        return None
    # Only accelerate broad current topics. Leave residual terms (e.g. companies,
    # geographic constraints and historical dates) for the original search.
    for fmt in ('%d/%m/%Y', '%Y-%m-%d', '%d-%m-%Y', '%B %d, %Y', '%B %d %Y', '%d %B %Y'):
        text = text.replace(today.strftime(fmt).lower(), ' ')
    text = re.sub(r'\b(news|headlines|tin tức|bản tin|tin mới|thời sự|latest|today|current|hôm nay|mới nhất|nổi bật|cập nhật|ngày|tổng hợp|nhất)\b', ' ', text)
    text = ' '.join(text.strip(' ,:.–-').split())
    return next((t for t in catalog if text in t['terms']), None)


def entries(data, feed, today):
    from defusedxml.ElementTree import fromstring

    return dated_rows(fromstring(data), feed, today)


def dated_rows(root, feed, today):
    for item in root.findall('./channel/item')[:60]:
        try:
            stamp = parsedate_to_datetime(item.findtext('pubDate') or '')
            if not stamp.tzinfo:
                continue
            stamp = stamp.astimezone(VN)
            link = (item.findtext('link') or '').strip()
            parts = urlsplit(link)
            if stamp.date() != today or parts.scheme != 'https' or parts.netloc != urlsplit(feed).netloc:
                continue
            title = html.unescape((item.findtext('title') or '').strip())
            if not title or not parts.path.strip('/'):
                continue
            desc = html.unescape(re.sub('<[^>]+>', ' ', item.findtext('description') or ''))
            yield dict(link=link, title=title[:200], snippet=' '.join(desc.split())[:160],
                       published_at=stamp.isoformat(), evidence='rss')
        except (TypeError, ValueError, OverflowError):
            continue


def download(url, maximum):
    from open_webui.retrieval.web.utils import validate_url, get_ssrf_safe_requests_session

    validate_url(url)
    with get_ssrf_safe_requests_session(store_cookies=False) as session:
        with session.get(url, timeout=(2, 4), stream=True, allow_redirects=False) as response:
            if response.status_code != 200:
                raise ValueError('non-200')
            data = bytearray()
            for chunk in response.iter_content(32768):
                data.extend(chunk)
                if len(data) > maximum:
                    raise ValueError('oversized')
            return bytes(data)


def read_feed(feed, today, domains):
    from open_webui.retrieval.web.main import get_filtered_results
    from open_webui.retrieval.web.utils import validate_url
    from qwen_chat.cache import RSS_CACHE, RSS_FEED_TTL_SECONDS

    if domains and not get_filtered_results([{'url': feed}], domains):
        return []
    cache_key = f"{feed}|{today.isoformat()}"
    cached = RSS_CACHE.get(cache_key)
    if cached is not None:
        rows = [dict(r) for r in cached]
    else:
        rows = list(entries(download(feed, 1500000), feed, today))
        if rows:
            RSS_CACHE.set(cache_key, [dict(r) for r in rows[:20]], RSS_FEED_TTL_SECONDS)
    if domains:
        rows = get_filtered_results(rows, domains)
    # All RSS links already share the feed's HTTPS netloc (enforced by dated_rows).
    # Validate the feed host once instead of running up to 10 sequential DNS checks
    # on a cold start, which frequently exceeded the 4s feed timeout.
    feed_netloc = urlsplit(feed).netloc
    validated_hosts: set[str] = set()
    if rows:
        validate_url(feed)
        validated_hosts.add(feed_netloc)
    safe_rows = []
    for row in rows[:10]:
        parts = urlsplit(row['link'])
        if parts.scheme != 'https' or not parts.netloc or parts.username is not None:
            continue
        if parts.netloc not in validated_hosts:
            validate_url(row['link'])
            validated_hosts.add(parts.netloc)
        safe_rows.append(row)
    return safe_rows


def extract(data):
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(data, 'html.parser')
    for node in soup.select('script,style,nav,footer,aside,form,noscript,[hidden]'):
        node.decompose()
    for selector in ('[itemprop=articleBody]', '.entry-content', 'article'):
        root = soup.select_one(selector)
        if root:
            paragraphs = [p.get_text(' ', strip=True) for p in root.select('p')]
            text = '\n'.join(dict.fromkeys(p for p in paragraphs if len(p) >= 35))
            if len(text) >= 350:
                return text
    return None


_FEED_CATALOG_CACHE: tuple[str, int, int, list] | None = None


def _load_feed_catalog() -> list:
    """Load feeds.json with mtime/size cache so edits take effect immediately without disk churn."""
    global _FEED_CATALOG_CACHE
    path = Path(__file__).with_name('feeds.json')
    stat = path.stat()
    key = (str(path), stat.st_mtime_ns, stat.st_size)
    if _FEED_CATALOG_CACHE is not None and _FEED_CATALOG_CACHE[:3] == key:
        return _FEED_CATALOG_CACHE[3]
    catalog = json.loads(path.read_text())
    _FEED_CATALOG_CACHE = (*key, catalog)
    return catalog


class News:
    """One instance per chat request. Only previously validated links can use the fast reader."""
    def __init__(self):
        self.links = {}
        self.tasks = {}

    async def search(self, query, limit, domains):
        today = datetime.now(VN).date()
        catalog = _load_feed_catalog()
        topic = topic_for(query, today, catalog)
        if not topic:
            return []
        async def load(feed):
            try:
                return await asyncio.wait_for(asyncio.to_thread(read_feed, feed, today, domains), 4)
            except Exception as exc:
                log.warning('News feed unavailable: %s', type(exc).__name__)
                return []
        tasks = []
        for feed in topic['feeds']:
            if feed not in self.tasks:
                self.tasks[feed] = asyncio.create_task(load(feed))
            tasks.append(self.tasks[feed])
        groups = await asyncio.gather(*tasks)
        results = {}
        for i in range(10):
            for group in groups:
                if i < len(group):
                    results.setdefault(group[i]['link'], group[i])
        rows = list(results.values())[:limit]
        self.links.update({r['link']: r['published_at'] for r in rows})
        return rows

    async def fetch(self, url):
        if url not in self.links:
            return None
        try:
            from open_webui.models.config import Config
            from qwen_chat.cache import ARTICLE_CACHE, ARTICLE_TTL_SECONDS

            maximum = await Config.get('web.fetch.max_content_length')
            text = ARTICLE_CACHE.get(url)
            if not text:
                text = await asyncio.wait_for(asyncio.to_thread(lambda: extract(download(url, 3000000))), 6)
                if text:
                    ARTICLE_CACHE.set(url, text, ARTICLE_TTL_SECONDS)
            if text:
                result = f'Published (RSS, UTC+7): {self.links[url]}\n{text}'
                return result[:maximum] if maximum else result
        except Exception as exc:
            from qwen_chat.web import page_timeout_error
            timeout = page_timeout_error(exc)
            if timeout:
                return timeout
            log.warning('News article unavailable: %s', type(exc).__name__)
        return None
