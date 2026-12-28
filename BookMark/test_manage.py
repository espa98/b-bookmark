"""운영자의 블로그 내리기와 사용자 관리."""
import os
import shutil
import unittest
from unittest.mock import patch

import admin
import collector
import store
import test_bookmark as base
import test_login as login
import test_shelf as base_shelf
from test_bookmark import URL, client, item, rss
from test_login import BASE

PASSWORD = 'correct-horse-battery'


class ManageTests(unittest.TestCase):
    temporary_database = base.SiteTests.temporary_database
    fail_404 = staticmethod(base.SiteTests.fail_404)
    start = login.LoginTests.start
    login = login.LoginTests.login
    register = base_shelf.ShelfTests.register
    shelf = base_shelf.ShelfTests.shelf
    another = base_shelf.ShelfTests.another
    add = base_shelf.ShelfTests.add
    fill = base_shelf.ShelfTests.fill
    collect = base_shelf.ShelfTests.collect

    def setUp(self):
        env = patch.dict(os.environ, ADMIN_PASSWORD=PASSWORD)
        env.start()
        self.addCleanup(env.stop)
        login.LoginTests.setUp(self)

    def operator(self):
        web = client(self.web.app, '198.51.100.1')
        self.assertEqual(web.post(BASE + '/api/login', json={'password': PASSWORD}).status_code, 204)
        return web

    def blog(self):
        return self.shelf()['blogs'][0]['id']

    def collection(self):
        return self.another().get(BASE + '/api/feed').json()['blogs']

    def test_operator_takes_a_blog_out_of_the_collection(self):
        self.login()
        self.register()
        res = self.operator().post(f'{BASE}/api/manage/{self.blog()}/hide', json={})
        self.assertEqual(res.status_code, 204)
        self.assertEqual(self.collection(), [])
        self.assertEqual(len(self.shelf()['posts']), 4)

    def test_operator_list_marks_taken_down_blogs(self):
        self.login()
        self.register()
        operator = self.operator()
        operator.post(f'{BASE}/api/manage/{self.blog()}/hide', json={})
        self.assertEqual(operator.get(BASE + '/api/manage').json()['blogs'][0]['held'], 1)

    def test_approving_by_command_clears_the_take_down(self):
        self.login()
        self.register()
        self.operator().post(f'{BASE}/api/manage/{self.blog()}/hide', json={})
        admin.run('approve', str(self.blog()))
        self.assertEqual(self.operator().get(BASE + '/api/manage').json()['blogs'][0]['held'], 0)

    def test_taken_down_blog_does_not_come_back_by_itself(self):
        self.login()
        self.register()
        self.operator().post(f'{BASE}/api/manage/{self.blog()}/hide', json={})
        self.collect()
        self.assertEqual(self.collection(), [])

    def test_operator_brings_a_taken_down_blog_back(self):
        self.login()
        self.register()
        operator, blog = self.operator(), self.blog()
        operator.post(f'{BASE}/api/manage/{blog}/hide', json={})
        self.assertEqual(operator.post(f'{BASE}/api/manage/{blog}/show', json={}).status_code, 204)
        self.assertEqual(len(self.collection()), 1)

    def users(self):
        return self.operator().get(BASE + '/api/manage/users').json()['items']

    def test_operator_sees_how_many_blogs_each_user_keeps(self):
        self.login()
        self.register()
        self.add(self.another())
        rows = sorted(self.users(), key=lambda u: u['blogs'])
        self.assertEqual([(u['provider'], u['shelf'], u['limit'], u['suspended'], u['blogs']) for u in rows],
                         [('google', 1, 200, False, []), ('google', 1, 200, False, ['책방'])])
        self.assertNotIn('1001', str(rows))
        self.assertEqual(self.another().get(BASE + '/api/manage/users').status_code, 401)

    def uid(self, web=None):
        return (web or self.web).get(BASE + '/api/me').json()['id']

    def change(self, **values):
        return self.operator().post(f'{BASE}/api/manage/users/{self.uid()}', json=values)

    def test_suspended_user_cannot_bring_in_blogs(self):
        self.login()
        self.add()
        self.assertEqual(self.change(suspended=True).status_code, 204)
        for res in (self.add(), self.register(), self.web.post(f'{BASE}/api/shelf/{self.blog()}', json={})):
            self.assertIn(res.status_code, (400, 404))
        self.assertIn('정지', self.add().json()['error'])
        self.assertEqual(self.collection(), [])
        self.assertTrue(self.users()[0]['suspended'])
        self.change(suspended=False)
        self.assertEqual(self.add().status_code, 200)

    def test_operator_sets_a_limit_for_one_user(self):
        self.login()
        self.fill(200)
        self.assertEqual(self.change(limit=201).status_code, 204)
        self.assertEqual(self.add().status_code, 200)
        self.assertEqual(self.users()[0]['limit'], 201)
        for wrong in (-1, 'many', True, 100001):
            self.assertEqual(self.change(limit=wrong).status_code, 400, wrong)
        # 비우면 모두에게 정한 한도로 돌아간다.
        self.change(limit=None)
        self.assertEqual(self.users()[0]['limit'], 200)

    def test_linking_another_login_keeps_the_suspension(self):
        self.login()
        self.add()
        self.change(suspended=True)
        store.link('google:1001', 'kakao:5')
        self.assertEqual([(u['provider'], u['suspended']) for u in self.users()], [('kakao', True)])

    def test_leaving_erases_what_the_operator_set_for_me(self):
        self.login()
        self.add()
        self.change(suspended=True)
        self.assertEqual(self.web.post(BASE + '/api/user/leave', json={'confirm': True}).status_code, 204)
        self.assertEqual(self.users(), [])


@unittest.skipUnless(shutil.which('node'), 'Node.js가 있어야 화면 코드를 시험합니다.')
class ManageScreenTests(unittest.TestCase):
    browse = base.ScreenTests.browse

    def test_operator_rows_have_take_down_and_restore_buttons(self):
        public, held, small, visitor = self.browse("""
const blog = {id: 7, name: '책방', home: 'https://a.kr', total: 4, boards: []}
console.log(JSON.stringify([page.blogRow({...blog, status: 'public'}), page.blogRow({...blog, status: 'pending', held: 1}),
  page.blogRow({...blog, status: 'pending', held: 0}), page.blogRow(blog)]))
""")
        self.assertIn('data-hide="7">내리기</button>', public)
        self.assertIn('data-show="7">다시 공개</button>', held)
        self.assertIn('운영자가 내림', held)
        self.assertNotIn('data-hide', held + small + visitor)
        self.assertNotIn('data-show', public + small + visitor)

    # 누른 단추를 흉내 낸다.
    PRESS = """
const press = dataset => handlers.click({target: {closest: s => s === 'button' ? {dataset, classList: {contains: () => false}} : null}})
"""

    def test_privacy_notes_say_what_the_operator_sees(self):
        static = store.ENV_FILE.parent / 'static'
        for name in ('index.html', 'privacy.html'):
            self.assertIn('운영자는 광고성 블로그를 관리하려고', (static / name).read_text(encoding='utf-8'), name)

    def test_take_down_and_restore_buttons_call_the_server(self):
        sent = self.browse(self.PRESS + """
press({hide: '7'}); press({show: '8'})
setTimeout(() => console.log(JSON.stringify(sent)), 50)
""")
        self.assertEqual(sent, [['/api/manage/7/hide', '{}'], ['/api/manage/8/show', '{}']])

    def test_user_list_shows_counts_and_controls_without_running_names(self):
        html = self.browse("""
console.log(JSON.stringify(page.memberList([
  {id: 'abc123', provider: 'google', shelf: 3, limit: 200, suspended: false, blogs: ['<b>책방</b>']},
  {id: 'def456', provider: 'kakao', shelf: 0, limit: 500, suspended: true, blogs: []}])))
""")
        for part in ('구글 abc123', '서재 3 / 200곳', '&lt;b&gt;책방&lt;/b&gt;', 'data-suspend="abc123">이용 정지', 'data-resume="def456">정지 해제',
                     'data-limit="abc123"'):
            self.assertIn(part, html)
        self.assertNotIn('<b>책방', html)

    def test_user_controls_call_the_server(self):
        sent = self.browse(self.PRESS + """
press({suspend: 'abc'}); press({resume: 'def'})
const outer = page.document.querySelector
page.document.querySelector = s => s === '#limit-abc' ? {value: '500'} : s === '#limit-def' ? {value: ''} : outer(s)
press({limit: 'abc'}); press({limit: 'def'})
setTimeout(() => console.log(JSON.stringify(sent)), 50)
""")
        self.assertEqual(sent, [['/api/manage/users/abc', '{"suspended":true}'], ['/api/manage/users/def', '{"suspended":false}'],
                                ['/api/manage/users/abc', '{"limit":500}'], ['/api/manage/users/def', '{"limit":null}']])
