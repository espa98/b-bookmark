import os
import shutil
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import auth
import store
import test_bookmark as base
from test_bookmark import URL, client, item, rss

KEYS = {f'{p}_{k}': f'{p.lower()}-{k.lower()}' for p in ('GOOGLE', 'KAKAO', 'NAVER') for k in ('CLIENT_ID', 'CLIENT_SECRET')}
BASE = 'https://bookmark.example'


class LoginTests(unittest.TestCase):
    temporary_database = base.SiteTests.temporary_database
    fail_404 = staticmethod(base.SiteTests.fail_404)

    def setUp(self):
        env = patch.dict(os.environ, BEHIND_PROXY='1', SESSION_SECRET='k' * 32, **KEYS)
        env.start()
        self.addCleanup(env.stop)
        base.SiteTests.setUp(self)

    def start(self, provider='google'):
        return self.web.get(f'{BASE}/login/{provider}', follow_redirects=False)

    def test_google_login_starts_at_google(self):
        res = self.start()
        self.assertEqual(res.status_code, 302)
        to = urlsplit(res.headers['location'])
        query = {k: v[0] for k, v in parse_qs(to.query).items()}
        self.assertEqual(to.netloc, 'accounts.google.com')
        self.assertEqual((query['client_id'], query['redirect_uri'], query['response_type'], query['scope']),
                         ('google-client_id', BASE + '/login/google/callback', 'code', 'openid'))
        self.assertIn(f"login_state={query['state']}", res.headers['set-cookie'])

    def login(self, provider='google', number='1001', web=None):
        """로그인한 곳을 흉내 내고 로그인을 끝까지 진행한다."""
        web = web or self.web
        profiles = {'google': {'sub': number}, 'kakao': {'id': int(number)},
                    'naver': {'resultcode': '00', 'response': {'id': number}}}

        def fake(url, data=None, headers=None):
            self.asked.append((url, data, headers))
            return {'access_token': 'token'} if data else profiles[provider]
        self.asked = []
        start = web.get(f'{BASE}/login/{provider}', follow_redirects=False)
        state = parse_qs(urlsplit(start.headers['location']).query)['state'][0]
        with patch.object(auth, 'fetch', fake):
            return web.get(f'{BASE}/login/{provider}/callback?code=abc&state={state}', follow_redirects=False)

    def me(self, web=None):
        return (web or self.web).get(BASE + '/api/me').json()

    def test_google_callback_logs_in(self):
        self.assertIsNone(self.me()['user'])
        res = self.login()
        self.assertEqual((res.status_code, res.headers['location']), (302, '/?tab=blogs'))
        self.assertEqual(self.me()['user'], 'google')
        token = self.asked[0][1]
        self.assertEqual((token['code'], token['client_secret'], token['redirect_uri']),
                         ('abc', 'google-client_secret', BASE + '/login/google/callback'))
        self.assertEqual(self.asked[1][2], {'Authorization': 'Bearer token'})

    def test_callback_refuses_forged_state(self):
        self.start()
        with patch.object(auth, 'fetch', lambda *a, **k: self.fail('로그인한 곳에 물어보면 안 됩니다.')):
            res = self.web.get(f'{BASE}/login/google/callback?code=abc&state=forged', follow_redirects=False)
        self.assertEqual((res.status_code, res.headers['location']), (302, '/?login=failed'))
        self.assertIsNone(self.me()['user'])

    def test_provider_error_is_not_a_login(self):
        state = parse_qs(urlsplit(self.start().headers['location']).query)['state'][0]

        def down(*a, **k):
            raise OSError('timeout')
        with patch.object(auth, 'fetch', down):
            res = self.web.get(f'{BASE}/login/google/callback?code=abc&state={state}', follow_redirects=False)
        self.assertEqual((res.status_code, res.headers['location']), (302, '/?login=failed'))
        self.assertIsNone(self.me()['user'])

    def test_only_configured_providers_are_offered(self):
        self.assertEqual(self.me()['providers'], ['google', 'kakao', 'naver'])
        with patch.dict(os.environ, KAKAO_CLIENT_ID=''):
            self.assertEqual(self.me()['providers'], ['google', 'naver'])
            self.assertEqual(self.start('kakao').status_code, 404)
        self.assertEqual(self.start('nope').status_code, 404)

    def test_empty_scope_is_not_sent(self):
        for provider in ('kakao', 'naver'):
            self.assertNotIn('scope=', self.start(provider).headers['location'])

    def test_kakao_and_naver_log_in(self):
        for provider, host in (('kakao', 'kauth.kakao.com'), ('naver', 'nid.naver.com')):
            self.assertEqual(urlsplit(self.start(provider).headers['location']).netloc, host)
            self.assertEqual(self.login(provider).headers['location'], '/?tab=blogs')
            self.assertEqual(self.me()['user'], provider)

    def test_empty_scope_is_not_sent(self):
        for provider in ('kakao', 'naver'):
            self.assertNotIn('scope=', self.start(provider).headers['location'])

    def register(self):
        """등록도 로그인해야 하므로, 주인 확인을 할 사람이 아닌 다른 사용자가 먼저 등록해 둔다."""
        writer = client(self.web.app, '203.0.113.50')
        self.login(number='9009', web=writer)
        return writer.post(BASE + '/api/blogs', json=dict(feed=URL, mode='category', terms=['책'], owner=True))

    def claim(self, web=None):
        return (web or self.web).post(BASE + '/api/my/claim', json={'url': URL})

    def publish(self, phrase):
        """블로그에 확인 문구를 제목으로 한 글을 올린다."""
        self.pages[URL] = rss(item(100, phrase), *[item(n, category='책') for n in range(3)])

    def own(self, web=None):
        """로그인한 사람이 블로그 주인임을 확인받는다."""
        found = self.claim(web).json()
        self.publish(found['phrase'])
        self.assertEqual((web or self.web).post(f"{BASE}/api/my/{found['id']}/verify", json={}).status_code, 204)
        return found['id']

    def test_owner_is_confirmed_by_a_post(self):
        self.register()
        self.assertEqual(self.claim().status_code, 401)
        self.login()
        found = self.claim().json()
        self.assertEqual(found['name'], '책방')
        self.assertRegex(found['phrase'], r'^bookmark-[0-9a-f]{12}$')
        path = f"{BASE}/api/my/{found['id']}/verify"
        self.assertIn('확인 문구', self.web.post(path, json={}).json()['error'])
        self.assertEqual(self.me()['blogs'], [])
        self.publish(found['phrase'])
        self.assertEqual(self.web.post(path, json={}).status_code, 204)
        self.assertEqual([(b['id'], b['name']) for b in self.me()['blogs']], [(found['id'], '책방')])

    def test_owner_edits_only_own_menus(self):
        self.register()
        self.login()
        path = f'{BASE}/api/my/{self.own()}'
        found = self.web.post(path + '/preview', json={}).json()
        self.assertEqual((found['name'], found['terms']), ('책방', [['책', '']]))
        self.assertEqual(self.web.post(path, json=dict(mode='category', terms=[['책', 'club']])).status_code, 200)
        self.assertEqual({tuple(p['boards']) for p in self.web.get(BASE + '/api/feed').json()['posts']}, {('club',)})
        other = client(self.web.app, '203.0.113.9')
        save = lambda: other.post(path, json=dict(mode='all', terms=[])).status_code
        self.assertEqual(save(), 401)
        self.login(number='2002', web=other)
        self.assertEqual((save(), other.post(path + '/preview', json={}).status_code), (403, 403))

    def test_owner_removes_own_blog(self):
        self.register()
        self.login()
        path = f'{BASE}/api/my/{self.own()}/delete'
        other = client(self.web.app, '203.0.113.9')
        self.login(number='2002', web=other)
        self.assertEqual(other.post(path, json={}).status_code, 403)
        self.assertEqual(self.web.post(path, json={}).status_code, 204)
        self.assertEqual((self.web.get(BASE + '/api/feed').json()['posts'], self.me()['blogs']), ([], []))
        # 스스로 내린 블로그는 차단이 아니므로 다시 등록할 수 있다.
        self.assertEqual(self.register().status_code, 200)

    def test_logout(self):
        self.login()
        self.assertEqual(self.web.post(BASE + '/api/user/logout', json={}).status_code, 204)
        self.assertIsNone(self.me()['user'])

    def test_vercel_blogger_login_needs_a_shared_secret(self):
        with patch.dict(os.environ, VERCEL='1', SESSION_SECRET=''), self.assertRaises(SystemExit):
            client()


@unittest.skipUnless(shutil.which('node'), 'Node.js가 있어야 화면 코드를 시험합니다.')
class LoginScreenTests(unittest.TestCase):
    browse = base.ScreenTests.browse

    def test_visitor_sees_a_button_for_each_provider(self):
        html = self.browse("""
console.log(JSON.stringify(page.accountView({user: null, providers: ['google', 'naver'], blogs: []})))
""")
        self.assertIn('href="/login/google"', html)
        self.assertIn('href="/login/naver"', html)
        self.assertNotIn('/login/kakao', html)

    def test_blogger_sees_own_blogs_and_claim_form(self):
        html = self.browse("""
console.log(JSON.stringify(page.accountView({user: 'kakao', providers: ['kakao'],
  blogs: [{id: 7, name: '<책방>', home: 'https://a.kr', status: 'public'}]})))
""")
        for part in ('&lt;책방&gt;', 'data-mine-edit="7"', 'data-mine-delete="7"', 'id="claim"', 'id="user-logout"'):
            self.assertIn(part, html)
        self.assertNotIn('/login/', html)

    def test_owner_edit_button_uses_the_owner_address(self):
        sent = self.browse("""
const button = {dataset: {mineEdit: '7'}, classList: {contains: () => false}, textContent: '메뉴 수정'}
handlers.click({target: {closest: s => s === 'button' ? button : null}})
setTimeout(() => console.log(JSON.stringify(sent)), 50)
""")
        self.assertEqual(sent, [['/api/my/7/preview', '{}']])

    def test_removing_a_blog_takes_two_clicks(self):
        first, second = self.browse("""
const button = {dataset: {mineDelete: '7'}, classList: {contains: () => false}, textContent: '내리기'}
const click = () => handlers.click({target: {closest: s => s === 'button' ? button : null}})
click()
const first = sent.length
click()
setTimeout(() => console.log(JSON.stringify([first, sent])), 50)
""")
        self.assertEqual((first, second), (0, [['/api/my/7/delete', '{}']]))

    def test_claim_asks_for_a_phrase_then_verifies(self):
        sent = self.browse("""
const fetched = page.fetch
page.fetch = async (url, options) => url === '/api/my/claim'
  ? (sent.push([url, options.body]), {ok: true, json: async () => ({id: 7, name: '책방', phrase: 'bookmark-abc'})})
  : fetched(url, options)
const form = {url: {value: 'a.kr'}, isConnected: true, querySelector: () => ({textContent: ''})}
const find = page.document.querySelector
page.document.querySelector = s => s === '#claim' ? form : find(s)
page.openAccount()
form.onsubmit({preventDefault() {}})
setTimeout(() => { form.onsubmit({preventDefault() {}}); setTimeout(() => console.log(JSON.stringify(sent)), 50) }, 50)
""")
        self.assertEqual(sent, [['/api/my/claim', '{"url":"a.kr"}'], ['/api/my/7/verify', '{}']])

    def test_account_window_has_a_register_button(self):
        html = self.browse("""
console.log(JSON.stringify(page.accountView({user: 'google', providers: ['google'], blogs: []})))
""")
        self.assertRegex(html, r'<button[^>]*type="button"[^>]*data-pop="add"[^>]*>블로그 등록</button>')

    def test_logout_button(self):
        sent = self.browse("""
const button = {id: 'user-logout', dataset: {}, classList: {contains: () => false}}
handlers.click({target: {closest: s => s === 'button' ? button : null}})
setTimeout(() => console.log(JSON.stringify(sent)), 50)
""")
        self.assertEqual(sent, [['/api/user/logout', '{}']])

    def test_returning_from_login(self):
        ok, failed = self.browse("""
let opened = 0
page.openAccount = () => opened++
const notice = {}
const find = page.document.querySelector
page.document.querySelector = s => s === '#notice' ? notice : find(s)
page.URLSearchParams = URLSearchParams
page.arrive('?tab=blogs')
const first = [opened, notice.textContent || '']
page.arrive('?login=failed')
console.log(JSON.stringify([first, [opened, notice.textContent]]))
""")
        self.assertEqual(ok, [1, ''])
        self.assertEqual(failed[0], 1)
        self.assertIn('로그인하지 못했어요', failed[1])

    def test_menu_button_appears_when_login_is_configured(self):
        hidden, shown, opened = self.browse("""
const fetched = page.fetch
let providers = []
page.fetch = async (url, options) => url === '/api/me'
  ? {ok: true, json: async () => ({user: null, providers, blogs: []})} : fetched(url, options)
const menu = {}
const find = page.document.querySelector
page.document.querySelector = s => s === '#account' ? menu : find(s)
let opened = 0
page.openAccount = () => opened++
;(async () => {
  await page.refresh(); const before = menu.hidden
  providers = ['google']; await page.refresh()
  const button = {id: 'account', dataset: {}, classList: {contains: () => false}}
  handlers.click({target: {closest: s => s === 'button' ? button : null}})
  console.log(JSON.stringify([before, menu.hidden, opened]))
})()
""")
        self.assertEqual((hidden, shown, opened), (True, False, 1))

    def test_page_has_account_menu_and_dialog(self):
        html = (Path(__file__).parent / 'static' / 'index.html').read_text(encoding='utf-8')
        for part in ('id="account" hidden', '<template id="account-view">', 'id="account-body"'):
            self.assertIn(part, html)


class UpgradeTests(unittest.TestCase):
    temporary_database = base.SiteTests.temporary_database

    def test_existing_database_gets_the_owner_column(self):
        with patch.dict(os.environ, DATABASE_URL=self.temporary_database()):
            store.init()
            with store.connect() as db:
                db.execute('ALTER TABLE blogs DROP COLUMN IF EXISTS owner')
            store.init()
            with store.connect() as db:
                self.assertEqual(db.execute('SELECT count(owner) AS n FROM blogs').fetchone()['n'], 0)
