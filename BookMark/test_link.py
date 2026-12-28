"""구글·카카오·네이버 로그인을 한 회원으로 연결한다."""
import json
import shutil
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import auth
import store
import test_bookmark as base
import test_login
from test_bookmark import URL, client
from test_login import BASE


class LinkTests(unittest.TestCase):
    temporary_database = base.SiteTests.temporary_database
    fail_404 = staticmethod(base.SiteTests.fail_404)
    setUp = test_login.LoginTests.setUp
    login = test_login.LoginTests.login
    me = test_login.LoginTests.me

    def connect(self, provider='kakao', number='2002', web=None):
        """로그인한 채로 다른 곳을 연결하러 다녀온다."""
        web = web or self.web
        profiles = {'google': {'sub': number}, 'kakao': {'id': int(number)},
                    'naver': {'response': {'id': number}}}
        start = web.get(f'{BASE}/login/{provider}?link=1', follow_redirects=False)
        state = parse_qs(urlsplit(start.headers['location']).query)['state'][0]
        with patch.object(auth, 'fetch', lambda url, data=None, headers=None:
                          {'access_token': 'token'} if data else profiles[provider]):
            return web.get(f'{BASE}/login/{provider}/callback?code=abc&state={state}', follow_redirects=False)

    def test_connecting_asks_before_merging(self):
        self.login()
        before = self.me()['id']
        res = self.connect()
        self.assertEqual(res.headers['location'], '/?link=confirm')
        self.assertEqual((self.me()['user'], self.me()['id']), ('google', before))

    def another(self, provider='kakao', number='2002'):
        web = client(self.web.app, '203.0.113.9')
        self.login(provider, number, web=web)
        return web

    def confirm(self, web=None):
        return (web or self.web).post(BASE + '/api/link', json={})

    def link(self, provider='kakao', number='2002', web=None):
        self.connect(provider, number, web)
        self.assertEqual(self.confirm(web).status_code, 204)

    def test_connected_login_becomes_the_same_member(self):
        self.login()
        mine = self.me()['id']
        self.link()
        other = self.another()
        self.assertEqual((self.me(other)['id'], self.me(other)['user']), (mine, 'kakao'))

    def register(self, web=None):
        return (web or self.web).post(BASE + '/api/blogs', json=dict(feed=URL, mode='category', terms=['책'], owner=True))

    def shelf(self, web=None):
        return [b['name'] for b in (web or self.web).get(BASE + '/api/shelf').json()['blogs']]

    def test_shelves_are_merged(self):
        other = self.another()
        self.register(other)
        self.login()
        self.link()
        self.assertEqual((self.shelf(), self.shelf(other)), (['책방'], ['책방']))

    def test_blog_ownership_moves(self):
        other = self.another()
        self.register(other)
        blog = other.get(BASE + '/api/feed').json()['blogs'][0]['id']
        store.own(blog, 'kakao:2002')
        self.login()
        self.link()
        self.assertEqual([b['id'] for b in self.me()['blogs']], [blog])

    def test_feedback_moves(self):
        other = self.another()
        other.post(BASE + '/api/feedback', json=dict(kind='bug', body='안 돼요'))
        self.login()
        self.link()
        self.assertEqual([i['body'] for i in self.web.get(BASE + '/api/feedback').json()['items']], ['안 돼요'])

    def test_an_already_connected_group_moves_together(self):
        kakao = self.another()
        self.link('naver', '3003', web=kakao)
        self.login()
        self.link()
        naver = self.another('naver', '3003')
        self.assertEqual(self.me(naver)['id'], self.me()['id'])

    def test_connecting_the_same_member_changes_nothing(self):
        other = self.another()
        self.register(other)
        self.login()
        self.link()
        self.assertEqual(self.connect().headers['location'], '/?link=same')
        self.connect('google', '1001')
        self.assertEqual(self.confirm().status_code, 400)
        self.assertEqual(self.shelf(), ['책방'])

    def test_pending_connection_is_not_passed_to_the_next_person(self):
        self.login()
        self.connect()
        # 공용 PC에서 확인하지 않은 채 다른 사람이 로그인한다.
        self.login(number='5005')
        self.assertEqual(self.confirm().status_code, 400)

    def test_confirmation_shows_what_will_move(self):
        other = self.another()
        self.register(other)
        other.post(BASE + '/api/feedback', json=dict(kind='bug', body='안 돼요'))
        self.login()
        self.assertIsNone(self.me()['pending'])
        self.connect()
        self.assertEqual(self.me()['pending'], dict(provider='kakao', shelf=1, blogs=0, feedback=1))

    def test_cancelling_forgets_the_pending_login(self):
        self.login()
        self.connect()
        self.assertEqual(self.web.post(BASE + '/api/link/cancel', json={}).status_code, 204)
        self.assertIsNone(self.me()['pending'])

    def test_connected_logins_are_listed_without_member_numbers(self):
        self.login()
        self.link()
        logins = self.me()['logins']
        self.assertEqual([(i['provider'], i['main']) for i in logins], [('google', True), ('kakao', False)])
        self.assertEqual(logins[0]['id'], self.me()['id'])
        self.assertNotIn('2002', str(logins))

    def test_disconnected_login_is_its_own_member_again(self):
        self.login()
        self.link()
        other = self.another()
        self.register()
        kakao = self.me()['logins'][1]['id']
        self.assertEqual(self.web.post(BASE + '/api/unlink', json={'id': kakao}).status_code, 204)
        # 자료는 연결해 둔 회원에 남는다.
        self.assertEqual((self.shelf(), self.shelf(other), len(self.me()['logins'])), (['책방'], [], 1))


@unittest.skipUnless(shutil.which('node'), 'Node.js가 있어야 화면 코드를 시험합니다.')
class LinkScreenTests(unittest.TestCase):
    browse = base.ScreenTests.browse

    def view(self, me):
        return self.browse(f'console.log(JSON.stringify(page.accountView({json.dumps(me)})))')

    def test_offers_to_connect_the_other_providers(self):
        html = self.view(dict(user='google', providers=['google', 'kakao', 'naver'], blogs=[],
                              logins=[dict(id='a', provider='google', main=True)]))
        self.assertIn('href="/login/kakao?link=1"', html)
        self.assertIn('href="/login/naver?link=1"', html)
        self.assertNotIn('/login/google', html)

    def test_connected_logins_can_be_disconnected(self):
        html = self.view(dict(user='google', providers=['google', 'kakao'], blogs=[],
                              logins=[dict(id='a', provider='google', main=True), dict(id='b', provider='kakao', main=False)]))
        self.assertIn('data-unlink="b"', html)
        self.assertNotIn('data-unlink="a"', html)

    def test_confirmation_comes_first(self):
        html = self.view(dict(user='google', providers=['google', 'kakao'], blogs=[], logins=[],
                              pending=dict(provider='kakao', shelf=2, blogs=1, feedback=3)))
        for part in ('카카오', '서재 2곳', '내 블로그 1곳', '의견 3건', 'data-link="confirm"', 'data-link="cancel"'):
            self.assertIn(part, html)
        self.assertNotIn('id="claim"', html)

    def test_buttons_send_the_choice(self):
        sent = self.browse("""
const press = dataset => handlers.click({target: {closest: s => s === 'button' ? {dataset, classList: {contains: () => false}} : null}})
press({link: 'confirm'})
press({link: 'cancel'})
press({unlink: 'b'})
setTimeout(() => console.log(JSON.stringify(sent)), 50)
""")
        self.assertEqual(sent, [['/api/link', '{}'], ['/api/link/cancel', '{}'], ['/api/unlink', '{"id":"b"}']])

    def test_returning_from_connecting(self):
        confirm, same = self.browse("""
let opened = 0
page.openAccount = () => opened++
const notice = {}
const find = page.document.querySelector
page.document.querySelector = s => s === '#notice' ? notice : find(s)
page.URLSearchParams = URLSearchParams
page.arrive('?link=confirm')
const first = [opened, notice.textContent || '']
page.arrive('?link=same')
console.log(JSON.stringify([first, [opened, notice.textContent]]))
""")
        self.assertEqual(confirm, [1, ''])
        self.assertEqual(same[0], 1)
        self.assertIn('이미 연결', same[1])

    def test_posts_saved_under_a_connected_login_are_kept(self):
        mine, other = self.browse("""
page.localStorage['bookmarkSaved:a'] = JSON.stringify({x: {link: 'x'}})
page.localStorage['bookmarkSaved:b'] = JSON.stringify({y: {link: 'y'}})
vm.runInContext("account = {user: 'google', id: 'a', logins: [{id: 'a'}, {id: 'b'}]}; loadSaved()", page)
console.log(JSON.stringify([Object.keys(JSON.parse(page.localStorage['bookmarkSaved:a'])).sort(),
  page.localStorage['bookmarkSaved:b'] || null]))
""")
        self.assertEqual((mine, other), (['x', 'y'], None))


class LinkNoticeTests(unittest.TestCase):
    temporary_database = base.SiteTests.temporary_database
    fail_404 = staticmethod(base.SiteTests.fail_404)
    setUp = test_login.LoginTests.setUp

    def test_login_page_explains_connecting(self):
        self.assertIn('다른 로그인을 연결', self.web.get(BASE + '/').text)

    def test_privacy_notice_mentions_connected_logins(self):
        self.assertIn('연결한 로그인', (Path(__file__).parent / 'static' / 'index.html').read_text(encoding='utf-8'))

    def test_about_link_on_login_page_is_bold(self):
        self.assertIn('<b>BookMark 소개</b>', self.web.get(BASE + '/').text)

    def test_cookie_sentence_starts_on_its_own_line(self):
        self.assertIn('<br>쿠키는 로그인에만 써요.<br>', self.web.get(BASE + '/').text)

    def test_connect_sentence_starts_on_its_own_line(self):
        self.assertIn('<br>내 블로그에서 다른 로그인을 연결할 수 있어요.', self.web.get(BASE + '/').text)


@unittest.skipUnless(shutil.which('node'), 'Node.js가 있어야 화면 코드를 시험합니다.')
class MyBlogScreenTests(unittest.TestCase):
    browse = base.ScreenTests.browse
    view = LinkScreenTests.view
    BLOGS = [dict(id=n, name=f'책방{n}', home='https://a.kr', status='public') for n in (7, 8)]

    def mine(self):
        return self.view(dict(user='google', providers=['google'], blogs=self.BLOGS))

    def test_add_button_sits_right_of_the_address_input_once(self):
        html = self.mine()
        self.assertEqual(html.count('data-pop="add"'), 1)
        self.assertRegex(html, r'<div class="address"><label><input name="url"[^>]*></label>'
                               r'<button type="button" class="solid" data-pop="add">블로그 추가</button></div>')

    def test_blog_buttons_are_on_the_right(self):
        html = self.mine()
        # 줄마다 첫 단추가 남은 자리를 왼쪽에 두어 단추 묶음이 오른쪽에 붙는다.
        for blog in (7, 8):
            self.assertIn(f'class="line push" data-mine-edit="{blog}"', html)

    def test_close_button_of_my_blog_window_has_a_border(self):
        css = (Path(__file__).parent / 'static' / 'style.css').read_text(encoding='utf-8')
        self.assertRegex(css, r'dialog:has\(#account-body\) \.close\{[^}]*border:1px solid')

    def test_address_input_and_add_button_share_a_row(self):
        css = (Path(__file__).parent / 'static' / 'style.css').read_text(encoding='utf-8')
        self.assertRegex(css, r'\.address\{[^}]*display:flex')


@unittest.skipUnless(shutil.which('node'), 'Node.js가 있어야 화면 코드를 시험합니다.')
class LoginIconTests(unittest.TestCase):
    browse = base.ScreenTests.browse
    view = LinkScreenTests.view
    ME = dict(user='google', providers=['google', 'kakao', 'naver'], blogs=[],
              logins=[dict(id='a', provider='google', main=True), dict(id='b', provider='kakao', main=False)])

    def icons(self):
        """연결 상태를 그린 칸들."""
        return self.view(self.ME).split('<div class="links">')[1].split('<div class="link">')[1:]

    def test_each_provider_is_an_icon_with_its_state_below(self):
        google, kakao, naver = self.icons()
        for cell, name in ((google, 'google'), (kakao, 'kakao'), (naver, 'naver')):
            self.assertIn(f'<img src="/static/{name}.svg"', cell)
        self.assertIn('<small>기본</small>', google)
        self.assertIn('<small>연결</small>', kakao)
        self.assertNotIn('<small>연결</small>', naver)

    def test_clicking_an_icon_connects_or_disconnects(self):
        google, kakao, naver = self.icons()
        self.assertNotIn('<button', google)
        self.assertNotIn('<a ', google)
        self.assertRegex(kakao, r'<button[^>]*data-unlink="b"[^>]*><img')
        self.assertRegex(naver, r'<a[^>]*href="/login/naver\?link=1"[^>]*><img')

    def test_icons_are_served_and_round(self):
        web = client()
        for name in ('google', 'kakao', 'naver'):
            res = web.get(f'/static/{name}.svg')
            self.assertEqual(res.status_code, 200)
            self.assertIn('<circle', res.text)

    def test_icons_stand_in_a_row_with_the_state_under_each(self):
        css = (Path(__file__).parent / 'static' / 'style.css').read_text(encoding='utf-8')
        self.assertRegex(css, r'\.links\{[^}]*display:flex')
        self.assertRegex(css, r'\.link\{[^}]*flex-direction:column')

    def test_guide_sits_beside_the_heading_in_small_type(self):
        html = self.view(self.ME)
        self.assertIn('<div class="link-head"><h3>로그인 연결</h3>'
                      '<p>아이콘을 누르면 연결되고, 연결된 아이콘을 다시 누르면 해제돼요.</p></div>', html)
        css = (Path(__file__).parent / 'static' / 'style.css').read_text(encoding='utf-8')
        self.assertRegex(css, r'\.link-head\{[^}]*display:flex')
        self.assertRegex(css, r'\.link-head p\{[^}]*font-size:11px')

    def test_login_links_are_set_apart_from_the_claim_button(self):
        css = (Path(__file__).parent / 'static' / 'style.css').read_text(encoding='utf-8')
        self.assertRegex(css, r'\.link-head\{[^}]*margin:36px 0 0')

    def test_logout_button_takes_the_full_width(self):
        self.assertIn('<button class="line wide" id="user-logout">', self.view(self.ME))

    def test_blog_address_follows_the_name_in_parentheses(self):
        blog = dict(id=7, name='책방', home='https://a.kr/?x=1&y=2', status='public')
        row = '<b>책방</b> (https://a.kr/?x=1&amp;y=2)</a>'
        for field in ('blogs', 'unverified'):
            me = dict(user='google', providers=['google'], blogs=[])
            me[field] = [blog]
            self.assertIn(row, self.view(me))

    def test_claim_guide_uses_14px(self):
        self.assertIn('<form id="claim"><p>등록한 블로그의 주인임을', self.view(self.ME))
        css = (Path(__file__).parent / 'static' / 'style.css').read_text(encoding='utf-8')
        self.assertRegex(css, r'#claim>p:first-child\{font-size:14px\}')
