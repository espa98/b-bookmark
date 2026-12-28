"""수집기가 여러 블로그를 함께 가져오기."""
import threading
import unittest
from unittest.mock import patch

import collector
import feeds
import store
import test_bookmark as base
from test_bookmark import item, page, rss


class CollectTests(unittest.TestCase):
    temporary_database = base.SiteTests.temporary_database
    fail_404 = staticmethod(base.SiteTests.fail_404)
    setUp = base.SiteTests.setUp

    def blogs(self, count):
        for n in range(count):
            url, home = f'https://b{n}.tistory.com/rss', f'https://b{n}.tistory.com'
            self.pages[url] = rss(item(n), home=home)
            store.register(feeds.parse(page(self.pages[url], url)), 'all', [])
        with store.connect() as db:
            db.execute('UPDATE blogs SET next_check=0')

    def test_blogs_are_fetched_at_the_same_time(self):
        self.blogs(4)
        together = threading.Barrier(4, timeout=5)

        def slow(url, *args):
            together.wait()
            return page(self.pages[url], url)
        with patch.object(feeds, 'download', slow):
            collector.collect()
        with store.connect() as db:
            self.assertEqual([r['fails'] for r in db.execute('SELECT fails FROM blogs')], [0, 0, 0, 0])
