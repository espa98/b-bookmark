"""저장한 글의 분류."""
import unittest
from pathlib import Path

import test_bookmark as base

# 글 두 편이 올라온 화면. 첫 글은 독서모임 글이고 둘째 글은 메뉴가 없다.
PAGE = r"""
const list = {}, choices = {}, folders = {}
const outer = page.document.querySelector
page.document.querySelectorAll = () => []
const scroll = {scrollIntoView() {}}
page.document.querySelector = s => ({'.tools': scroll,'#list': list, '#folder-choices': choices, '#folders': folders, '#query': {value: ''}})[s] || outer(s)
const post = (n, boards) => ({link: 'https://a.kr/' + n, name: '책방', title: '글' + n, summary: '', published: 1, boards})
page.fetch = async url => ({ok: true, status: 200, json: async () => url === '/api/feed' ? {posts: [post(1, ['club']), post(2, [])], blogs: []} : {blogs: []}})
const press = dataset => handlers.click({target: {closest: s => s === 'button' ? {dataset, classList: {contains: () => false}} : null}})
const stored = () => Object.values(JSON.parse(page.localStorage.bookmarkSaved || '{}')).map(p => [p.title, p.folder])
"""


class FolderTests(unittest.TestCase):
    browse = base.ScreenTests.browse

    def test_a_post_without_a_chosen_folder_uses_its_menu(self):
        got = self.browse("""
console.log(JSON.stringify([{folder: 'talk', boards: ['club']}, {boards: ['club']}, {boards: []}, {}, {folder: 'nope'}].map(p => page.folderOf(p))))
""")
        self.assertEqual(got, ['talk', 'club', 'etc', 'etc', 'etc'])

    def test_saving_asks_for_a_folder_first(self):
        before, after, removed = self.browse(PAGE + """
page.refresh().then(() => {
  press({save: '0'})
  const before = stored()
  press({file: 'talk'})
  const after = stored()
  press({save: '0'})
  console.log(JSON.stringify([before, after, stored()]))
})
""")
        self.assertEqual((before, after, removed), ([], [['글1', 'talk']], []))

    def test_choices_start_with_the_menu_of_the_post(self):
        html = self.browse(PAGE + """
page.refresh().then(() => { press({save: '0'}); console.log(JSON.stringify(choices.innerHTML)) })
""")
        self.assertRegex(html, r'^<button type="button" class="solid wide" data-file="club" aria-pressed="true">독서모임</button>')
        for key, name in [('talk', '북토크'), ('author', '작가만남'), ('curation', '큐레이션'), ('craft', '창작체험'), ('etc', '기타')]:
            self.assertIn(f'class="line wide" data-file="{key}" aria-pressed="false">{name}</button>', html)

    def test_page_has_the_folder_window(self):
        html = (Path(__file__).parent / 'static' / 'index.html').read_text(encoding='utf-8')
        window = html.split('<template id="folder">')[-1].split('</template>')[0]
        self.assertIn('id="folder-choices"', window)
        self.assertIn('id="dialog-title"', window)

    def test_saved_list_shows_the_folder_and_moves_a_post(self):
        in_feed, before, after, stored = self.browse(PAGE + """
page.refresh().then(() => {
  press({save: '0'}); press({file: 'talk'})
  const inFeed = list.innerHTML
  press({tab: 'saved'})
  const before = list.innerHTML
  press({refile: '0'}); press({file: 'craft'})
  console.log(JSON.stringify([inFeed, before, list.innerHTML, stored()]))
})
""")
        self.assertNotIn('data-refile', in_feed)
        self.assertIn('data-refile="0">북토크 ▾</button>', before)
        self.assertIn('data-refile="0">창작체험 ▾</button>', after)
        self.assertEqual(stored, [['글1', 'craft']])

    def test_saved_list_can_show_one_folder_only(self):
        buttons, hidden, talk, empty, every, feed = self.browse(PAGE + """
page.refresh().then(() => {
  press({save: '0'}); press({file: 'talk'}); press({save: '1'}); press({file: 'etc'})
  const hidden = [folders.hidden]
  press({tab: 'saved'}); hidden.push(folders.hidden)
  const buttons = folders.innerHTML
  press({filter: 'talk'}); const talk = list.innerHTML
  press({filter: 'club'}); const empty = list.innerHTML
  press({filter: ''}); const every = list.innerHTML
  press({filter: 'talk'}); press({tab: 'posts'})
  console.log(JSON.stringify([buttons, hidden, talk, empty, every, list.innerHTML]))
})
""")
        self.assertEqual(hidden, [True, False])
        for part in ('data-filter="">전체</button>', 'data-filter="talk">북토크</button>', 'data-filter="etc">기타</button>'):
            self.assertIn(part, buttons)
        self.assertEqual(('글1' in talk, '글2' in talk), (True, False))
        self.assertIn('이 분류에 저장한 글이 없어요', empty)
        for html in (every, feed):
            self.assertEqual(('글1' in html, '글2' in html), (True, True))

    def test_page_has_the_folder_filter(self):
        html = (Path(__file__).parent / 'static' / 'index.html').read_text(encoding='utf-8')
        self.assertIn('<div id="folders" class="actions" hidden></div>', html)


if __name__ == '__main__':
    unittest.main()
