"""저장한 글을 기기끼리 함께 보기."""
import shutil
import unittest
from pathlib import Path

import store
import test_bookmark as base
import test_link
import test_login
import test_saved
from test_bookmark import URL, client
from test_login import BASE


class SyncTests(unittest.TestCase):
    temporary_database = base.SiteTests.temporary_database
    fail_404 = staticmethod(base.SiteTests.fail_404)
    setUp = test_login.LoginTests.setUp
    login = test_login.LoginTests.login
    me = test_login.LoginTests.me
    another = test_link.LinkTests.another
    register = test_link.LinkTests.register

    def device(self, number='1001'):
        """같은 사람이 로그인한 다른 기기."""
        web = client()
        self.login(number=number, web=web)
        return web

    def post(self):
        return self.web.get(BASE + '/api/feed').json()['posts'][0]

    def save(self, link, folder='etc', web=None):
        return (web or self.web).post(BASE + '/api/saved', json=dict(link=link, folder=folder))

    def saved(self, web=None):
        return (web or self.web).get(BASE + '/api/saved').json()['items']

    def test_a_post_saved_on_one_device_shows_on_another(self):
        self.login()
        self.register()
        post = self.post()
        self.assertEqual(self.save(post['link'], 'talk').status_code, 204)
        self.assertEqual(self.saved(self.device()), [{**post, 'folder': 'talk'}])
        self.assertEqual(self.saved(self.device('2002')), [])

    def test_removing_a_saved_post_removes_it_everywhere(self):
        self.login()
        self.register()
        link = self.post()['link']
        self.save(link)
        other = self.device()
        self.assertEqual(other.post(BASE + '/api/saved/delete', json={'link': link}).status_code, 204)
        self.assertEqual(self.saved(), [])

    def test_changing_the_folder_keeps_the_order(self):
        self.login()
        self.register()
        first, second = [p['link'] for p in self.web.get(BASE + '/api/feed').json()['posts'][:2]]
        self.save(first)
        self.save(second)
        self.assertEqual(self.save(first, 'craft').status_code, 204)
        self.assertEqual([(p['link'], p['folder']) for p in self.saved()], [(first, 'craft'), (second, 'etc')])

    def test_only_known_folders_and_posts_can_be_saved(self):
        self.login()
        self.register()
        link = self.post()['link']
        for bad in (self.save(link, 'nope'), self.save(link, ['talk']), self.save('https://a.kr/none'), self.save(None),
                    self.web.post(BASE + '/api/saved/delete', json={})):
            self.assertEqual(bad.status_code, 400)
        self.assertEqual(self.saved(), [])

    def test_another_members_private_post_cannot_be_saved(self):
        self.login()
        self.assertEqual(self.web.post(BASE + '/api/shelf', json={'url': URL}).status_code, 200)
        link = self.web.get(BASE + '/api/shelf').json()['posts'][0]['link']
        self.assertEqual(self.save(link, web=self.device('2002')).status_code, 400)
        self.assertEqual(self.save(link).status_code, 204)

    def test_a_post_deleted_at_its_blog_is_no_longer_saved(self):
        self.login()
        self.register()
        link = self.post()['link']
        self.save(link)
        store.hide(link)
        self.assertEqual(self.saved(), [])

    def test_blocking_a_blog_erases_its_saved_posts(self):
        self.login()
        self.register()
        self.save(self.post()['link'])
        store.block(self.web.get(BASE + '/api/feed').json()['blogs'][0]['id'])
        self.assertEqual(self.saved(), [])

    def test_taking_a_blog_down_erases_its_saved_posts(self):
        self.login()
        self.register()
        self.save(self.post()['link'])
        store.remove(self.web.get(BASE + '/api/feed').json()['blogs'][0]['id'])
        self.assertEqual(self.saved(), [])

    def test_leaving_erases_my_saved_posts(self):
        self.login()
        self.register()
        self.save(self.post()['link'])
        self.web.post(BASE + '/api/user/leave', json={'confirm': True})
        self.login()
        self.assertEqual(self.saved(), [])

    def test_taking_my_blog_down_on_leaving_erases_it_from_others_saved_posts(self):
        self.login()
        self.register()
        store.own(self.web.get(BASE + '/api/feed').json()['blogs'][0]['id'], 'google:1001')
        other = self.device('2002')
        self.save(self.post()['link'], web=other)
        self.web.post(BASE + '/api/user/leave', json={'confirm': True, 'blogs': True})
        self.assertEqual(self.saved(other), [])

    def test_linking_another_login_brings_its_saved_posts(self):
        self.login()
        self.register()
        link = self.post()['link']
        kakao = client()
        self.login('kakao', '77', web=kakao)
        self.save(link, 'club', web=kakao)
        store.link('kakao:77', 'google:1001')
        self.assertEqual([p['folder'] for p in self.saved(self.device())], ['club'])


# 로그인한 기기의 화면. 서버에는 다른 기기에서 저장한 둘째 글이 있다.
SIGNED_IN = test_saved.PAGE + r"""
let server = [{...post(2, []), folder: 'talk'}], broken = false
const feed = {posts: [post(1, ['club']), post(2, [])], blogs: []}
page.fetch = async (url, options) => {
  if (options?.method === 'POST') {
    const body = JSON.parse(options.body)
    sent.push([url, body])
    if (!broken) {
      server = server.filter(p => p.link !== body.link)
      if (url === '/api/saved') server.push({...feed.posts.find(p => p.link === body.link), folder: body.folder})
    }
    return {ok: !broken, status: broken ? 500 : 204, json: async () => ({})}
  }
  const answers = {'/api/feed': feed, '/api/shelf': feed,
    '/api/me': {user: 'google', id: 'u1', providers: ['google'], blogs: []}, '/api/saved': {items: server}}
  return {ok: true, status: 200, json: async () => answers[url] || {blogs: []}}
}
const wait = () => new Promise(done => setTimeout(done, 20))
"""


@unittest.skipUnless(shutil.which('node'), 'Node.js가 있어야 화면 코드를 시험합니다.')
class SyncScreenTests(unittest.TestCase):
    browse = base.ScreenTests.browse

    def test_posts_saved_elsewhere_show_up(self):
        first, later = self.browse(SIGNED_IN + """
page.refresh().then(async () => {
  press({tab: 'saved'})
  const first = list.innerHTML
  server = []
  await page.refresh()
  console.log(JSON.stringify([first, list.innerHTML]))
})
""")
        self.assertEqual(('글2' in first, '글1' in first, '글2' in later), (True, False, False))

    def test_saving_and_removing_are_sent_to_the_server(self):
        posted, kept = self.browse(SIGNED_IN + """
page.refresh().then(async () => {
  press({save: '0'}); press({file: 'craft'}); await wait()
  press({save: '1'}); await wait()
  console.log(JSON.stringify([sent, stored()]))
})
""")
        self.assertEqual(posted, [['/api/saved', {'link': 'https://a.kr/1', 'folder': 'craft'}],
                                  ['/api/saved/delete', {'link': 'https://a.kr/2'}]])
        # 이 기기에 남기면 다른 기기에서 지운 글이 다시 올라간다.
        self.assertEqual(kept, [])

    def test_posts_saved_on_this_device_before_are_uploaded_once(self):
        posted, left, html = self.browse(SIGNED_IN + """
page.localStorage['bookmarkSaved:u1'] = JSON.stringify({'https://a.kr/1': post(1, ['club']), 'https://a.kr/2': post(2, [])})
page.refresh().then(async () => {
  await page.refresh()
  press({tab: 'saved'})
  console.log(JSON.stringify([sent, JSON.parse(page.localStorage['bookmarkSaved:u1'] || '{}'), list.innerHTML]))
})
""")
        # 서버에 이미 있는 글2는 서버의 분류를 그대로 둔다.
        self.assertEqual(posted, [['/api/saved', {'link': 'https://a.kr/1', 'folder': 'club'}]])
        self.assertEqual(left, {})
        self.assertEqual(('글1' in html, '글2' in html), (True, True))

    def test_removing_a_post_that_could_not_be_uploaded_clears_this_device(self):
        left = self.browse(SIGNED_IN + """
page.localStorage['bookmarkSaved:u1'] = JSON.stringify({'https://a.kr/1': post(1, ['club'])})
broken = true
page.refresh().then(async () => {
  broken = false
  press({save: '0'}); await wait()
  console.log(JSON.stringify(JSON.parse(page.localStorage['bookmarkSaved:u1'])))
})
""")
        self.assertEqual(left, {})

    def test_a_failed_save_is_undone_and_reported(self):
        html, message = self.browse(SIGNED_IN + """
const notice = {}
const find = page.document.querySelector
page.document.querySelector = s => s === '#notice' ? notice : find(s)
page.refresh().then(async () => {
  broken = true
  press({save: '0'}); press({file: 'craft'}); await wait()
  press({tab: 'saved'})
  console.log(JSON.stringify([list.innerHTML, notice.textContent]))
})
""")
        self.assertEqual(('글1' in html, '글2' in html), (False, True))
        self.assertTrue(message)

    def test_coming_back_to_the_app_fetches_saved_posts_again(self):
        html = self.browse(SIGNED_IN + """
page.refresh().then(async () => {
  press({tab: 'saved'})
  server = [...server, {...post(1, ['club']), folder: 'club'}]
  page.document.visibilityState = 'visible'
  handlers.visibilitychange?.(); await wait()
  console.log(JSON.stringify(list.innerHTML))
})
""")
        self.assertIn('글1', html)

    def test_an_open_screen_picks_up_changes_without_reloading(self):
        html = self.browse(SIGNED_IN + """
page.refresh().then(async () => {
  press({tab: 'saved'})
  server = [{...post(1, ['club']), folder: 'club'}]
  await page.poll()
  console.log(JSON.stringify(list.innerHTML))
})
""")
        self.assertEqual(('글1' in html, '글2' in html), (True, False))

    def test_checking_redraws_only_when_something_changed_on_a_visible_screen(self):
        same, hidden = self.browse(SIGNED_IN + """
page.refresh().then(async () => {
  press({tab: 'saved'})
  list.innerHTML = '그대로'
  await page.poll()
  const same = list.innerHTML
  server = []
  page.document.visibilityState = 'hidden'
  await page.poll()
  console.log(JSON.stringify([same, list.innerHTML]))
})
""")
        self.assertEqual((same, hidden), ('그대로', '그대로'))

    def test_checking_does_not_undo_a_save_still_on_its_way(self):
        html = self.browse(SIGNED_IN + """
page.refresh().then(async () => {
  const answer = page.fetch
  let arrive
  page.fetch = async (url, options) => {
    if (options?.method === 'POST') await new Promise(done => arrive = done)
    return answer(url, options)
  }
  press({save: '0'}); press({file: 'craft'})
  await page.poll()
  press({tab: 'saved'})
  const html = list.innerHTML
  arrive()
  console.log(JSON.stringify(html))
})
""")
        self.assertIn('글1', html)

    def test_the_screen_checks_every_ten_seconds(self):
        app = (Path(__file__).parent / 'static' / 'app.js').read_text(encoding='utf-8')
        self.assertIn('setInterval(poll, 10000)', app)


class SyncNoticeTests(unittest.TestCase):
    def test_notices_say_saved_posts_are_kept_with_the_account(self):
        static = Path(__file__).parent / 'static'
        for name in ('index.html', 'privacy.html', 'about.html', 'app.js'):
            text = (static / name).read_text(encoding='utf-8')
            self.assertNotRegex(text, '브라우저에만 남|브라우저에 저장돼요|브라우저에 저장한 글이 지워져요', name)
        for name in ('index.html', 'privacy.html'):
            self.assertIn('저장한 글은 회원 번호와 함께', (static / name).read_text(encoding='utf-8'), name)


if __name__ == '__main__':
    unittest.main()
