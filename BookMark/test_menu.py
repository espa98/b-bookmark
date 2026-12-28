"""메인 화면 메뉴바."""
import json
import unittest
from pathlib import Path

import test_bookmark as base
import test_link

STATIC = Path(__file__).parent / 'static'


def read(name):
    return (STATIC / name).read_text(encoding='utf-8')


class MenuBarTests(unittest.TestCase):
    def test_menu_bar_has_no_register_button(self):
        self.assertNotIn('data-pop="add"', read('index.html').split('<nav>')[1].split('</nav>')[0])

    def test_burger_stays_on_the_right(self):
        self.assertIn('.burger{display:inline-flex;margin-left:auto;', read('style.css'))

    def test_about_page_names_a_button_that_exists(self):
        self.assertIn('첫 화면의 ‘내 블로그 등록’을 누르고', read('about.html'))


class MyWindowTests(unittest.TestCase):
    browse = base.ScreenTests.browse
    view = test_link.LinkScreenTests.view

    def test_feedback_button_sits_next_to_logout(self):
        html = self.view(dict(user='google', providers=['google'], blogs=[]))
        self.assertRegex(html, r'id="user-logout">로그아웃</button>\s*<button[^>]*data-pop="feedback"[^>]*>의견</button>')

    def test_feedback_button_tells_about_a_new_answer(self):
        html = self.view(dict(user='google', providers=['google'], blogs=[], news=True))
        self.assertIn('data-pop="feedback">의견 · 새 답변</button>', html)


class DeployTests(unittest.TestCase):
    def test_no_test_file_is_uploaded(self):
        folder = STATIC.parent
        ignored = (folder / '.vercelignore').read_text(encoding='utf-8').split()
        self.assertEqual([p.name for p in folder.glob('test_*.py') if p.name not in ignored], [])


class CloseButtonTests(unittest.TestCase):
    def test_every_window_close_button_has_a_border(self):
        self.assertRegex(read('style.css'), r'(?m)^\.close\{[^}]*border:1px solid')


if __name__ == '__main__':
    unittest.main()
