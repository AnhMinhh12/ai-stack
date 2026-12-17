from datetime import date
import json
from pathlib import Path
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch
from xml.etree import ElementTree
from qwen_chat.news import News, dated_rows, topic_for

TODAY = date(2026, 12, 16)
CATALOG = json.loads((Path(__file__).parents[1] / 'qwen_chat/feeds.json').read_text())


class NewsTests(IsolatedAsyncioTestCase):
    def test_topic_and_scope(self):
        for q in ('tin tức công nghệ mới nhất hôm nay 16/12/2026',
                  'technology news today December 16 2026', 'tin công nghệ hôm nay'):
            self.assertEqual(topic_for(q, TODAY, CATALOG), CATALOG[0])
        self.assertEqual(topic_for('bản tin kinh tế hôm nay', TODAY, CATALOG), CATALOG[1])
        for q in ('tin tức công nghệ 15/12/2026', 'tin tức công nghệ hôm qua',
                  'technology news Nvidia', 'công nghệ', 'news site:example.org',
                  'latest technology news in Japan', 'tech news last week'):
            self.assertIsNone(topic_for(q, TODAY, CATALOG))

    def test_date_conversion_and_host(self):
        root = ElementTree.fromstring('<rss><channel/></rss>')
        for stamp, url in [('15 Dec 2026 17:00:00 +0000', 'https://example.org/item'),
                           ('15 Dec 2026 16:59:59 +0000', 'https://example.org/yesterday'),
                           ('16 Dec 2026 08:30:00 +0700', 'https://example.org.evil.com/item'),
                           ('invalid', 'https://example.org/missing')]:
            node = ElementTree.SubElement(root[0], 'item')
            for name, value in [('title', 'Public'), ('link', url), ('pubDate', stamp)]:
                ElementTree.SubElement(node, name).text = value
        rows = list(dated_rows(root, 'https://example.org/feed', TODAY))
        self.assertEqual([r['link'] for r in rows], ['https://example.org/item'])
        self.assertEqual(rows[0]['published_at'], '2026-12-16T00:00:00+07:00')

    async def test_limit_order_scope_and_fallback(self):
        news = News()
        def read(feed, today, domains):
            return [dict(link=feed + str(i), published_at=str(today)) for i in range(5)]
        feed_count = len(CATALOG[0]['feeds'])
        with patch('qwen_chat.news.read_feed', side_effect=read) as mock:
            rows = await news.search('tech news', feed_count, [])
            self.assertEqual([r['link'] for r in rows], [f+'0' for f in CATALOG[0]['feeds']])
            await news.search('technology news', 1, [])
            self.assertEqual(mock.call_count, feed_count)
            self.assertIsNone(await News().fetch(rows[0]['link']))
        with patch('qwen_chat.news.read_feed', return_value=[]):
            self.assertEqual(await News().search('tech news', 5, []), [])
