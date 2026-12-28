"""회원 탈퇴."""
import json
import shutil
import unittest
from pathlib import Path

import store
import test_bookmark as base
import test_link
import test_login
from test_bookmark import URL, client
from test_login import BASE


class LeaveTests(unittest.TestCase):
    temporary_database = base.SiteTests.temporary_database
    fail_404 = staticmethod(base.SiteTests.fail_404)
    setUp = test_login.LoginTests.setUp
    login = test_login.LoginTests.login
    me = test_login.LoginTests.me
    another = test_link.LinkTests.another
    register = test_link.LinkTests.register
    shelf = test_link.LinkTests.shelf

    def leave(self, **more):
        return self.web.post(BASE + '/api/user/leave', json=dict(confirm=True, **more))

    def test_leaving_erases_my_data_and_logs_out(self):
        self.login()
        self.register()
        self.web.post(BASE + '/api/feedback', json=dict(kind='bug', body='안 돼요'))
        self.assertEqual(self.leave().status_code, 204)
        self.assertIsNone(self.me()['user'])
        self.login()
        self.assertEqual((self.shelf(), self.web.get(BASE + '/api/feedback').json()['items']), ([], []))

    def test_leaving_needs_an_explicit_confirmation(self):
        self.login()
        self.register()
        self.assertEqual(self.web.post(BASE + '/api/user/leave', json={}).status_code, 400)
        self.assertEqual(self.shelf(), ['책방'])

    def test_connected_logins_are_disconnected(self):
        self.login()
        mine = self.me()['id']
        test_link.LinkTests.connect(self)
        self.web.post(BASE + '/api/link', json={})
        self.leave()
        other = self.another()
        self.assertNotEqual(self.me(other)['id'], mine)
        self.assertEqual(len(self.me(other)['logins']), 1)

    def own_blog(self):
        self.login()
        self.register()
        blog = self.web.get(BASE + '/api/feed').json()['blogs'][0]['id']
        store.own(blog, 'google:1001')

    def test_my_blog_stays_but_no_longer_points_to_me(self):
        self.own_blog()
        self.leave()
        self.login()
        me = self.me()
        self.assertEqual((me['blogs'], me['unverified']), ([], []))
        self.assertEqual([b['name'] for b in self.web.get(BASE + '/api/feed').json()['blogs']], ['책방'])

    def test_my_blog_is_taken_down_when_asked(self):
        self.own_blog()
        self.leave(blogs=True)
        self.login()
        self.assertEqual(self.web.get(BASE + '/api/feed').json()['blogs'], [])

    def test_private_blogs_nobody_else_keeps_are_erased(self):
        self.login()
        self.assertEqual(self.web.post(BASE + '/api/shelf', json={'url': URL}).status_code, 200)
        self.leave()
        with store.connect() as db:
            self.assertEqual(db.execute('SELECT count(*) AS n FROM blogs').fetchone()['n'], 0)


@unittest.skipUnless(shutil.which('node'), 'Node.js가 있어야 화면 코드를 시험합니다.')
class LeaveScreenTests(unittest.TestCase):
    browse = base.ScreenTests.browse
    view = test_link.LinkScreenTests.view
    BLOG = dict(id=7, name='책방', home='https://a.kr', status='public')

    def test_my_window_has_a_leave_button(self):
        self.assertIn('data-leave="ask"', self.view(dict(user='google', providers=['google'], blogs=[])))

    def test_confirmation_explains_what_is_erased(self):
        with_blog, without = self.browse(f"""
console.log(JSON.stringify([page.leaveView({{blogs: [{json.dumps(self.BLOG)}]}}), page.leaveView({{blogs: []}})]))
""")
        for part in ('되돌릴 수 없어요', '서재', '의견', 'data-leave="do"', 'data-leave="cancel"'):
            self.assertIn(part, with_blog)
        self.assertIn('id="leave-blogs"', with_blog)
        self.assertNotIn('checked', with_blog)
        self.assertNotIn('id="leave-blogs"', without)

    def test_only_the_final_button_leaves(self):
        first, sent, left = self.browse("""
const press = leave => handlers.click({target: {closest: s => s === 'button' ? {dataset: {leave}, classList: {contains: () => false}} : null}})
const find = page.document.querySelector
page.document.querySelector = s => s === '#leave-blogs' ? {checked: true} : find(s)
page.localStorage['bookmarkSaved:a'] = '{}'
page.localStorage['bookmarkSaved:b'] = '{}'
vm.runInContext("account = {user: 'google', id: 'a', providers: ['google'], blogs: [], logins: [{id: 'a'}, {id: 'b'}]}", page)
press('ask')
press('cancel')
const first = sent.length
press('do')
setTimeout(() => console.log(JSON.stringify([first, sent, Object.keys(page.localStorage)])), 50)
""")
        self.assertEqual((first, sent, left), (0, [['/api/user/leave', '{"confirm":true,"blogs":true}']], []))


class LeaveNoticeTests(unittest.TestCase):
    def test_privacy_notice_explains_leaving(self):
        self.assertIn('회원 탈퇴', (Path(__file__).parent / 'static' / 'index.html').read_text(encoding='utf-8'))
