"""로그인해야 열리는 화면과 사용자마다 다른 내 서재."""
import os
import shutil
import unittest
from unittest.mock import patch

import admin
import collector
import store
import test_bookmark as base
import test_login as login
from test_bookmark import URL, client, item, rss
from test_login import BASE


class ShelfTests(unittest.TestCase):
    temporary_database = base.SiteTests.temporary_database
    fail_404 = staticmethod(base.SiteTests.fail_404)
    setUp = login.LoginTests.setUp
    start = login.LoginTests.start
    login = login.LoginTests.login

    def test_list_needs_login(self):
        self.assertEqual(self.web.get(BASE + '/api/feed').status_code, 401)
        self.login()
        self.assertEqual(self.web.get(BASE + '/api/feed').status_code, 200)

    def test_main_page_shows_login_first(self):
        page = self.web.get(BASE + '/').text
        for provider in ('google', 'kakao', 'naver'):
            self.assertIn(f'href="/login/{provider}"', page)
        self.assertNotIn('id="list"', page)
        self.login()
        self.assertIn('id="list"', self.web.get(BASE + '/').text)

    def test_registering_needs_login(self):
        self.assertEqual(self.web.post(BASE + '/api/preview', json={'url': URL}).status_code, 401)
        self.assertEqual(self.register().status_code, 401)
        self.login()
        self.assertEqual(self.register().status_code, 200)

    def register(self, web=None):
        return (web or self.web).post(BASE + '/api/blogs', json=dict(feed=URL, mode='category', terms=['책'], owner=True))

    def shelf(self, web=None):
        return (web or self.web).get(BASE + '/api/shelf').json()

    def another(self, number='2002'):
        web = client(self.web.app, '203.0.113.9')
        self.login(number=number, web=web)
        return web

    def test_registered_blog_is_on_my_shelf_only(self):
        self.login()
        self.register()
        mine = self.shelf()
        self.assertEqual(([b['name'] for b in mine['blogs']], len(mine['posts'])), (['책방'], 4))
        self.assertEqual(self.shelf(self.another()), {'posts': [], 'blogs': []})

    def test_blog_with_three_posts_stays_on_my_shelf(self):
        self.login()
        self.pages[URL] = rss(*[item(n, category='책') for n in range(3)])
        self.assertEqual(self.register().json()['status'], 'pending')
        self.assertEqual(len(self.shelf()['posts']), 3)
        self.assertEqual(self.another().get(BASE + '/api/feed').json(), {'posts': [], 'blogs': []})

    def collect(self):
        with store.connect() as db:
            db.execute('UPDATE blogs SET next_check=0')
        collector.collect()

    def test_small_blog_opens_to_everyone_at_the_fourth_post(self):
        self.login()
        self.pages[URL] = rss(*[item(n, category='책') for n in range(3)])
        self.register()
        self.pages[URL] = rss(item(3, category='책'))
        self.collect()
        self.assertEqual(len(self.another().get(BASE + '/api/feed').json()['posts']), 4)

    def test_blog_nobody_registered_is_never_opened_by_itself(self):
        self.login()
        self.register()
        # 예전 자료에서 옮겨 온 블로그는 등록한 사람도 주인도 없다.
        with store.connect() as db:
            db.execute("UPDATE blogs SET status='pending', registrant='', owner=''")
        self.collect()
        self.assertEqual(self.another().get(BASE + '/api/feed').json()['posts'], [])

    def test_small_blog_opens_when_new_menu_rules_bring_enough_posts(self):
        self.login()
        self.register()
        with store.connect() as db:
            db.execute("UPDATE blogs SET status='pending', owner='google:1001'")
        blog = self.shelf()['blogs'][0]['id']
        res = self.web.post(f'{BASE}/api/my/{blog}', json=dict(mode='all', terms=[]))
        self.assertEqual(res.status_code, 200)
        self.assertEqual(len(self.another().get(BASE + '/api/feed').json()['blogs']), 1)

    def test_screens_explain_the_new_rule(self):
        static = store.ENV_FILE.parent / 'static'
        script, about = (static / 'app.js').read_text(encoding='utf-8'), (static / 'about.html').read_text(encoding='utf-8')
        for text in (script, about):
            self.assertNotIn('운영자가 확인한 뒤', text)
            self.assertNotIn('확인 대기', text)
            self.assertIn('내 서재에만 보여요', text)
        self.assertIn('n < 4', script)

    def test_reader_keeps_a_blog_from_the_collection(self):
        self.login()
        self.register()
        other = self.another()
        blog = other.get(BASE + '/api/feed').json()['blogs'][0]['id']
        self.assertEqual(other.post(f'{BASE}/api/shelf/{blog}', json={}).status_code, 204)
        self.assertEqual([b['name'] for b in self.shelf(other)['blogs']], ['책방'])
        self.assertEqual(other.post(f'{BASE}/api/shelf/999', json={}).status_code, 404)

    def test_reader_removes_a_blog_from_own_shelf_only(self):
        self.login()
        self.register()
        other = self.another()
        blog = self.shelf()['blogs'][0]['id']
        other.post(f'{BASE}/api/shelf/{blog}', json={})
        self.assertEqual(other.post(f'{BASE}/api/shelf/{blog}/delete', json={}).status_code, 204)
        self.assertEqual((self.shelf(other)['blogs'], len(self.shelf()['blogs'])), ([], 1))
        self.assertEqual(len(self.web.get(BASE + '/api/feed').json()['blogs']), 1)

    def add(self, web=None):
        return (web or self.web).post(BASE + '/api/shelf', json={'url': URL})

    def test_unregistered_blog_added_by_address_stays_on_my_shelf(self):
        self.login()
        res = self.add()
        self.assertEqual((res.status_code, res.json()), (200, {'name': '책방'}))
        self.assertEqual(len(self.shelf()['posts']), 5)
        other = self.another()
        self.assertEqual(other.get(BASE + '/api/feed').json(), {'posts': [], 'blogs': []})
        self.assertNotIn('<item>', other.get(BASE + '/rss.xml').text)
        self.assertEqual(self.shelf(other)['blogs'], [])

    def test_private_blog_cannot_be_taken_by_number(self):
        self.login()
        self.add()
        blog = self.shelf()['blogs'][0]['id']
        other = self.another()
        self.assertEqual(other.post(f'{BASE}/api/shelf/{blog}', json={}).status_code, 404)
        self.assertEqual(self.shelf(other)['blogs'], [])

    def test_writer_can_still_register_a_blog_someone_added(self):
        self.login()
        self.add()
        writer = self.another()
        self.assertEqual(writer.post(BASE + '/api/preview', json={'url': URL}).status_code, 200)
        self.assertEqual(self.register(writer).json()['status'], 'public')
        self.assertEqual(len(writer.get(BASE + '/api/feed').json()['posts']), 4)
        self.assertEqual(([len(self.shelf()['blogs']), len(self.shelf(writer)['blogs'])]), [1, 1])

    def stored(self):
        with store.connect() as db:
            return db.execute('SELECT count(*) AS n FROM blogs').fetchone()['n']

    def test_unregistered_blog_nobody_keeps_is_deleted(self):
        self.login()
        self.add()
        other = self.another()
        self.add(other)
        blog = self.shelf()['blogs'][0]['id']
        self.web.post(f'{BASE}/api/shelf/{blog}/delete', json={})
        self.assertEqual(self.stored(), 1)
        other.post(f'{BASE}/api/shelf/{blog}/delete', json={})
        self.assertEqual(self.stored(), 0)
    def test_private_blog_cannot_be_claimed(self):
        self.login()
        self.add()
        res = self.web.post(BASE + '/api/my/claim', json={'url': URL})
        self.assertIn('먼저 블로그를 등록', res.json().get('error', ''))

    def test_operator_can_tell_private_blogs_apart(self):
        self.login()
        self.add()
        with patch('builtins.print') as out:
            admin.run('list')
        self.assertEqual(out.call_args_list[0].args[1], '서재 전용')
    def test_each_user_gets_a_different_id_without_the_member_number(self):
        self.login()
        mine = self.web.get(BASE + '/api/me').json()['id']
        theirs = self.another().get(BASE + '/api/me').json()['id']
        self.assertNotEqual(mine, theirs)
        self.assertNotIn('1001', mine)

    def fill(self, count, who='google:1001'):
        """서재에 블로그를 count곳 담아 둔다."""
        with store.connect() as db:
            db.execute("WITH made AS (INSERT INTO blogs(feed,home,name,status,mode,terms,checked,next_check) "
                       "SELECT 'f','h','n','public','all','[]',0,0 FROM generate_series(1,%s) RETURNING id) "
                       'INSERT INTO shelf SELECT %s::text,id FROM made', (count, who))

    def test_address_cannot_be_added_past_200_blogs(self):
        self.login()
        self.fill(200)
        res = self.add()
        self.assertEqual(res.status_code, 400)
        self.assertIn('200곳', res.json()['error'])
        self.assertEqual(self.stored(), 200)

    def test_blog_already_on_a_full_shelf_can_be_added_again(self):
        self.login()
        self.fill(199)
        self.add()
        self.assertEqual(self.add().status_code, 200)

    def test_collection_blog_cannot_be_kept_on_a_full_shelf(self):
        self.login()
        self.register()
        blog = self.shelf()['blogs'][0]['id']
        other = self.another()
        self.fill(200, 'google:2002')
        self.assertEqual(other.post(f'{BASE}/api/shelf/{blog}', json={}).status_code, 400)

    def test_blog_cannot_be_registered_with_a_full_shelf(self):
        self.login()
        self.fill(200)
        self.assertEqual(self.register().status_code, 400)
        self.assertEqual(self.stored(), 200)

    def test_shelf_limit_can_be_raised(self):
        self.login()
        self.fill(200)
        with patch.dict(os.environ, SHELF_LIMIT='2000'):
            self.assertEqual(self.add().status_code, 200)

    def test_advertising_blogs_are_warned_about_where_blogs_are_brought_in(self):
        warning = '광고성 블로그는 운영자가 상의 없이 삭제해요.'
        page = (store.ENV_FILE.parent / 'static' / 'index.html').read_text(encoding='utf-8')
        for name in ('add', 'shelf-add'):
            window = page.split(f'<template id="{name}">')[1].split('</template>')[0]
            self.assertIn(warning, window, name)
        self.assertIn(warning, (store.ENV_FILE.parent / 'static' / 'about.html').read_text(encoding='utf-8'))


@unittest.skipUnless(shutil.which('node'), 'Node.js가 있어야 화면 코드를 시험합니다.')
class ShelfScreenTests(unittest.TestCase):
    browse = base.ScreenTests.browse

    def test_collection_blog_has_no_edit_button_for_readers(self):
        html = self.browse("""
console.log(JSON.stringify(page.blogRow({id: 3, name: '책방', home: 'https://a.kr', total: 1, boards: []})))
""")
        self.assertNotIn('data-edit', html)

    # 로그인한 상태의 화면을 만든다. 전체 모음과 내 서재에 서로 다른 블로그가 있다.
    SIGNED_IN = """
const list = {}
const find = page.document.querySelector
const tools = {scrollIntoView() {}}
page.document.querySelector = s => s === '.tools' ? tools : s === '#list' ? list : s === '#query' ? {value: ''} : find(s)
page.URLSearchParams = URLSearchParams
const row = (id, name) => ({id, name, home: 'https://a.kr', total: 1, boards: []})
const post = title => ({title, name: '책방', summary: '', link: 'https://a.kr/' + title, published: 1, boards: []})
const answers = {
  '/api/feed': {posts: [post('모두의글')], blogs: [row(1, '담은곳'), row(2, '안담은곳')]},
  '/api/shelf': {posts: [post('내글')], blogs: [row(1, '담은곳')]},
  '/api/me': {user: 'google', id: 'u1', providers: ['google'], blogs: []}
}
page.fetch = async (url, options) => {
  if (options && options.method === 'POST') sent.push([url, options.body])
  return {ok: url !== '/api/manage', status: url === '/api/manage' ? 403 : 200, json: async () => answers[url] || {}}
}
page.document.querySelectorAll = () => []
const press = dataset => handlers.click({target: {closest: s => s === 'button' ? {dataset, classList: {contains: () => false}} : null}})
"""

    def test_my_shelf_shows_first_and_can_switch_to_the_collection(self):
        mine, every = self.browse(self.SIGNED_IN + """
page.refresh().then(() => {
  const mine = list.innerHTML
  press({scope: 'all'})
  console.log(JSON.stringify([mine, list.innerHTML]))
})
""")
        self.assertEqual(('내글' in mine, '모두의글' in mine), (True, False))
        self.assertEqual(('내글' in every, '모두의글' in every), (False, True))

    def test_collection_rows_can_be_kept_or_dropped(self):
        html, posted = self.browse(self.SIGNED_IN + """
page.refresh().then(() => {
  press({scope: 'all'}); press({tab: 'blogs'})
  const html = list.innerHTML
  press({keep: '2'}); press({drop: '1'})
  setTimeout(() => console.log(JSON.stringify([html, sent])), 50)
})
""")
        self.assertIn('data-keep="2"', html)
        self.assertIn('data-drop="1"', html)
        self.assertNotIn('data-keep="1"', html)
        self.assertEqual(posted, [['/api/shelf/2', '{}'], ['/api/shelf/1/delete', '{}']])

    def test_add_by_address_window(self):
        posted = self.browse(self.SIGNED_IN + """
const form = {url: {value: 'a.kr'}, isConnected: true, querySelector: () => ({textContent: ''})}
const outer = page.document.querySelector
const dialog = {open: true, close() {}}
page.document.querySelector = s => s === '#shelf-form' ? form : outer(s)
page.refresh().then(() => {
  press({pop: 'shelf-add'})
  form.onsubmit({preventDefault() {}})
  setTimeout(() => console.log(JSON.stringify(sent)), 50)
})
""")
        self.assertEqual(posted, [['/api/shelf', '{"url":"a.kr"}']])

    def test_saved_posts_are_kept_per_user(self):
        first, second = self.browse(self.SIGNED_IN + """
page.localStorage['bookmarkSaved:u1'] = JSON.stringify({x: post('내가저장')})
page.localStorage['bookmarkSaved:u2'] = JSON.stringify({y: post('남이저장')})
page.refresh().then(async () => {
  press({tab: 'saved'})
  const first = list.innerHTML
  answers['/api/me'] = {...answers['/api/me'], id: 'u2'}
  await page.refresh()
  console.log(JSON.stringify([first, list.innerHTML]))
})
""")
        self.assertEqual(('내가저장' in first, '남이저장' in first), (True, False))
        self.assertEqual(('내가저장' in second, '남이저장' in second), (False, True))

    def test_logout_returns_to_the_login_page(self):
        reloads = self.browse(self.SIGNED_IN + """
let reloads = 0
page.location.reload = () => reloads++
press({})
handlers.click({target: {closest: s => s === 'button' ? {id: 'user-logout', dataset: {}, classList: {contains: () => false}} : null}})
setTimeout(() => console.log(JSON.stringify(reloads)), 50)
""")
        self.assertEqual(reloads, 1)

    def test_expired_login_returns_to_the_login_page(self):
        reloads = self.browse(self.SIGNED_IN + """
let reloads = 0
page.location.reload = () => reloads++
page.fetch = async () => ({ok: false, status: 401, json: async () => ({})})
page.refresh().then(() => console.log(JSON.stringify(reloads)))
""")
        self.assertEqual(reloads, 1)


class UpgradeTests(unittest.TestCase):
    temporary_database = base.SiteTests.temporary_database

    def test_existing_database_accepts_private_blogs(self):
        with patch.dict(os.environ, DATABASE_URL=self.temporary_database()):
            store.init()
            with store.connect() as db:
                db.execute('ALTER TABLE blogs DROP CONSTRAINT blogs_status_check')
                db.execute("ALTER TABLE blogs ADD CONSTRAINT blogs_status_check CHECK(status IN ('public','pending'))")
            store.init()
            with store.connect() as db:
                db.execute("INSERT INTO blogs(feed,home,name,status,mode,terms,checked,next_check) "
                           "VALUES('a','a','a','private','all','[]',0,0)")


if __name__ == '__main__':
    unittest.main()
