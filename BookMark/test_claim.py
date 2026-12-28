"""내가 등록한 블로그를 내 블로그 창에서 바로 주인 확인한다."""
import json
import os
import shutil
import unittest
from pathlib import Path
from unittest.mock import patch

import store
import test_bookmark as base
import test_link
import test_login
from test_bookmark import URL, client, item, rss
from test_login import BASE


class ClaimTests(unittest.TestCase):
    temporary_database = base.SiteTests.temporary_database
    fail_404 = staticmethod(base.SiteTests.fail_404)
    setUp = test_login.LoginTests.setUp
    login = test_login.LoginTests.login
    me = test_login.LoginTests.me
    another = test_link.LinkTests.another
    register = test_link.LinkTests.register

    def test_registered_blog_waits_for_confirmation(self):
        self.login()
        self.register()
        me = self.me()
        self.assertEqual(([b['name'] for b in me['unverified']], me['blogs']), (['책방'], []))
        self.assertEqual(self.me(self.another())['unverified'], [])

    def confirm_by_post(self):
        """목록의 블로그를 주소 입력 없이 주인 확인한다."""
        blog = self.me()['unverified'][0]['id']
        found = self.web.post(f'{BASE}/api/my/{blog}/claim', json={})
        self.assertEqual(found.status_code, 200)
        self.pages[URL] = rss(item(100, found.json()['phrase']), *[item(n, category='책') for n in range(3)])
        self.assertEqual(self.web.post(f'{BASE}/api/my/{blog}/verify', json={}).status_code, 204)

    def test_confirming_from_the_list_needs_no_address(self):
        self.login()
        self.register()
        self.confirm_by_post()
        me = self.me()
        self.assertEqual(([b['name'] for b in me['blogs']], me['unverified']), (['책방'], []))

    def test_connecting_accounts_moves_registered_blogs(self):
        other = self.another()
        self.register(other)
        self.login()
        test_link.LinkTests.connect(self)
        self.assertEqual(self.web.post(BASE + '/api/link', json={}).status_code, 204)
        self.assertEqual([b['name'] for b in self.me()['unverified']], ['책방'])


@unittest.skipUnless(shutil.which('node'), 'Node.js가 있어야 화면 코드를 시험합니다.')
class ClaimScreenTests(unittest.TestCase):
    browse = base.ScreenTests.browse
    view = test_link.LinkScreenTests.view

    def test_unverified_blog_is_listed_with_a_confirm_button(self):
        html = self.view(dict(user='google', providers=['google'], blogs=[],
                              unverified=[dict(id=7, name='<책방>', home='https://a.kr', status='public')]))
        for part in ('&lt;책방&gt;', '확인 전', 'data-claim="7"', '주인 확인', 'id="claim-7"'):
            self.assertIn(part, html)
        self.assertNotIn('data-mine-delete', html)

    def test_first_click_shows_the_phrase_and_second_verifies(self):
        sent, shown = self.browse("""
const fetched = page.fetch
page.fetch = async (url, options) => url === '/api/my/7/claim'
  ? (sent.push([url, options.body]), {ok: true, json: async () => ({id: 7, name: '책방', phrase: 'bookmark-abc'})})
  : fetched(url, options)
const note = {}
const find = page.document.querySelector
page.document.querySelector = s => s === '#claim-7' ? note : find(s)
const button = {dataset: {claim: '7'}, classList: {contains: () => false}, textContent: '주인 확인'}
const click = () => handlers.click({target: {closest: s => s === 'button' ? button : null}})
click()
setTimeout(() => { click(); setTimeout(() => console.log(JSON.stringify([sent, note.textContent])), 50) }, 50)
""")
        self.assertEqual(sent, [['/api/my/7/claim', '{}'], ['/api/my/7/verify', '{}']])
        self.assertIn('bookmark-abc', shown)


class ClaimNoticeTests(unittest.TestCase):
    temporary_database = base.SiteTests.temporary_database

    def test_privacy_notice_mentions_who_registered(self):
        self.assertIn('누가 등록했는지', (Path(__file__).parent / 'static' / 'index.html').read_text(encoding='utf-8'))

    def test_existing_database_gets_the_registrant_column(self):
        with patch.dict(os.environ, DATABASE_URL=self.temporary_database()):
            store.init()
            with store.connect() as db:
                db.execute('ALTER TABLE blogs DROP COLUMN registrant')
            store.init()
            with store.connect() as db:
                self.assertEqual(db.execute('SELECT count(registrant) AS n FROM blogs').fetchone()['n'], 0)
