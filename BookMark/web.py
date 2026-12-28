"""BookMark 웹 서버. python web.py"""
import email.utils
import hashlib
import hmac
import json
import os
import re
import threading
import time
import xml.etree.ElementTree as ET
from pathlib import Path

import uvicorn
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.exception_handlers import http_exception_handler
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from itsdangerous import BadSignature, TimestampSigner
from starlette.exceptions import HTTPException as StarletteHTTPException

import auth
import collector
import feeds
import ports
import store

STATIC = Path(__file__).parent / 'static'
MAX_BODY = 16384
# 운영자 로그인이 유지되는 시간(초)
SESSION_SECONDS = 12 * 3600
# 블로거 로그인이 유지되는 시간(초)
USER_SECONDS = 30 * 86400
BOTS = re.compile(r'bot|crawl|spider|slurp|preview|curl|python|wget|headless', re.I)
ATOM = 'http://www.w3.org/2005/Atom'
ET.register_namespace('atom', ATOM)
PROVIDER_NAMES = {'google': '구글', 'kakao': '카카오', 'naver': '네이버'}


def login_page(failed):
    buttons = ''.join(f'<a class="login {p}" href="/login/{p}">{PROVIDER_NAMES[p]}로 로그인</a>' for p in auth.configured())
    notice = '<p role="alert">로그인하지 못했어요. 다시 시도해 주세요.</p>' if failed else ''
    page = (STATIC / 'login.html').read_text(encoding='utf-8')
    return HTMLResponse(page.replace('{notice}', notice).replace('{buttons}', buttons))


def rss(posts, base, board=''):
    name = store.BOARDS.get(board, '')
    root = ET.Element('rss', version='2.0')
    channel = ET.SubElement(root, 'channel')
    ET.SubElement(channel, 'title').text = f'BookMark · {name}' if name else 'BookMark'
    ET.SubElement(channel, 'description').text = f'BookMark {name}의 새 글' if name else '책을 읽고 쓴 한국 개인 블로그의 새 글'
    ET.SubElement(channel, 'link').text = base + '/'
    ET.SubElement(channel, 'language').text = 'ko'
    ET.SubElement(channel, f'{{{ATOM}}}link', href=base + '/rss.xml' + (f'?board={board}' if board else ''), rel='self', type='application/rss+xml')
    for post in posts:
        item = ET.SubElement(channel, 'item')
        note = '[협찬 표시 있음] ' if post['sponsored'] else ''
        for name, value in [('title', post['title']), ('link', post['link']), ('guid', post['link']),
                            ('description', f"{note}{post['name']} · {post['summary']}"),
                            ('pubDate', email.utils.formatdate(post['published'], usegmt=True))]:
            ET.SubElement(item, name).text = value
    return ET.tostring(root, encoding='utf-8', xml_declaration=True)


class Proxy:
    """앞에 HTTPS 서버를 하나 둘 때, 그 서버가 알려준 접속 주소·방식·도메인을 쓴다."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope['type'] == 'http':
            sent = {}
            for name, value in scope['headers']:
                if name.startswith(b'x-forwarded-'):
                    # 여러 값이면 바로 앞 서버가 덧붙인 마지막 것만 믿는다.
                    sent[name] = value.split(b',')[-1].strip()
            if address := sent.get(b'x-forwarded-for'):
                scope = {**scope, 'client': (address.decode('latin-1'), 0)}
            if scheme := sent.get(b'x-forwarded-proto'):
                scope = {**scope, 'scheme': scheme.decode('latin-1')}
            if host := sent.get(b'x-forwarded-host'):
                scope = {**scope, 'headers': [(b'host', host), *(h for h in scope['headers'] if h[0] != b'host')]}
        await self.app(scope, receive, send)


async def body(request: Request):
    # 다른 사이트의 양식으로 몰래 보내는 요청을 막기 위해 JSON만 받는다.
    kind = request.headers.get('content-type', '').split(';')[0].strip().lower()
    if not (kind == 'application/json' or kind.startswith('application/') and kind.endswith('+json')):
        raise HTTPException(400)
    raw = bytearray()
    async for chunk in request.stream():
        raw += chunk
        if len(raw) > MAX_BODY:
            raise HTTPException(413)
    try:
        value = json.loads(raw)
    except (ValueError, RecursionError):
        raise HTTPException(400) from None
    if not isinstance(value, dict):
        raise HTTPException(400)
    return value


def rule(data):
    mode, terms, board = data.get('mode'), data.get('terms'), data.get('board', '')
    if mode not in ('all', 'category', 'keyword') or not isinstance(terms, list):
        raise HTTPException(400)

    def menu(value):
        if value == '' or value in list(store.BOARDS):
            return value
        raise HTTPException(400)

    menu(board)
    pairs = {}
    for t in terms:
        # [분류나 단어, 메뉴] 짝. 글자만 오면 board 메뉴에 올린다.
        word, target = t if isinstance(t, list) and len(t) == 2 else (t, board)
        if isinstance(word, str) and word.strip():
            pairs[word.strip()[:60], menu(target)] = None
    terms = [list(p) for p in pairs][:60]
    if mode == 'all':
        terms = []
    elif not terms:
        raise feeds.FeedError('책 글을 고를 분류나 단어를 정해 주세요.')
    return mode, terms, board


def proxied():
    """앞에 HTTPS 서버가 있는지. Vercel은 늘 그렇다."""
    return os.getenv('BEHIND_PROXY') == '1' or bool(os.getenv('VERCEL'))


def create_app():
    store.init()
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    behind_proxy = proxied()
    # 운영자 비밀번호. 정하지 않으면 로그인 기능이 꺼진다.
    password = os.getenv('ADMIN_PASSWORD', '')
    if password and len(password) < 12:
        raise SystemExit('ADMIN_PASSWORD는 12자 이상으로 정해 주세요.')
    # SESSION_SECRET이 없으면 켤 때마다 새 열쇠를 쓴다. 비밀번호를 바꾸면 언제나 모두 로그아웃된다.
    secret = os.getenv('SESSION_SECRET', '')
    if (password or auth.configured()) and not secret and os.getenv('VERCEL'):
        raise SystemExit('Vercel에서 로그인을 쓰려면 SESSION_SECRET을 정해 주세요.')
    if secret and len(secret) < 32:
        raise SystemExit('SESSION_SECRET은 32자 이상의 무작위 글자로 정해 주세요.')
    signer = TimestampSigner(hmac.new(secret.encode() or os.urandom(32), password.encode(), 'sha256').digest())
    slots = threading.BoundedSemaphore(4)
    # 블로거 로그인 쿠키. 운영자 쿠키와 섞이지 않게 다른 열쇠로 서명한다.
    user_key = hmac.new(secret.encode() or os.urandom(32), b'user', 'sha256').digest()
    user_signer = TimestampSigner(user_key)

    def client(request):
        # 앞단 서버가 접속 주소를 다른 헤더로 알려주는 곳(Railway는 X-Real-IP)에서만 정한다.
        header = os.getenv('CLIENT_IP_HEADER')
        return (header and request.headers.get(header)) or (request.client and request.client.host)

    def this_pc(request):
        return (bool(request.client) and request.client.host in ('127.0.0.1', '::1') and not proxied()
                and 'X-Forwarded-For' not in request.headers
                and request.headers.get('host', '').split(':')[0] in ('127.0.0.1', 'localhost'))

    def logged_in(request):
        try:
            signer.unsign(request.cookies.get('session', ''), max_age=SESSION_SECONDS)
            return True
        except BadSignature:
            return False

    def operator(request: Request):
        # 로그인했거나 서버를 켠 PC에서 직접 접속한 경우만 허용한다.
        if not (logged_in(request) or this_pc(request)):
            raise HTTPException(401 if password else 403)

    def managed_blog(blog_id: int, request: Request):
        operator(request)
        if not (blog := store.settings(blog_id)):
            raise HTTPException(404)
        return blog

    def login_enabled():
        if not password:
            raise HTTPException(404)

    def read(url):
        if not isinstance(url, str) or not url.strip():
            raise feeds.FeedError('블로그 주소를 입력해 주세요.')
        if not slots.acquire(blocking=False):
            raise feeds.FeedError('지금 등록하는 분이 많아요. 잠시 후 다시 시도해 주세요.')
        try:
            return feeds.find(url)
        finally:
            slots.release()

    @app.exception_handler(feeds.FeedError)
    def feed_error(request, e):
        return JSONResponse({'error': str(e)}, 400)

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request, e):
        if request.url.path.startswith('/api/'):
            return JSONResponse({'error': '요청을 처리하지 못했어요.'}, e.status_code, headers=e.headers)
        return await http_exception_handler(request, e)

    @app.middleware('http')
    async def headers(request, call_next):
        res = await call_next(request)
        res.headers.setdefault('Cache-Control', 'no-cache')
        res.headers['X-Content-Type-Options'] = 'nosniff'
        res.headers['X-Frame-Options'] = 'DENY'
        # 원본 블로그의 방문 통계에 BookMark에서 왔다는 정보가 남게 한다.
        res.headers['Referrer-Policy'] = 'strict-origin-when-cross-origin'
        res.headers['Content-Security-Policy'] = "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
        return res

    if behind_proxy:
        # 나중에 더한 것이 가장 바깥에서 먼저 실행된다.
        app.add_middleware(Proxy)

    # 아래 처리는 저장소와 RSS 읽기가 동기 방식이라 async가 아닌 def로 둔다.
    read_only = ['GET', 'HEAD']

    @app.api_route('/', methods=read_only)
    def index(request: Request, login: str = ''):
        if auth.configured() and not user(request):
            return login_page(login == 'failed')
        return FileResponse(STATIC / 'index.html')

    @app.api_route('/about', methods=read_only)
    def about():
        return FileResponse(STATIC / 'about.html')

    @app.api_route('/privacy', methods=read_only)
    def privacy():
        # 연락처는 개인정보 안내 창에 적은 것을 그대로 써서 한 곳만 고치면 되게 한다.
        notice = (STATIC / 'index.html').read_text(encoding='utf-8')
        contact = re.search(r'<a href="mailto:[^"]+">.*?</a>', notice)
        page = (STATIC / 'privacy.html').read_text(encoding='utf-8')
        return HTMLResponse(page.replace('{contact}', contact[0] if contact else '운영자'))

    @app.api_route('/sw.js', methods=read_only)
    def service_worker():
        # 사이트 전체에 적용되려면 맨 위 주소에서 내려줘야 한다.
        return FileResponse(STATIC / 'sw.js')

    def offered(provider: str):
        if provider not in auth.configured():
            raise HTTPException(404)

    def site(request):
        return (os.getenv('PUBLIC_URL') or str(request.base_url)).rstrip('/')

    @app.api_route('/login/{provider}', methods=read_only, dependencies=[Depends(offered)])
    def login_start(provider: str, request: Request, link: str = ''):
        url, state = auth.start(provider, f'{site(request)}/login/{provider}/callback')
        res = RedirectResponse(url, 302)
        # 로그인한 곳에서 돌아올 때도 보내야 하므로 Lax로 둔다.
        res.set_cookie('login_state', state, max_age=600, httponly=True, secure=behind_proxy, samesite='Lax')
        if link:
            res.set_cookie('link', '1', max_age=600, httponly=True, secure=behind_proxy, samesite='Lax')
        else:
            # 연결을 하다 만 흔적이 평범한 로그인에 섞이지 않게 지운다.
            res.delete_cookie('link')
        return res

    # 연결을 확인받을 때까지 들고 있는 값. 로그인 쿠키로 쓸 수 없게 다른 열쇠로 서명한다.
    link_signer = TimestampSigner(hmac.new(user_key, b'link', 'sha256').digest())

    def signed_login(request):
        """이번에 로그인한 곳과 그곳의 번호."""
        try:
            return user_signer.unsign(request.cookies.get('user', ''), max_age=USER_SECONDS).decode()
        except BadSignature:
            return None

    def user(request):
        """로그인한 회원. 연결을 바꾸면 다른 기기에 남은 쿠키에도 바로 적용된다."""
        login = signed_login(request)
        return login and store.member(login)

    @app.api_route('/login/{provider}/callback', methods=read_only, dependencies=[Depends(offered)])
    def login_callback(provider: str, request: Request, code: str = '', state: str = ''):
        sent = request.cookies.get('login_state', '')
        if not sent or not hmac.compare_digest(sent.encode(), state.encode()):
            return RedirectResponse('/?login=failed', 302)
        try:
            who = auth.identify(provider, code, state, f'{site(request)}/login/{provider}/callback')
        except (OSError, ValueError, KeyError, TypeError):
            return RedirectResponse('/?login=failed', 302)
        if request.cookies.get('link') and (current := user(request)):
            if store.member(who) == current:
                res = RedirectResponse('/?link=same', 302)
                res.delete_cookie('pending')
            else:
                res = RedirectResponse('/?link=confirm', 302)
                res.set_cookie('pending', link_signer.sign(json.dumps([current, who])).decode(), max_age=600,
                               httponly=True, secure=behind_proxy, samesite='Lax')
            res.delete_cookie('link')
            return res
        res = RedirectResponse('/?tab=blogs', 302)
        res.set_cookie('user', user_signer.sign(who).decode(), max_age=USER_SECONDS,
                       httponly=True, secure=behind_proxy, samesite='Lax')
        return res

    def hidden(login):
        return hashlib.sha256(login.encode()).hexdigest()[:16]

    @app.api_route('/api/me', methods=read_only)
    def me(request: Request):
        login, who = signed_login(request), user(request)
        # 브라우저가 사용자를 구분하는 값. 회원 번호는 그대로 보내지 않는다.
        uid = who and hidden(who)
        logins = [who, *store.connected(who)] if who else []
        waiting = who and pending(request, who)
        return {'user': login and login.split(':')[0], 'id': uid, 'providers': auth.configured(),
                'pending': waiting and {'provider': waiting.split(':')[0], **store.holdings(waiting)},
                'blogs': store.owned(who) if who else [],
                'unverified': store.unverified(who) if who else [],
                'logins': [{'id': hidden(i), 'provider': i.split(':')[0], 'main': i == who} for i in logins],
                'news': bool(who) and store.news(who)}

    def reader(request: Request):
        # 로그인할 수 있는 곳이 하나도 없으면(내 PC에서 시험할 때) 누구나 쓴다.
        if auth.configured() and not user(request):
            raise HTTPException(401)

    def member(request: Request):
        if not (who := user(request)):
            raise HTTPException(401)
        return who

    def allow_claim(request):
        if not store.allow('claim', client(request), 20, 3600):
            raise feeds.FeedError('확인 횟수가 많아요. 한 시간 뒤에 다시 시도해 주세요.')

    @app.post('/api/user/logout', dependencies=[Depends(body)])
    def user_logout():
        res = Response(status_code=204)
        res.delete_cookie('user', httponly=True, secure=behind_proxy, samesite='Lax')
        return res

    def pending(request, who):
        """who가 인증해 두고 아직 확인하지 않은 로그인."""
        try:
            asked, login = json.loads(link_signer.unsign(request.cookies.get('pending', ''), max_age=600))
        except BadSignature:
            return None
        return login if asked == who else None

    @app.post('/api/link', dependencies=[Depends(body)])
    def link_confirm(request: Request, who: str = Depends(member)):
        if not (login := pending(request, who)):
            raise feeds.FeedError('연결할 로그인을 다시 인증해 주세요.')
        store.link(login, who)
        res = Response(status_code=204)
        res.delete_cookie('pending', httponly=True, secure=behind_proxy, samesite='Lax')
        return res

    @app.post('/api/link/cancel', dependencies=[Depends(body)])
    def link_cancel():
        res = Response(status_code=204)
        res.delete_cookie('pending', httponly=True, secure=behind_proxy, samesite='Lax')
        return res

    @app.post('/api/unlink')
    def unlink(who: str = Depends(member), data: dict = Depends(body)):
        for login in store.connected(who):
            if hidden(login) == data.get('id'):
                store.unlink(login, who)
        return Response(status_code=204)

    @app.post('/api/user/leave')
    def leave(who: str = Depends(member), data: dict = Depends(body)):
        if data.get('confirm') is not True:
            raise feeds.FeedError('탈퇴 확인이 필요해요.')
        store.leave(who, data.get('blogs') is True)
        res = Response(status_code=204)
        for cookie in ('user', 'pending'):
            res.delete_cookie(cookie, httponly=True, secure=behind_proxy, samesite='Lax')
        return res

    @app.post('/api/my/claim')
    def claim(request: Request, who: str = Depends(member), data: dict = Depends(body)):
        allow_claim(request)
        found = read(data.get('url'))
        with store.connect() as db:
            blog = store.existing(db, found)
        if not blog or blog['status'] == 'private':
            raise feeds.FeedError('아직 등록하지 않은 블로그예요. 먼저 블로그를 등록해 주세요.')
        return {'id': blog['id'], 'name': blog['name'], 'phrase': auth.phrase(user_key, who, blog['id'])}

    @app.post('/api/my/{blog_id:int}/claim', dependencies=[Depends(body)])
    def claim_listed(blog_id: int, request: Request, who: str = Depends(member)):
        allow_claim(request)
        if not (blog := next((b for b in store.unverified(who) if b['id'] == blog_id), None)):
            raise HTTPException(403)
        return {'id': blog_id, 'name': blog['name'], 'phrase': auth.phrase(user_key, who, blog_id)}

    @app.post('/api/my/{blog_id:int}/verify', dependencies=[Depends(body)])
    def verify(blog_id: int, request: Request, who: str = Depends(member)):
        allow_claim(request)
        if not (blog := store.settings(blog_id)):
            raise HTTPException(404)
        if auth.phrase(user_key, who, blog_id).encode() not in read(blog['feed']).page.raw:
            raise feeds.FeedError('블로그 새 글에서 확인 문구를 찾지 못했어요. 글을 발행한 뒤 잠시 후 다시 눌러 주세요.')
        store.own(blog_id, who)
        return Response(status_code=204)

    @app.api_route('/api/feed', methods=read_only, dependencies=[Depends(reader)])
    def feed():
        return {'posts': store.posts(500), 'blogs': store.blogs()}

    @app.api_route('/api/shelf', methods=read_only)
    def shelf(who: str = Depends(member)):
        return {'posts': store.posts(500, who=who), 'blogs': store.blogs(who)}

    @app.post('/api/shelf')
    def shelf_add_address(who: str = Depends(member), data: dict = Depends(body)):
        if not store.allow('shelf', who, 30, 86400):
            raise feeds.FeedError('하루에 추가할 수 있는 횟수를 넘었어요. 내일 다시 시도해 주세요.')
        return {'name': store.add(read(data.get('url')), who)}

    @app.post('/api/shelf/{blog_id:int}', dependencies=[Depends(body)])
    def shelf_add(blog_id: int, who: str = Depends(member)):
        # 번호로는 전체 모음의 블로그만 담는다. 남이 주소로 담은 블로그는 번호를 알아도 안 된다.
        if (store.settings(blog_id) or {}).get('status') != 'public':
            raise HTTPException(404)
        with store.connect() as db:
            store.lock(db)
            store.check_room(db, who, blog_id)
            store.keep(db, who, blog_id)
        return Response(status_code=204)

    @app.post('/api/shelf/{blog_id:int}/delete', dependencies=[Depends(body)])
    def shelf_drop(blog_id: int, who: str = Depends(member)):
        store.drop(who, blog_id)
        return Response(status_code=204)

    @app.api_route('/api/saved', methods=read_only)
    def saved(who: str = Depends(member)):
        return {'items': store.saved(who)}

    @app.post('/api/saved')
    def save(who: str = Depends(member), data: dict = Depends(body)):
        link, folder = data.get('link'), data.get('folder')
        if folder not in [*store.BOARDS, 'etc'] or not isinstance(link, str) or not store.save(who, link, folder):
            raise feeds.FeedError('저장할 수 없는 글이에요.')
        return Response(status_code=204)

    @app.post('/api/saved/delete')
    def unsave(who: str = Depends(member), data: dict = Depends(body)):
        if not isinstance(link := data.get('link'), str):
            raise HTTPException(400)
        store.unsave(who, link)
        return Response(status_code=204)

    @app.api_route('/api/feedback', methods=read_only)
    def feedback(who: str = Depends(member)):
        return {'items': store.my_feedback(who)}

    @app.post('/api/feedback')
    def feedback_write(who: str = Depends(member), data: dict = Depends(body)):
        kind, text = data.get('kind'), data.get('body')
        text = text.strip() if isinstance(text, str) else ''
        if kind not in ('request', 'bug', 'etc') or not 0 < len(text) <= 1000:
            raise feeds.FeedError('종류를 고르고 내용을 1,000자 안으로 적어 주세요.')
        if not store.allow('feedback', who, 10, 86400):
            raise feeds.FeedError('하루에 남길 수 있는 횟수를 넘었어요. 내일 다시 남겨 주세요.')
        store.write_feedback(who, kind, text)
        return Response(status_code=204)

    @app.post('/api/feedback/{number:int}/delete', dependencies=[Depends(body)])
    def feedback_delete(number: int, who: str = Depends(member)):
        store.delete_feedback(who, number)
        return Response(status_code=204)

    @app.api_route('/api/manage/users', methods=read_only, dependencies=[Depends(operator)])
    def manage_users():
        # 회원 번호는 그대로 보내지 않는다.
        rows = store.members()
        return {'items': [{'id': hidden(r['who']), 'provider': r['who'].split(':')[0],
                           **{k: r[k] for k in ('shelf', 'limit', 'suspended', 'blogs')}} for r in rows]}

    @app.post('/api/manage/users/{uid}', dependencies=[Depends(operator)])
    def manage_user(uid: str, data: dict = Depends(body)):
        who = next((r['who'] for r in store.members() if hidden(r['who']) == uid), None)
        if not who:
            raise HTTPException(404)
        limit = data.get('limit')
        # bool은 int의 한 종류라 따로 거른다.
        if limit is not None and (type(limit) is not int or not 0 <= limit <= 100000):
            raise feeds.FeedError('한도는 0에서 100,000 사이의 숫자로 적어 주세요.')
        if 'limit' in data:
            store.set_limit(who, limit)
        if isinstance(suspended := data.get('suspended'), bool):
            store.suspend(who, suspended)
        return Response(status_code=204)

    @app.api_route('/api/manage/feedback', methods=read_only, dependencies=[Depends(operator)])
    def manage_feedback():
        return {'items': store.all_feedback()}

    @app.post('/api/manage/feedback/{number:int}', dependencies=[Depends(operator)])
    def manage_answer(number: int, data: dict = Depends(body)):
        status, reply = data.get('status'), data.get('reply')
        reply = reply.strip() if isinstance(reply, str) else None
        if status not in ('new', 'reviewing', 'done', 'hold') or reply is None or len(reply) > 1000:
            raise feeds.FeedError('상태를 고르고 답변은 1,000자 안으로 적어 주세요.')
        if not store.answer_feedback(number, status, reply):
            raise HTTPException(404)
        return Response(status_code=204)

    @app.post('/api/feedback/seen', dependencies=[Depends(body)])
    def feedback_seen(who: str = Depends(member)):
        store.saw(who)
        return Response(status_code=204)

    @app.api_route('/rss.xml', methods=read_only)
    def feed_xml(request: Request, board: str = ''):
        base = site(request)
        if board and board not in store.BOARDS:
            raise HTTPException(404)
        content = rss(store.posts(50, board), base, board)
        etag = f'"{hashlib.sha1(content).hexdigest()}"'
        seen = [t.strip().removeprefix('W/') for t in request.headers.get('if-none-match', '').split(',')]
        if etag in seen:
            return Response(status_code=304, headers={'ETag': etag})
        return Response(content, media_type='application/rss+xml; charset=utf-8', headers={'ETag': etag})

    @app.post('/api/preview', dependencies=[Depends(reader)])
    def preview(request: Request, data: dict = Depends(body)):
        if not store.allow('preview', client(request), 20, 3600):
            raise feeds.FeedError('확인 횟수가 많아요. 한 시간 뒤에 다시 시도해 주세요.')
        found = read(data.get('url'))
        with store.connect() as db:
            if store.blocked(db, found):
                raise feeds.FeedError('글쓴이의 요청 등으로 수집하지 않는 블로그예요.')
            if (same := store.existing(db, found)) and same['status'] != 'private':
                raise feeds.FeedError(f"이미 등록된 블로그예요: {same['name']}")
        if not found.posts:
            raise feeds.FeedError('RSS에 공개된 글이 없어요. 글을 발행한 뒤 다시 등록해 주세요.')
        return {'feed': found.url, 'name': found.name, 'home': found.home,
                'posts': [dict(title=p.title, categories=p.categories) for p in found.posts]}

    @app.post('/api/blogs', dependencies=[Depends(reader)])
    def register(request: Request, data: dict = Depends(body)):
        if data.get('owner') is not True:
            raise feeds.FeedError('직접 운영하는 블로그인지 확인해 주세요.')
        mode, terms, board = rule(data)
        if not store.allow('register', client(request), 5, 86400):
            raise feeds.FeedError('하루에 등록할 수 있는 횟수를 넘었어요. 내일 다시 시도해 주세요.')
        found = read(data.get('feed'))
        return {'name': found.name, 'status': store.register(found, mode, terms, board, user(request))}

    @app.get('/api/manage', dependencies=[Depends(operator)])
    def manage(request: Request):
        return {'blogs': store.managed(), 'session': logged_in(request)}

    @app.post('/api/login', dependencies=[Depends(login_enabled)])
    def login(request: Request, data: dict = Depends(body)):
        value = data.get('password')
        if not store.allow('login', client(request), 10, 900):
            raise feeds.FeedError('로그인 시도가 많아요. 15분 뒤에 다시 시도해 주세요.')
        if not isinstance(value, str) or not hmac.compare_digest(value.encode(), password.encode()):
            raise feeds.FeedError('비밀번호가 맞지 않아요.')
        res = Response(status_code=204)
        res.set_cookie('session', signer.sign('operator').decode(), max_age=SESSION_SECONDS,
                       httponly=True, secure=behind_proxy, samesite='Strict')
        return res

    @app.post('/api/logout', dependencies=[Depends(body)])
    def logout():
        res = Response(status_code=204)
        res.delete_cookie('session', httponly=True, secure=behind_proxy, samesite='Strict')
        return res

    @app.post('/api/manage/{blog_id:int}/preview')
    def manage_preview(blog: dict = Depends(managed_blog), data: dict = Depends(body)):
        found = read(blog['feed'])
        posts = {feeds.key(p.link): p for p in [*blog['posts'], *found.posts]}
        return {'name': blog['name'], 'mode': blog['mode'], 'board': blog['board'], 'terms': blog['terms'],
                'posts': [dict(title=p.title, categories=p.categories) for p in posts.values()]}

    @app.post('/api/manage/{blog_id:int}/hide', dependencies=[Depends(managed_blog), Depends(body)])
    def manage_hide(blog_id: int):
        store.hold(blog_id)
        return Response(status_code=204)

    @app.post('/api/manage/{blog_id:int}/show', dependencies=[Depends(managed_blog), Depends(body)])
    def manage_show(blog_id: int):
        store.release(blog_id)
        return Response(status_code=204)

    @app.post('/api/manage/{blog_id:int}/block', dependencies=[Depends(managed_blog), Depends(body)])
    def manage_block(blog_id: int):
        store.block(blog_id)
        return Response(status_code=204)

    @app.post('/api/manage/{blog_id:int}')
    def manage_save(blog_id: int, blog: dict = Depends(managed_blog), data: dict = Depends(body)):
        mode, terms, board = rule(data)
        store.update(blog_id, read(blog['feed']), mode, terms, board)
        return {'name': blog['name']}

    def my_blog(blog_id: int, who: str = Depends(member)):
        if not store.owns(blog_id, who):
            raise HTTPException(403)
        return store.settings(blog_id)

    @app.post('/api/my/{blog_id:int}/preview')
    def my_preview(blog: dict = Depends(my_blog), data: dict = Depends(body)):
        return manage_preview(blog, data)

    @app.post('/api/my/{blog_id:int}')
    def my_save(blog_id: int, blog: dict = Depends(my_blog), data: dict = Depends(body)):
        return manage_save(blog_id, blog, data)

    @app.post('/api/my/{blog_id:int}/delete', dependencies=[Depends(my_blog), Depends(body)])
    def my_delete(blog_id: int):
        store.remove(blog_id)
        return Response(status_code=204)

    @app.post('/api/check', dependencies=[Depends(reader)])
    def check(request: Request, data: dict = Depends(body)):
        link = data.get('link')
        # 아무 주소나 대신 열어 주지 않도록, 모아 둔 글의 주소만 확인한다.
        link = isinstance(link, str) and len(link) <= 2048 and store.collected(link)
        if gone := bool(link) and store.allow('check', client(request), 60, 3600) and feeds.gone(link):
            store.hide(link)
        return {'gone': gone}

    @app.post('/api/click')
    def click(request: Request, data: dict = Depends(body)):
        link = data.get('link')
        if (isinstance(link, str) and len(link) <= 2048 and not BOTS.search(request.headers.get('user-agent') or 'bot')
                and store.allow('click', client(request), 200, 3600)):
            store.click(link)
        return Response(status_code=204)

    @app.get('/api/collect')
    def collect(request: Request):
        # Vercel의 예약 실행이 부른다. PC와 서버에서는 collector.py가 대신한다.
        secret = os.getenv('CRON_SECRET', '')
        sent = request.headers.get('authorization', '')
        if not secret or not hmac.compare_digest(sent.encode(), f'Bearer {secret}'.encode()):
            raise HTTPException(401)
        store.forget_expired()
        collector.collect(seconds=240)
        return Response(status_code=204)

    app.mount('/static', StaticFiles(directory=STATIC))
    return app


def main():
    host, port = os.getenv('HOST', '127.0.0.1'), int(os.getenv('PORT', '8080'))
    try:
        sock = ports.claim(host, port)
    except OSError:
        raise SystemExit(f'{port} 포트를 다른 프로그램이 쓰고 있습니다. PORT를 다른 번호로 정해 주세요.') from None
    config = uvicorn.Config(create_app(), access_log=False, proxy_headers=False, server_header=False, log_level='warning')
    uvicorn.Server(config).run(sockets=[sock])


if __name__ == '__main__':
    main()
