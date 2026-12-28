import importlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import uuid
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from urllib.parse import urlsplit

import psycopg
import uvicorn
from fastapi import FastAPI
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

import admin
import collector
import feeds
import store
import web
from web import create_app

URL = 'https://book.tistory.com/rss'


def item(n, title=None, category='', date='Thu, 02 Jan 2025 12:04:05 +0900', desc='책을 읽고 남긴 감상 ' * 30):
    return (f'<item><title>{title or f"글 {n}"}</title><link>https://book.tistory.com/{n}</link>'
            + (f'<category>{category}</category>' if category else '')
            + (f'<pubDate>{date}</pubDate>' if date else '') + f'<description>{desc}</description></item>')


def rss(*items, head='<?xml version="1.0" encoding="utf-8"?>', home='https://book.tistory.com'):
    return f'{head}<rss><channel><title>책방</title><link>{home}</link>{"".join(items)}</channel></rss>'.encode()


def page(raw, url=URL):
    return feeds.Page(url, raw)


def client(app=None, ip='127.0.0.1'):
    """서버를 켠 PC의 브라우저처럼 접속한다."""
    return TestClient(app or create_app(), base_url='http://localhost', client=(ip, 50000))


class ParseTests(unittest.TestCase):
    def test_double_escaped_title(self):
        post = feeds.parse(page(rss(item(1, '소설 &amp;middot; 시 &amp;lt;여행의 이유&amp;gt;')))).posts[0]
        self.assertEqual(post.title, '소설 · 시 <여행의 이유>')

    def test_missing_date_is_not_now(self):
        self.assertIsNone(feeds.parse(page(rss(item(1, date='')))).posts[0].published)
        self.assertIsNone(feeds.timestamp('어제'))
        self.assertEqual(feeds.timestamp('2025-01-02T03:04:05Z'), feeds.timestamp('Thu, 02 Jan 2025 12:04:05 +0900'))

    def test_excerpt_never_contains_whole_text(self):
        for n in (1, 40, 200, 400):
            text = '가' * n
            out = feeds.parse(page(rss(item(1, desc=text)))).posts[0].summary
            self.assertLess(out.count('가'), n)
            self.assertLessEqual(len(out), 151)

    def test_euc_kr_and_doctype(self):
        raw = rss(item(1), head='<?xml version="1.0" encoding="euc-kr"?><!DOCTYPE rss>').decode().encode('euc-kr')
        self.assertEqual(feeds.parse(page(raw)).name, '책방')
        with self.assertRaises(ValueError):
            feeds.parse(page(b'<!DOCTYPE rss [<!ENTITY a "b">]><rss><channel/></rss>'))

    def test_atom(self):
        raw = ('<feed xmlns="http://www.w3.org/2005/Atom"><title>책방</title><link rel="self" href="/atom"/>'
               '<link href="https://me.kr/"/><entry><title>A</title><link href="/a"/><category term="서평"/>'
               '<updated>2025-01-02T03:04:05Z</updated><content>출판사에서 책을 제공받아 쓴 글입니다. 재미있었다.</content></entry></feed>').encode()
        feed = feeds.parse(page(raw, 'https://me.kr/atom'))
        self.assertEqual((feed.home, feed.posts[0].link, feed.posts[0].categories, feed.posts[0].sponsored),
                         ('https://me.kr/', 'https://me.kr/a', ['서평'], True))

    def test_internal_addresses_are_refused(self):
        for url in ('http://127.0.0.1/rss', 'http://169.254.169.254/', 'file:///x', 'http://a.kr:22/', 'http://u@a.kr/'):
            with self.assertRaises(ValueError):
                feeds.download(url)


class FindTests(unittest.TestCase):
    def find(self, url, pages):
        asked = []

        def fake(u, *a):
            asked.append(u)
            if u not in pages:
                raise ValueError('HTTP 404')
            return page(pages[u], u)
        with patch.object(feeds, 'download', fake):
            return feeds.find(url), asked

    def test_platform_rules(self):
        for url, want in [('book.tistory.com/123', URL),
                          ('https://velog.io/@me/post', 'https://v3.velog.io/rss/@me'),
                          ('https://blog.naver.com/me/223', 'https://rss.blog.naver.com/me.xml'),
                          ('https://m.blog.naver.com/PostList.naver?blogId=me', 'https://rss.blog.naver.com/me.xml')]:
            feed, asked = self.find(url, {want: rss(item(1))})
            self.assertEqual((feed.url, asked), (want, [want]))

    def test_link_in_page_skips_comments(self):
        html = (b'<!DOCTYPE html><link rel="alternate" type="application/rss+xml" title="Comments" href="/comments/feed/">'
                b'<link rel="alternate" type="application/rss+xml" href="/feed/">')
        feed, _ = self.find('https://me.kr/', {'https://me.kr/': html, 'https://me.kr/feed/': rss(item(1))})
        self.assertEqual(feed.url, 'https://me.kr/feed/')

    def test_common_paths_and_failure(self):
        feed, _ = self.find('https://me.kr', {'https://me.kr': b'<html>', 'https://me.kr/rss.xml': rss(item(1))})
        self.assertEqual(feed.url, 'https://me.kr/rss.xml')
        for pages in ({}, {'https://me.kr': b'<html>'}):
            with self.assertRaises(feeds.FeedError):
                self.find('https://me.kr', pages)

    def test_naver_home_has_no_tracking(self):
        raw = rss(home='https://blog.naver.com/me?fromRss=true&amp;trackingCode=rss')
        self.assertEqual(feeds.parse(page(raw, 'https://rss.blog.naver.com/me.xml')).home, 'https://blog.naver.com/me')

    def test_velog_blogs_are_distinct(self):
        a, b = (feeds.parse(page(rss(home='https://velog.io/'), f'https://v3.velog.io/rss/@{n}')) for n in 'ab')
        self.assertFalse(set(feeds.blog_keys(a.url, a.home)) & set(feeds.blog_keys(b.url, b.home)))
        self.assertIn(feeds.key('https://v2.velog.io/rss/@a'), feeds.blog_keys(a.url, a.home))


# app.js를 화면 없이 실행하는 틀. 화면 요소는 아무 일도 하지 않는 것으로 바꿔 둔다.
FAKE_BROWSER = r"""
const vm = require('vm'), fs = require('fs')
const sent = [], handlers = {}
const stub = () => new Proxy(function () {}, {
  get: (t, k) => k === Symbol.toPrimitive ? () => '' : k in t && k !== 'name' && k !== 'length' ? t[k] : (t[k] = stub()),
  apply: () => stub()
})
const element = stub()
const page = {
  document: {querySelector: () => element, querySelectorAll: () => [], addEventListener: (name, f) => handlers[name] = f},
  localStorage: {}, sessionStorage: {}, navigator: {}, setInterval: () => 0, location: {origin: ''}, console,
  fetch: async (url, options) => {
    if (options && options.method === 'POST') sent.push([url, options.body])
    return {ok: true, status: 200, json: async () => url === '/api/feed' ? {posts: [], blogs: []} : {blogs: []}}
  }
}
vm.createContext(page)
vm.runInContext(fs.readFileSync(process.argv[1], 'utf8'), page)
"""


@unittest.skipUnless(shutil.which('node'), 'Node.js가 있어야 화면 코드를 시험합니다.')
class ScreenTests(unittest.TestCase):
    def browse(self, script):
        app = str(Path(__file__).parent / 'static' / 'app.js')
        done = subprocess.run(['node', '-e', FAKE_BROWSER + script, app], capture_output=True, encoding='utf-8', timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def test_pending_blog_has_approve_button(self):
        rows = self.browse("""
const blog = {id: 7, name: '책방', home: 'https://a.kr', total: 1, boards: []}
console.log(JSON.stringify([
  page.blogRow({...blog, status: 'pending', waiting: [{title: '<b>글</b>', link: 'https://a.kr/1'}]}),
  page.blogRow({...blog, status: 'public'}),
  page.blogRow({name: '책방', home: 'https://a.kr', total: 1, boards: []})]))
""")
        pending, public, visitor = rows
        self.assertIn('data-approve="7"', pending)
        self.assertIn('href="https://a.kr/1"', pending)
        self.assertIn('&lt;b&gt;글&lt;/b&gt;', pending)
        self.assertNotIn('data-approve', public + visitor)

    def test_approve_button_publishes_the_blog(self):
        sent = self.browse("""
const button = {dataset: {approve: '7'}, classList: {contains: () => false}, textContent: '승인'}
handlers.click({target: {closest: s => s === 'button' ? button : null}})
setTimeout(() => console.log(JSON.stringify(sent)), 50)
""")
        self.assertEqual(sent, [['/api/manage/7/approve', '{}']])


class SiteTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, DATABASE_URL=self.temporary_database(), PUBLIC_URL='https://bookmark.example')
        env.start()
        self.addCleanup(env.stop)
        self.pages = {URL: rss(*[item(n, category='책') for n in range(3)], item(9, '여행 사진', '여행'))}
        fake = patch.object(feeds, 'download', lambda u, *a: page(self.pages[u], u) if u in self.pages else self.fail_404())
        fake.start()
        self.addCleanup(fake.stop)
        sleep = patch.object(collector.time, 'sleep')
        sleep.start()
        self.addCleanup(sleep.stop)
        self.web = client()

    def temporary_database(self):
        """테스트마다 빈 스키마를 만들고 끝나면 지운다."""
        url = os.getenv('TEST_DATABASE_URL') or 'postgresql://postgres:test@127.0.0.1:54399/postgres'
        self.assertIn(urlsplit(url).hostname, ('127.0.0.1', 'localhost'), '테스트는 내 PC의 DB에서만 합니다.')
        schema = f'test_{uuid.uuid4().hex}'

        def run(sql):
            with psycopg.connect(url, autocommit=True) as db:
                db.execute(sql)
        run(f'CREATE SCHEMA {schema}')
        self.addCleanup(run, f'DROP SCHEMA {schema} CASCADE')
        self.addCleanup(store.close)
        return f'{url}?options=-csearch_path%3D{schema}'

    @staticmethod
    def fail_404():
        raise ValueError('HTTP 404')

    def register(self, mode='category', terms=('책',), feed=URL, **more):
        return self.web.post('/api/blogs', json=dict(feed=feed, mode=mode, terms=list(terms), owner=True, **more))

    def collect(self):
        with store.connect() as db:
            db.execute('UPDATE blogs SET next_check=0')
        collector.collect()

    def titles(self):
        return {p['title'] for p in self.web.get('/api/feed').json()['posts']}

    def test_boards(self):
        self.assertEqual(self.register(board='nope').status_code, 400)
        self.assertEqual(self.register(board=['talk']).status_code, 400)
        self.assertEqual(self.register(board='talk').status_code, 200)
        self.assertEqual({tuple(p['boards']) for p in self.web.get('/api/feed').json()['posts']}, {('talk',)})
        self.assertEqual(self.web.get('/api/feed').json()['blogs'][0]['boards'], ['talk'])
        self.assertIn('BookMark · 북토크', self.web.get('/rss.xml?board=talk').text)
        self.assertEqual(self.web.get('/rss.xml?board=talk').text.count('<item>'), 3)
        self.assertEqual(self.web.get('/rss.xml?board=club').text.count('<item>'), 0)
        self.assertEqual(self.web.get('/rss.xml').text.count('<item>'), 3)
        self.assertEqual(self.web.get('/rss.xml?board=nope').status_code, 404)

    def test_categories_go_to_different_menus(self):
        both = item(5, '둘 다', '책').replace('</item>', '<category>모임</category></item>')
        self.pages[URL] = rss(item(1, category='책'), item(2, category='모임'), both, item(3, category='강연'), item(4, category='일상'))
        self.assertEqual(self.register(terms=[['책', ''], ['모임', 'club'], ['강연', 'talk']]).status_code, 200)
        menus = lambda: {p['title']: p['boards'] for p in self.web.get('/api/feed').json()['posts']}
        want = {'글 1': [], '글 2': ['club'], '둘 다': ['club'], '글 3': ['talk']}
        self.assertEqual(menus(), want)
        self.assertEqual(self.web.get('/rss.xml?board=club').text.count('<item>'), 2)
        self.assertEqual(sorted(self.web.get('/api/feed').json()['blogs'][0]['boards']), ['club', 'talk'])
        self.pages[URL] = rss(item(6, category='강연'))
        self.collect()
        self.assertEqual(menus()['글 6'], ['talk'])

    def test_keywords_go_to_different_menus(self):
        self.pages[URL] = rss(item(1, '북토크 후기'), item(2, '독서모임 기록'), item(3, '북토크와 독서모임'), item(4, '여행'))
        self.assertEqual(self.register('keyword', [['북토크', 'talk'], ['독서모임', 'club']]).status_code, 200)
        posts = {p['title']: sorted(p['boards']) for p in self.web.get('/api/feed').json()['posts']}
        self.assertEqual(posts, {'북토크 후기': ['talk'], '독서모임 기록': ['club'], '북토크와 독서모임': ['club', 'talk']})
        self.assertEqual(self.register(terms=[['책', 'nope']], feed=URL).status_code, 400)

    def test_operator_edits_menus(self):
        self.pages[URL] = rss(item(1, category='책'), item(2, category='책'), item(3, category='책'), item(4, category='모임'))
        self.register()
        blog = self.web.get('/api/manage').json()['blogs'][0]['id']
        path = f'/api/manage/{blog}'
        # 피드에서 밀려난 글에도 새 규칙이 적용된다.
        self.pages[URL] = rss(item(4, category='모임'))
        found = self.web.post(path + '/preview', json={}).json()
        self.assertEqual((found['terms'], len(found['posts'])), ([['책', '']], 4))

        def save(*terms):
            res = self.web.post(path, json=dict(mode='category', terms=list(terms)))
            self.assertEqual(res.status_code, 200)
            return {p['title']: p['boards'] for p in self.web.get('/api/feed').json()['posts']}
        self.assertEqual(save(['모임', 'club']), {'글 4': ['club']})
        self.assertEqual(self.web.get('/rss.xml').text.count('<item>'), 1)
        self.assertEqual(save(['책', 'talk']), {'글 1': ['talk'], '글 2': ['talk'], '글 3': ['talk']})
        self.collect()
        self.assertEqual(len(self.titles()), 3)
        self.assertEqual(save(['없는 분류', '']), {})
        self.assertEqual(self.web.get('/api/manage').json()['blogs'][0]['total'], 0)

    def test_only_this_pc_can_edit(self):
        self.register()
        outside = [(client(self.web.app, '203.0.113.5'), '', {}), (self.web, '', {'X-Forwarded-For': '203.0.113.5'}),
                   (self.web, 'http://bookmark.example', {})]
        for web, base, headers in outside:
            self.assertEqual(web.get(base + '/api/manage', headers=headers).status_code, 403)
            self.assertEqual(web.post(base + '/api/manage/1', json=dict(mode='all', terms=[]), headers=headers).status_code, 403)
        self.assertEqual(self.web.post('/api/manage/999', json=dict(mode='all', terms=[])).status_code, 404)

    def test_web_app_files(self):
        res = self.web.get('/sw.js')
        self.assertIn('javascript', res.headers['content-type'])
        for icon in json.loads(self.web.get('/static/manifest.webmanifest').text)['icons']:
            self.assertEqual(self.web.get(icon['src']).status_code, 200)

    def test_operator_login(self):
        self.register()
        secret = 'correct-horse-battery'
        with patch.dict(os.environ, ADMIN_PASSWORD=secret, BEHIND_PROXY='1', CLIENT_IP_HEADER='X-Real-IP'):
            web = client()
            https = 'https://bookmark.example'
            login = lambda value, ip='203.0.113.5': web.post(https + '/api/login', json={'password': value}, headers={'X-Real-IP': ip})
            self.assertEqual(web.get(https + '/api/manage').status_code, 401)
            self.assertEqual(web.post(https + '/api/manage/1', json=dict(mode='all', terms=[])).status_code, 401)
            self.assertEqual(login('틀린 비밀번호').status_code, 400)
            res = login(secret)
            self.assertEqual(res.status_code, 204)
            for flag in ('Secure', 'HttpOnly', 'SameSite=Strict'):
                self.assertIn(flag, res.headers['Set-Cookie'])
            self.assertTrue(web.get(https + '/api/manage').json()['session'])
            web.post(https + '/api/logout', json={})
            self.assertEqual(web.get(https + '/api/manage').status_code, 401)
            for _ in range(10):
                login('틀림', '198.51.100.7')
            self.assertIn('15분', login(secret, '198.51.100.7').json()['error'])
            self.assertEqual(login(secret, '198.51.100.8').status_code, 204)

    def test_short_password_and_no_password(self):
        self.assertEqual(self.web.post('/api/login', json={'password': 'x'}).status_code, 404)
        with patch.dict(os.environ, ADMIN_PASSWORD='short'), self.assertRaises(SystemExit):
            create_app()

    def test_register_only_book_posts(self):
        seen = self.web.post('/api/preview', json={'url': 'https://book.tistory.com'}).json()
        self.assertEqual((seen['name'], len(seen['posts'])), ('책방', 4))
        self.assertEqual(self.register().json()['status'], 'public')
        self.assertEqual(self.titles(), {'글 0', '글 1', '글 2'})
        with store.connect() as db:
            stored = {r['title'] for r in db.execute('SELECT title FROM posts')}
        self.assertNotIn('여행 사진', stored)

    def test_duplicate_is_refused(self):
        self.register()
        other = 'https://book.tistory.com/category/rss'
        self.pages[other] = self.pages[URL]
        self.assertIn('이미 등록된', self.register(feed=other).json()['error'])
        self.assertEqual(self.web.post('/api/preview', json={'url': URL}).status_code, 400)

    def test_few_posts_wait_for_approval(self):
        self.assertEqual(self.register(terms=['여행']).json()['status'], 'pending')
        self.assertEqual(self.titles(), set())
        admin.run('approve', '1')
        self.assertEqual(self.titles(), {'여행 사진'})

    def test_new_and_undated_posts(self):
        self.pages[URL] = rss(*[item(n) for n in range(3)], item(4, date=''))
        self.register('all', [])
        self.assertNotIn('글 4', self.titles())
        self.pages[URL] = rss(item(5, date=''), item(4, date=''))
        self.collect()
        posts = self.web.get('/api/feed').json()['posts']
        self.assertEqual(posts[0]['title'], '글 5')
        self.assertLess(time.time() - posts[0]['published'], 60)
        self.assertNotIn('글 4', self.titles())

    def test_failure_backs_off_and_recovers(self):
        self.register()
        pages, self.pages = self.pages, {}
        waits = []
        for _ in range(3):
            self.collect()
            with store.connect() as db:
                blog = db.execute('SELECT * FROM blogs').fetchone()
            waits.append(blog['next_check'] - time.time())
        self.assertEqual(blog['fails'], 3)
        self.assertTrue(3000 < waits[0] < waits[1] < waits[2])
        self.assertEqual(len(self.titles()), 3)
        self.pages = pages
        self.collect()
        with store.connect() as db:
            self.assertEqual(db.execute('SELECT fails FROM blogs').fetchone()['fails'], 0)

    def test_hide_and_block(self):
        self.register()
        admin.run('hide', 'https://book.tistory.com/1')
        self.collect()
        self.assertNotIn('글 1', self.titles())
        admin.run('block', '1')
        self.assertEqual(self.titles(), set())
        self.assertIn('수집하지 않는', self.register().json()['error'])

    def test_rss_links_to_original(self):
        self.register()
        res = self.web.get('/rss.xml')
        root = feeds.ET.fromstring(res.content)
        self.assertEqual({e.text for e in root.findall('./channel/item/link')},
                         {f'https://book.tistory.com/{n}' for n in range(3)})
        self.assertEqual(root.findtext('./channel/title'), 'BookMark')
        self.assertEqual(self.web.get('/rss.xml', headers={'If-None-Match': res.headers['ETag']}).status_code, 304)

    def test_clicks(self):
        self.register()
        browser = {'User-Agent': 'Mozilla/5.0 Firefox/140'}
        for agent, link in [(browser, 'https://book.tistory.com/1'), (browser, 'https://none.kr/'),
                            ({'User-Agent': 'Googlebot'}, 'https://book.tistory.com/1')]:
            self.assertEqual(self.web.post('/api/click', json={'link': link}, headers=agent).status_code, 204)
        with store.connect() as db:
            self.assertEqual([(r['post'], r['count']) for r in db.execute('SELECT post,count FROM clicks')], [('book.tistory.com/1', 1)])

    def test_app_is_fastapi(self):
        self.assertIsInstance(create_app(), FastAPI)

    def test_security_headers(self):
        for path in ('/', '/api/feed', '/static/app.js'):
            res = self.web.get(path)
            with self.subTest(path):
                self.assertEqual(res.headers['Cache-Control'], 'no-cache', path)
                self.assertEqual(res.headers['X-Content-Type-Options'], 'nosniff', path)
                self.assertEqual(res.headers['X-Frame-Options'], 'DENY', path)
                self.assertEqual(res.headers['Referrer-Policy'], 'strict-origin-when-cross-origin', path)
                self.assertIn("default-src 'self'", res.headers['Content-Security-Policy'], path)

    def test_large_body_is_refused(self):
        res = self.web.post('/api/click', json={'link': 'x' * 20000})
        self.assertEqual((res.status_code, res.json()), (413, {'error': '요청을 처리하지 못했어요.'}))

    def test_api_errors_are_json(self):
        error = {'error': '요청을 처리하지 못했어요.'}
        for res, code in [(self.web.get('/api/none'), 404), (self.web.get('/api/click'), 405),
                          (self.web.post('/api/preview', content='{', headers={'Content-Type': 'application/json'}), 400)]:
            self.assertEqual((res.status_code, res.json()), (code, error))

    def test_rss_address_behind_proxy(self):
        with patch.dict(os.environ, BEHIND_PROXY='1', PUBLIC_URL=''):
            res = client().get('/rss.xml', headers={
                'X-Forwarded-Proto': 'https', 'X-Forwarded-Host': 'books.example'})
        self.assertEqual(feeds.ET.fromstring(res.content).findtext('./channel/link'), 'https://books.example/')

    def test_operator_login_expires(self):
        secret = 'correct-horse-battery'
        with patch.dict(os.environ, ADMIN_PASSWORD=secret, BEHIND_PROXY='1'):
            web = client()
        https = 'https://bookmark.example'
        start = time.time()
        with patch('time.time', lambda: start):
            web.post(https + '/api/login', json={'password': secret})
        for hours, code in [(11, 200), (13, 401)]:
            with patch('time.time', lambda: start + hours * 3600):
                self.assertEqual(web.get(https + '/api/manage').status_code, code, hours)

    def test_head_requests(self):
        for path in ('/', '/sw.js', '/rss.xml', '/api/feed'):
            self.assertEqual(self.web.head(path).status_code, 200, path)

    def test_limit_counts_each_visitor_behind_proxy(self):
        with patch.dict(os.environ, BEHIND_PROXY='1'):
            web = client()
        preview = lambda ip: web.post('/api/preview', json={'url': URL}, headers={'X-Forwarded-For': ip}).status_code
        self.assertEqual([preview('203.0.113.5') for _ in range(21)], [200] * 20 + [400])
        self.assertEqual(preview('203.0.113.6'), 200)

    def test_every_route_is_served_by_fastapi(self):
        routes = {(m, r.path) for r in create_app().routes if isinstance(r, APIRoute) for m in r.methods}
        pages = ('/', '/sw.js', '/api/feed', '/rss.xml', '/api/manage')
        posts = ('/api/preview', '/api/blogs', '/api/login', '/api/logout', '/api/click',
                 '/api/manage/{blog_id:int}/preview', '/api/manage/{blog_id:int}')
        self.assertLessEqual({('GET', p) for p in pages} | {('POST', p) for p in posts}, routes)

    def test_server_keeps_privacy_and_proxy_settings(self):
        with patch.object(uvicorn.Server, 'run', autospec=True) as run, patch.dict(os.environ, PORT='0'):
            web.main()
        server, sockets = run.call_args.args[0], run.call_args.kwargs['sockets']
        self.addCleanup(sockets[0].close)
        self.assertEqual(sockets[0].getsockname()[0], '127.0.0.1')
        # 접속 IP를 로그에 남기지 않고, X-Forwarded 헤더는 BEHIND_PROXY일 때 앱이 직접 처리한다.
        config = server.config
        self.assertEqual((config.access_log, config.proxy_headers, config.server_header), (False, False, False))

    def said(self, *command):
        with patch('builtins.print') as out:
            admin.run(*command)
        return [' '.join(map(str, c.args)) if c.kwargs.get('sep') is None else c.kwargs['sep'].join(map(str, c.args))
                for c in out.call_args_list]

    def test_admin_lists_blogs_and_pending_posts(self):
        self.register(terms=['여행'])
        self.assertTrue(self.said('list')[0].startswith('1 | 확인 대기 | 책방 | https://book.tistory.com | 글 1편 | category | '))
        self.assertIn('   - 여행 사진 https://book.tistory.com/9', self.said('pending'))

    def test_admin_click_report(self):
        now = time.strftime('%a, %d %b %Y 12:00:00 +0000', time.gmtime(time.time() - 86400))
        self.pages[URL] = rss(*[item(n, date=now) for n in range(3)])
        self.register('all', [])
        self.web.post('/api/click', json={'link': 'https://book.tistory.com/1'}, headers={'User-Agent': 'Mozilla/5.0'})
        report = self.said('clicks')
        self.assertEqual(report[0], '1 | 글 1 | 책방')
        self.assertEqual(report[-1], '발견된 글: 1/3편 (33%)')

    def test_admin_block_list_and_unblock(self):
        self.register()
        self.said('block', '1')
        blocked = [line.split(' ', 1)[1] for line in self.said('blocks')]
        self.assertIn('book.tistory.com/rss', blocked)
        for key in blocked:
            self.said('unblock', key)
        self.assertEqual(self.register().status_code, 200)

    def test_admin_refuses_unknown_target(self):
        for command in (('approve', '99'), ('approve', 'abc'), ('block', 'abc'), ('hide', 'https://none.kr/1')):
            with self.assertRaisesRegex(SystemExit, '해당하는 항목', msg=command):
                admin.run(*command)

    def test_managed_list_puts_blog_without_posts_last(self):
        other = 'https://other.tistory.com/rss'
        self.pages[other] = rss(home='https://other.tistory.com')
        self.register()
        self.pages[URL], empty = self.pages[URL], feeds.parse(page(self.pages[other], other))
        store.register(empty, 'all', [])
        self.assertEqual([b['total'] for b in store.managed()], [3, 0])

    def test_same_blog_registered_at_once_is_stored_once(self):
        feed = feeds.parse(page(self.pages[URL]))
        gate = threading.Barrier(6)

        def attempt():
            gate.wait()
            try:
                return store.register(feed, 'all', [])
            except feeds.FeedError:
                return 'refused'
        with ThreadPoolExecutor(6) as pool:
            results = sorted(f.result() for f in [pool.submit(attempt) for _ in range(6)])
        self.assertEqual(results, ['public'] + ['refused'] * 5)

    def test_data_is_stored_in_postgres_with_rls(self):
        url = os.getenv('TEST_DATABASE_URL') or 'postgresql://postgres:test@127.0.0.1:54399/postgres'
        with patch.dict(os.environ, DATABASE_URL=url):
            store.init()
        with psycopg.connect(url) as db:
            secured = dict(db.execute("SELECT relname,relrowsecurity FROM pg_class WHERE relkind='r' "
                                      "AND relnamespace=current_schema()::regnamespace").fetchall())
        self.assertEqual(secured, dict.fromkeys(['blogs', 'blog_keys', 'posts', 'clicks', 'blocks', 'hits', 'shelf', 'feedback', 'logins', 'saved'], True))

    def test_missing_database_address_is_explained(self):
        with patch.dict(os.environ, DATABASE_URL=''), patch.object(store, 'ENV_FILE', Path('no-such-file'), create=True):
            with self.assertRaisesRegex(SystemExit, 'DATABASE_URL'):
                store.init()

    def test_database_address_can_come_from_env_file(self):
        with tempfile.TemporaryDirectory() as folder:
            env_file = Path(folder) / '.env'
            env_file.write_text(f'# 접속 주소\nDATABASE_URL="{os.environ["DATABASE_URL"]}"\n', encoding='utf-8-sig')
            with patch.dict(os.environ, DATABASE_URL=''), patch.object(store, 'ENV_FILE', env_file):
                self.assertEqual(self.register().status_code, 200)

    def test_database_connection_is_reused(self):
        def session():
            with store.connect() as db:
                return db.execute('SELECT pg_backend_pid() AS pid').fetchone()['pid']
        self.assertLessEqual(len({session() for _ in range(20)}), 5)

    def test_vercel_finds_the_app(self):
        sys.modules.pop('app', None)
        self.assertIsInstance(importlib.import_module('app').app, FastAPI)

    def test_scheduled_call_collects_new_posts(self):
        self.register()
        self.pages[URL] = rss(item(7, category='책'))
        with store.connect() as db:
            db.execute('UPDATE blogs SET next_check=0')
        with patch.dict(os.environ, CRON_SECRET='s' * 32):
            res = self.web.get('/api/collect', headers={'Authorization': 'Bearer ' + 's' * 32})
        self.assertEqual(res.status_code, 204)
        self.assertIn('글 7', self.titles())

    def test_collect_needs_the_secret(self):
        with patch.object(collector, 'collect') as collect:
            for secret, sent in [('', 'Bearer '), ('s' * 32, ''), ('s' * 32, 'Bearer wrong')]:
                with patch.dict(os.environ, CRON_SECRET=secret):
                    res = self.web.get('/api/collect', headers={'Authorization': sent})
                self.assertEqual(res.status_code, 401, (secret, sent))
        collect.assert_not_called()

    def test_collect_stops_before_time_runs_out(self):
        other = 'https://other.tistory.com/rss'
        self.pages[other] = rss(home='https://other.tistory.com')
        self.register()
        store.register(feeds.parse(page(self.pages[other], other)), 'all', [])
        with store.connect() as db:
            db.execute('UPDATE blogs SET next_check=0')
        clock = iter([0, 0, 100])
        with patch.object(collector.time, 'monotonic', lambda: next(clock)):
            collector.collect(seconds=50)
        self.assertEqual(len(store.due()), 1)

    def test_limit_is_shared_between_instances(self):
        first, second = client(), client()
        preview = lambda web: web.post('/api/preview', json={'url': URL}).status_code
        self.assertEqual([preview(first) for _ in range(20)], [200] * 20)
        self.assertEqual(preview(second), 400)
        with store.connect() as db:
            stored = str(db.execute('SELECT * FROM hits').fetchall())
        self.assertNotIn('127.0.0.1', stored)

    def test_login_works_on_every_instance(self):
        https = 'https://bookmark.example'
        env = dict(ADMIN_PASSWORD='correct-horse-battery', BEHIND_PROXY='1', SESSION_SECRET='k' * 32)
        with patch.dict(os.environ, env):
            first, second = client(), client()
            first.post(https + '/api/login', json={'password': env['ADMIN_PASSWORD']})
        second.cookies.update(first.cookies)
        self.assertEqual(second.get(https + '/api/manage').status_code, 200)
        # 비밀번호를 바꾸면 모두 로그아웃된다.
        with patch.dict(os.environ, {**env, 'ADMIN_PASSWORD': 'another-long-password'}):
            changed = client()
        changed.cookies.update(first.cookies)
        self.assertEqual(changed.get(https + '/api/manage').status_code, 401)

    def test_vercel_login_needs_a_shared_secret(self):
        with patch.dict(os.environ, VERCEL='1', ADMIN_PASSWORD='correct-horse-battery', SESSION_SECRET=''):
            with self.assertRaisesRegex(SystemExit, 'SESSION_SECRET'):
                create_app()

    def test_vercel_is_treated_as_behind_https_proxy(self):
        with patch.dict(os.environ, VERCEL='1', BEHIND_PROXY='', ADMIN_PASSWORD='correct-horse-battery',
                        SESSION_SECRET='k' * 32):
            web = client()
            # 내 PC에서 접속한 것처럼 보여도 로그인 없이는 운영자 기능을 열지 않는다.
            self.assertEqual(web.get('/api/manage').status_code, 401)
            res = web.post('/api/login', json={'password': 'correct-horse-battery'})
            self.assertIn('Secure', res.headers['Set-Cookie'])
            rss_text = web.get('/rss.xml', headers={'X-Forwarded-Proto': 'https', 'X-Forwarded-Host': 'books.example'})
        self.assertNotIn('http://localhost', rss_text.text)

    def test_vercel_keeps_no_idle_database_connections(self):
        store.close()
        with patch.dict(os.environ, VERCEL='1'):
            self.assertEqual(store.pool().min_size, 0)

    def test_vercel_settings(self):
        config = json.loads((Path(__file__).parent / 'vercel.json').read_text(encoding='utf-8'))
        self.assertEqual(config['regions'], ['icn1'])
        self.assertEqual(config['functions']['app.py']['maxDuration'], 300)
        job = config['schedules']['collect']
        self.assertEqual((job['schedule'], job['path'], job['requestMethod']), ('*/15 * * * *', '/api/collect', 'GET'))
        ignored = (Path(__file__).parent / '.vercelignore').read_text(encoding='utf-8').split()
        self.assertLessEqual({'.env', '.venv', 'data'}, set(ignored))

    def test_vercel_is_told_this_is_fastapi(self):
        # 프로젝트 설정이 Other여도 app.py를 앱으로 인식해야 한다.
        config = json.loads((Path(__file__).parent / 'vercel.json').read_text(encoding='utf-8'))
        self.assertEqual(config.get('framework'), 'fastapi')

    def test_operator_approves_pending_blog(self):
        self.register(terms=['여행'])
        self.assertEqual(self.titles(), set())
        self.assertEqual(self.web.post('/api/manage/1/approve', json={}).status_code, 204)
        self.assertEqual(self.titles(), {'여행 사진'})

    def test_approval_is_only_for_the_operator(self):
        self.register(terms=['여행'])
        outsider = client(self.web.app, '203.0.113.5')
        self.assertEqual(outsider.post('/api/manage/1/approve', json={}).status_code, 403)
        # 다른 사이트의 양식으로 몰래 보내는 요청(JSON이 아님)도 거부한다.
        self.assertEqual(self.web.post('/api/manage/1/approve', data={'a': 'b'}).status_code, 400)
        self.assertEqual(self.web.post('/api/manage/99/approve', json={}).status_code, 404)
        self.assertEqual(self.titles(), set())

    def test_operator_sees_posts_waiting_for_approval(self):
        self.register(terms=['여행'])
        blog = self.web.get('/api/manage').json()['blogs'][0]
        self.assertEqual(blog['waiting'], [{'title': '여행 사진', 'link': 'https://book.tistory.com/9'}])

    def test_start_script_does_not_use_deleted_prototype(self):
        self.assertNotIn('Codex', (Path(__file__).parent / 'start.cmd').read_text(encoding='utf-8'))

    def test_privacy_notice_and_removal_contact(self):
        html = self.web.get('/').text
        self.assertIn('data-pop="privacy"', html)
        notice = html.split('<template id="privacy">')[1].split('</template>')[0]
        for words in ('href="mailto:espa98@gmail.com"', '수집 제외', 'IP 주소', '본인 확인'):
            self.assertIn(words, notice)

    def test_scheduled_call_removes_expired_visitor_records(self):
        self.web.post('/api/preview', json={'url': URL})
        later = time.time() + 2 * 86400
        with patch.dict(os.environ, CRON_SECRET='s' * 32), patch('time.time', lambda: later):
            self.web.get('/api/collect', headers={'Authorization': 'Bearer ' + 's' * 32})
        with store.connect() as db:
            self.assertEqual(db.execute('SELECT count(*) AS n FROM hits').fetchone()['n'], 0)

    def test_about_page_has_the_same_logo_as_home(self):
        brand = lambda path: self.web.get(path).text.split('<a class="brand" href="/">')[1].split('</a>')[0]
        self.assertIn('<svg', brand('/about'))
        self.assertEqual(brand('/about'), brand('/'))

    def test_about_menu_moves_to_its_own_page(self):
        home = self.web.get('/').text
        self.assertIn('<a href="/about">소개</a>', home)
        self.assertNotIn('<template id="about">', home)
        res = self.web.get('/about')
        self.assertEqual((res.status_code, self.web.head('/about').status_code), (200, 200))
        for words in ('<title>BookMark 소개', 'BookMark를 만든 이유', '이렇게 동작해요', '메뉴', '블로그 등록하기',
                      '글쓴이와의 약속', 'href="mailto:espa98@gmail.com"', 'href="/"'):
            self.assertIn(words, res.text)

    def test_bad_requests(self):
        self.assertEqual(self.web.post('/api/blogs', content='{}', headers={'Content-Type': 'text/plain'}).status_code, 400)
        self.assertEqual(self.web.post('/api/preview', json=['x']).status_code, 400)
        self.assertEqual(self.register('category', []).status_code, 400)
        self.assertEqual(self.web.post('/api/blogs', json=dict(feed=URL, mode='all', terms=[])).status_code, 400)
        self.assertEqual([self.register('all', [], 'https://none.kr').status_code for _ in range(6)], [400] * 6)
        self.assertIn('하루에', self.register().json()['error'])


if __name__ == '__main__':
    unittest.main()
