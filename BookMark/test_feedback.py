"""사용자가 남기고 개발자가 답하는 비공개 의견."""
import os
import shutil
import unittest
from pathlib import Path
from unittest.mock import patch

import test_bookmark as base
import test_login as login
import test_shelf as shelf
from test_bookmark import client
from test_login import BASE


class FeedbackTests(unittest.TestCase):
    temporary_database = base.SiteTests.temporary_database
    fail_404 = staticmethod(base.SiteTests.fail_404)
    setUp = login.LoginTests.setUp
    login = login.LoginTests.login
    another = shelf.ShelfTests.another

    def send(self, body='글자를 키워 주세요', kind='request', web=None):
        return (web or self.web).post(BASE + '/api/feedback', json={'kind': kind, 'body': body})

    def mine(self, web=None):
        return (web or self.web).get(BASE + '/api/feedback').json()['items']

    def test_only_the_writer_sees_own_feedback(self):
        self.assertEqual(self.send().status_code, 401)
        self.login()
        self.assertEqual(self.send().status_code, 204)
        self.assertEqual([(i['kind'], i['body'], i['status'], i['reply']) for i in self.mine()],
                         [('request', '글자를 키워 주세요', 'new', '')])
        self.assertEqual(self.mine(self.another()), [])

    def test_empty_long_or_unknown_feedback_is_refused(self):
        self.login()
        for body, kind in [('  ', 'request'), ('가' * 1001, 'bug'), (None, 'etc'), ('글', 'nope'), ('글', ['bug'])]:
            self.assertEqual(self.send(body, kind).status_code, 400, (body and body[:5], kind))
        self.assertEqual(self.mine(), [])

    def test_ten_a_day(self):
        self.login()
        self.assertEqual([self.send().status_code for _ in range(11)], [204] * 10 + [400])
        self.assertEqual(self.send(web=self.another()).status_code, 204)

    def test_writer_deletes_only_own_feedback(self):
        self.login()
        self.send()
        path = f"{BASE}/api/feedback/{self.mine()[0]['id']}/delete"
        self.another().post(path, json={})
        self.assertEqual(len(self.mine()), 1)
        self.assertEqual(self.web.post(path, json={}).status_code, 204)
        self.assertEqual(self.mine(), [])

    PASSWORD = 'correct-horse-battery'

    def operator(self):
        """로그인한 사용자가 운영자 로그인까지 한 브라우저."""
        with patch.dict(os.environ, ADMIN_PASSWORD=self.PASSWORD):
            web = client()
        self.login(number='9009', web=web)
        web.post(BASE + '/api/login', json={'password': self.PASSWORD})
        return web

    def test_only_the_operator_sees_all_feedback(self):
        self.login()
        self.send()
        self.assertEqual(self.web.get(BASE + '/api/manage/feedback').status_code, 403)
        items = self.operator().get(BASE + '/api/manage/feedback').json()['items']
        self.assertEqual([(i['body'], i['from']) for i in items], [('글자를 키워 주세요', 'google')])
        self.assertNotIn('1001', str(items))

    def answer(self, web, number, status='done', reply='다음 배포에 반영할게요.'):
        return web.post(f'{BASE}/api/manage/feedback/{number}', json={'status': status, 'reply': reply})

    def test_operator_answers(self):
        self.login()
        self.send()
        number = self.mine()[0]['id']
        operator = self.operator()
        self.assertEqual(self.answer(self.web, number).status_code, 403)
        self.assertEqual(self.answer(operator, number, 'nope').status_code, 400)
        self.assertEqual(self.answer(operator, number, reply='가' * 1001).status_code, 400)
        self.assertEqual(self.answer(operator, 999).status_code, 404)
        self.assertEqual(self.answer(operator, number).status_code, 204)
        self.assertEqual([(i['status'], i['reply']) for i in self.mine()], [('done', '다음 배포에 반영할게요.')])

    def test_writer_is_told_about_a_new_answer_until_seen(self):
        self.login()
        self.send()
        news = lambda: self.web.get(BASE + '/api/me').json().get('news')
        self.assertEqual(news(), False)
        self.answer(self.operator(), self.mine()[0]['id'])
        self.assertEqual(news(), True)
        self.assertEqual(self.web.post(BASE + '/api/feedback/seen', json={}).status_code, 204)
        self.assertEqual(news(), False)

@unittest.skipUnless(shutil.which('node'), 'Node.js가 있어야 화면 코드를 시험합니다.')
class FeedbackScreenTests(unittest.TestCase):
    browse = base.ScreenTests.browse

    def test_list_shows_status_and_answer_safely(self):
        html = self.browse("""
console.log(JSON.stringify(page.feedbackList([
  {id: 4, kind: 'bug', body: '<b>안 돼요</b>', status: 'done', reply: '<i>고쳤어요</i>', created: 1}])))
""")
        for part in ('오류', '반영', '&lt;b&gt;안 돼요&lt;/b&gt;', '&lt;i&gt;고쳤어요&lt;/i&gt;', 'data-feedback-delete="4"'):
            self.assertIn(part, html)
        self.assertNotIn('<b>안', html)

    # 로그인한 사용자의 화면. 새 답변이 하나 있다.
    PAGE = shelf.ShelfScreenTests.SIGNED_IN + """
const menu = {}, mineBox = {}, allBox = {}, allSection = {}
const form = {kind: {value: 'bug'}, body: {value: '안 열려요'}, isConnected: true, reset() {}, querySelector: () => ({textContent: ''})}
const outer = page.document.querySelector
page.document.querySelector = s => ({'#account': menu, '#feedback-list': mineBox, '#feedback-all': allBox,
  '#feedback-operator': allSection, '#feedback-form': form})[s] || outer(s)
answers['/api/me'].news = true
answers['/api/feedback'] = {items: [{id: 4, kind: 'bug', body: '내 의견', status: 'new', reply: '', created: 1}]}
const wait = () => new Promise(r => setTimeout(r, 30))
"""

    def test_menu_marks_a_new_answer_and_opening_clears_it(self):
        before, after, posted = self.browse(self.PAGE + """
;(async () => {
  await page.refresh()
  const before = [!!menu.hidden, menu.textContent]
  press({pop: 'feedback'}); await wait()
  console.log(JSON.stringify([before, [mineBox.innerHTML.includes('내 의견'), menu.textContent], sent]))
})()
""")
        self.assertEqual(before, [False, '내 블로그 · 새 답변'])
        self.assertEqual(after, [True, '내 블로그'])
        self.assertEqual(posted, [['/api/feedback/seen', '{}']])

    def test_sending_deleting_and_answering(self):
        written, deleted, answered = self.browse(self.PAGE + """
page.fetch = (real => async (url, options) => url === '/api/manage' ? {ok: true, status: 200, json: async () => ({blogs: []})} : real(url, options))(page.fetch)
const button = (dataset, extra) => ({dataset, classList: {contains: () => false}, textContent: '', ...extra})
const click = b => handlers.click({target: {closest: s => s === 'button' ? b : null}})
;(async () => {
  await page.refresh(); press({pop: 'feedback'}); await wait(); sent.length = 0
  form.onsubmit({preventDefault() {}}); await wait()
  const written = sent.splice(0)
  const remove = button({feedbackDelete: '4'}); click(remove); const early = sent.length; click(remove); await wait()
  const deleted = [early, sent.splice(0)]
  const note = {querySelector: s => ({value: s === 'select' ? 'done' : '고쳤어요'})}
  click(button({feedbackAnswer: '4'}, {closest: () => note})); await wait()
  console.log(JSON.stringify([written, deleted, sent]))
})()
""")
        self.assertEqual(written, [['/api/feedback', '{"kind":"bug","body":"안 열려요"}']])
        self.assertEqual(deleted, [0, [['/api/feedback/4/delete', '{}']]])
        self.assertEqual(answered, [['/api/manage/feedback/4', '{"status":"done","reply":"고쳤어요"}']])

    def test_page_has_the_feedback_menu_window_and_notice(self):
        html = (Path(__file__).parent / 'static' / 'index.html').read_text(encoding='utf-8')
        self.assertNotIn('data-pop="feedback"', html)
        for part in ('<template id="feedback">', 'id="feedback-form"',
                     'maxlength="1000"', 'id="feedback-list"', 'id="feedback-operator" hidden', 'id="feedback-all"'):
            self.assertIn(part, html)
        notice = html.split('<template id="privacy">')[1].split('</template>')[0]
        self.assertIn('남긴 의견', notice)


if __name__ == '__main__':
    unittest.main()
