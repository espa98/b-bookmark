"""원본 블로그에서 삭제된 글."""
import unittest
from pathlib import Path
from unittest.mock import patch

import feeds
import test_bookmark as base
import test_login
import test_saved


class GoneTests(unittest.TestCase):
    def answer(self, error=None):
        asked = []

        def download(url, *args):
            asked.append(url)
            if error:
                raise error
        with patch.object(feeds, 'download', download):
            return feeds.gone('https://a.tistory.com/1'), asked

    def test_only_a_missing_page_means_deleted(self):
        for error, want in [(ValueError('HTTP 404'), True), (ValueError('HTTP 410'), True), (ValueError('HTTP 500'), False),
                            (ValueError('HTTP 403'), False), (TimeoutError(), False), (OSError(), False), (None, False)]:
            self.assertEqual(self.answer(error)[0], want, repr(error))

    def test_naver_is_asked_at_its_mobile_address(self):
        # PC 주소는 없는 글에도 200을 돌려준다.
        asked = []
        with patch.object(feeds, 'download', lambda url, *a: asked.append(url)):
            feeds.gone('https://blog.naver.com/abc/123?fromRss=true')
        self.assertEqual(asked, ['https://m.blog.naver.com/abc/123?fromRss=true'])


class CheckTests(unittest.TestCase):
    setUp = base.SiteTests.setUp
    temporary_database = base.SiteTests.temporary_database
    fail_404 = staticmethod(base.SiteTests.fail_404)
    register = base.SiteTests.register
    titles = base.SiteTests.titles
    collect = base.SiteTests.collect

    def check(self, link='https://book.tistory.com/1'):
        return self.web.post('/api/check', json={'link': link})

    def test_a_deleted_post_is_taken_off_the_site(self):
        self.register()
        # 시험용 download는 pages에 없는 주소에 404를 낸다.
        self.assertEqual(self.check().json(), {'gone': True})
        self.assertEqual(self.titles(), {'글 0', '글 2', '글 3'})
        self.collect()
        self.assertNotIn('글 1', self.titles())

    def test_only_collected_links_are_visited(self):
        self.register()
        asked = []
        with patch.object(feeds, 'gone', lambda link: asked.append(link) or True):
            for link in ('https://other.example/x', None, ['a'], 'x' * 3000):
                self.assertEqual(self.check(link).json(), {'gone': False})
        self.assertEqual(asked, [])

    def test_checks_are_limited(self):
        self.register()
        asked = []
        with patch.object(feeds, 'gone', lambda link: asked.append(link) or False):
            for _ in range(61):
                self.check()
        self.assertEqual(len(asked), 60)


class CheckLoginTests(unittest.TestCase):
    temporary_database = base.SiteTests.temporary_database
    fail_404 = staticmethod(base.SiteTests.fail_404)
    setUp = test_login.LoginTests.setUp

    def test_checking_needs_login(self):
        res = self.web.post(test_login.BASE + '/api/check', json={'link': 'https://a.kr/1'})
        self.assertEqual(res.status_code, 401)


class GoneScreenTests(unittest.TestCase):
    browse = base.ScreenTests.browse

    # 저장한 글 하나를 포함해 글 두 편이 보이는 화면에서 첫 글을 누른다.
    def press_post(self, gone):
        return self.browse(test_saved.PAGE + """
const message = {}
const before = page.document.querySelector
page.document.querySelector = s => s === '#gone-message' ? message : before(s)
const real = page.fetch
page.fetch = async (url, options) => url === '/api/check' ? (sent.push([url, options.body]), {ok: true, status: 200, json: async () => ({gone: %s})}) : real(url, options)
page.refresh().then(() => {
  press({save: '1'}); press({file: 'etc'}); press({save: '0'}); press({file: 'club'})
  sent.length = 0
  const link = {getAttribute: () => 'https://a.kr/1'}
  handlers.click({target: {closest: s => s === '[data-post]' ? link : null}})
  setTimeout(() => {
    const latest = list.innerHTML
    console.log(JSON.stringify([sent.filter(([url]) => url === '/api/check'), message.textContent || '', latest, stored()]))
  }, 30)
})
""" % ('true' if gone else 'false'))

    def test_a_deleted_post_is_announced_and_removed(self):
        asked, message, latest, stored = self.press_post(True)
        self.assertEqual(asked, [['/api/check', '{"link":"https://a.kr/1"}']])
        self.assertIn('‘글1’', message)
        self.assertIn('원 블로그에서 삭제되었어요. BookMark에서도 삭제됩니다!', message)
        self.assertEqual(('글1' in latest, '글2' in latest), (False, True))
        self.assertEqual(stored, [['글2', 'etc']])

    def test_a_living_post_stays(self):
        asked, message, latest, stored = self.press_post(False)
        self.assertEqual((len(asked), message), (1, ''))
        self.assertIn('글1', latest)
        self.assertEqual(len(stored), 2)

    def test_page_has_the_gone_window(self):
        html = (Path(__file__).parent / 'static' / 'index.html').read_text(encoding='utf-8')
        window = html.split('<template id="gone">')[-1].split('</template>')[0]
        self.assertIn('id="gone-message"', window)
        self.assertIn('id="dialog-title"', window)

    def test_the_gone_window_closes_with_a_confirm_button_below(self):
        html = (Path(__file__).parent / 'static' / 'index.html').read_text(encoding='utf-8')
        window = html.split('<template id="gone">')[-1].split('</template>')[0]
        self.assertEqual((window.count('<svg'), window.count('<button')), (1, 1))
        self.assertRegex(window, r'<p id="gone-message"></p>\s*<button[^>]*data-dismiss[^>]*>확인</button>\s*$')
        closed = self.browse("""
let closed = 0
page.document.querySelector('dialog').close = () => closed++
handlers.click({target: {closest: s => s === 'button' ? {dataset: {dismiss: ''}, classList: {contains: () => false}} : null}})
console.log(JSON.stringify(closed))
""")
        self.assertEqual(closed, 1)

    def test_the_gone_window_has_no_close_button(self):
        css = (Path(__file__).parent / 'static' / 'style.css').read_text(encoding='utf-8')
        self.assertIn('dialog:has(#gone-message) .close{display:none}', css)


    def test_the_trash_icon_is_as_big_as_the_title_text(self):
        css = (Path(__file__).parent / 'static' / 'style.css').read_text(encoding='utf-8')
        self.assertIn('#dialog-title svg{width:1em;height:1em;', css)


if __name__ == '__main__':
    unittest.main()
