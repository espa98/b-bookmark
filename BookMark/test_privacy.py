"""누구나 볼 수 있는 개인정보 처리방침 화면."""
import re
import unittest
from pathlib import Path

import test_bookmark as base
import test_login
from test_login import BASE

STATIC = Path(__file__).parent / 'static'


class PrivacyPageTests(unittest.TestCase):
    temporary_database = base.SiteTests.temporary_database
    fail_404 = staticmethod(base.SiteTests.fail_404)
    setUp = test_login.LoginTests.setUp

    def page(self, path='/privacy'):
        res = self.web.get(BASE + path)
        self.assertEqual(res.status_code, 200)
        return res.text

    def test_page_opens_without_login(self):
        self.assertIn('<h1>개인정보 처리방침</h1>', self.page())

    def test_page_says_what_is_kept_why_and_how_long(self):
        page = self.page()
        for part in ('수집하는 항목', '이용 목적', '보유 기간', '회원 번호', '서재', '의견', '연결한 로그인', '누가 등록했는지',
                     '쿠키', '30일', 'IP 주소', '하루', '브라우저에', 'Supabase', 'Vercel', '제3자', '시행일'):
            self.assertIn(part, page)

    def test_page_explains_leaving_and_whom_to_ask(self):
        page = self.page()
        notice = (STATIC / 'index.html').read_text(encoding='utf-8')
        contact = re.search(r'href="(mailto:[^"]+)"', notice)[1]
        for part in ('회원 탈퇴', '내 블로그', '탈퇴하기', '로그인할 수 없', f'href="{contact}"'):
            self.assertIn(part, page)
        self.assertNotIn('{contact}', page)

    def test_login_page_links_to_it(self):
        self.assertIn('href="/privacy"', self.page('/'))

    def test_about_page_links_to_it(self):
        self.assertIn('href="/privacy"', self.page('/about'))

    def test_notice_window_links_to_it(self):
        notice = (STATIC / 'index.html').read_text(encoding='utf-8').split('<template id="privacy">')[1].split('</template>')[0]
        self.assertIn('href="/privacy"', notice)
