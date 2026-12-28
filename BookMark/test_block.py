"""운영자가 웹 화면에서 블로그를 거절·차단한다."""
import unittest

import test_bookmark as base


class BlockTests(unittest.TestCase):
    setUp = base.SiteTests.setUp
    temporary_database = base.SiteTests.temporary_database
    fail_404 = staticmethod(base.SiteTests.fail_404)
    register = base.SiteTests.register
    titles = base.SiteTests.titles

    def test_blocked_blog_disappears_and_cannot_come_back(self):
        self.register()
        self.assertEqual(self.web.post('/api/manage/1/block', json={}).status_code, 204)
        self.assertEqual(self.titles(), set())
        self.assertIn('수집하지 않는', self.register().json()['error'])

    def test_only_the_operator_blocks(self):
        self.register()
        outsider = base.client(self.web.app, '203.0.113.5')
        self.assertEqual(outsider.post('/api/manage/1/block', json={}).status_code, 403)
        # 다른 사이트의 양식으로 몰래 보내는 요청과 없는 번호도 거부한다.
        self.assertEqual(self.web.post('/api/manage/1/block', data={'a': 'b'}).status_code, 400)
        self.assertEqual(self.web.post('/api/manage/99/block', json={}).status_code, 404)
        self.assertEqual(len(self.titles()), 3)


class BlockScreenTests(unittest.TestCase):
    browse = base.ScreenTests.browse

    def test_only_the_operator_list_has_the_block_button(self):
        pending, public, visitor = self.browse("""
const blog = {id: 7, name: '책방', home: 'https://a.kr', total: 1, boards: []}
console.log(JSON.stringify([page.blogRow({...blog, status: 'pending'}), page.blogRow({...blog, status: 'public'}),
  page.blogRow(blog)]))
""")
        self.assertIn('data-block="7">거절·차단</button>', pending)
        self.assertIn('data-block="7">차단</button>', public)
        self.assertNotIn('data-block', visitor)

    def test_block_needs_a_second_click(self):
        early, asked, sent = self.browse("""
const button = {dataset: {block: '7'}, classList: {contains: () => false}, textContent: '차단'}
const click = () => handlers.click({target: {closest: s => s === 'button' ? button : null}})
click()
const early = sent.length, asked = button.textContent
click()
setTimeout(() => console.log(JSON.stringify([early, asked, sent])), 50)
""")
        self.assertEqual((early, sent), (0, [['/api/manage/7/block', '{}']]))
        self.assertIn('지워져요', asked)


if __name__ == '__main__':
    unittest.main()
