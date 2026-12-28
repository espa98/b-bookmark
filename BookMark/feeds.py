"""블로그의 RSS/Atom을 찾고 읽습니다. 본문은 발췌를 만든 뒤 버립니다."""
import datetime as dt
import email.utils
import html
import http.client
import ipaddress
import re
import socket
import time
import xml.etree.ElementTree as ET
from contextlib import closing
from dataclasses import dataclass, field as default, replace
from html.parser import HTMLParser
from urllib.parse import parse_qs, urljoin, urlsplit

LIMIT = 4_000_000
DEADLINE = 30
KST = dt.timezone(dt.timedelta(hours=9))
# 여러 사람의 블로그가 한 주소를 함께 쓰는 곳. 첫 화면 주소만으로는 블로그를 구분할 수 없다.
SHARED = {'velog.io', 'brunch.co.kr', 'blog.naver.com', 'medium.com'}
SPONSORED = re.compile(r'제공\s?받아|제공\s?받았|제공\s?받은|제공\s?받고|협찬|서평단|원고료|소정의')


class FeedError(Exception):
    """등록하는 사람에게 그대로 보여줄 수 있는 오류."""


@dataclass
class Page:
    url: str
    raw: bytes = b''
    etag: str = ''
    modified: str = ''
    unchanged: bool = False


@dataclass
class Post:
    link: str
    title: str
    summary: str
    published: int | None
    categories: list = default(default_factory=list)
    sponsored: bool = False
    boards: list = default(default_factory=list)  # 올릴 메뉴. 비어 있으면 피드에만 보인다.


@dataclass
class Feed:
    url: str
    name: str
    home: str
    posts: list
    page: Page


def address(url):
    p = urlsplit(url)
    if (len(url) > 2048 or '\\' in url or p.scheme not in ('http', 'https')
            or not p.hostname or p.username is not None or p.port not in (None, 80, 443)):
        raise ValueError('허용하지 않는 주소')
    return p


def download(url, etag='', modified=''):
    deadline = time.monotonic() + DEADLINE
    for _ in range(5):
        p = address(url)
        secure = p.scheme == 'https'
        port = p.port or (443 if secure else 80)
        host = p.hostname.encode('idna').decode()
        # 확인한 공인 IPv4 주소로만 연결해, 내부 네트워크로 우회하는 요청을 막는다.
        ip = socket.getaddrinfo(host, port, socket.AF_INET, socket.SOCK_STREAM)[0][4][0]
        addr = ipaddress.ip_address(ip)
        if not addr.is_global or addr.is_multicast:
            raise ValueError('내부 네트워크 주소')
        cls = http.client.HTTPSConnection if secure else http.client.HTTPConnection
        with closing(cls(host, port, timeout=8)) as conn:
            conn._create_connection = lambda *a, **kw: socket.create_connection((ip, port), 8)
            headers = {'User-Agent': 'BookMark/1.0 (RSS reader)', 'Accept-Encoding': 'identity'}
            if etag:
                headers['If-None-Match'] = etag
            if modified:
                headers['If-Modified-Since'] = modified
            path = p._replace(scheme='', netloc='', fragment='').geturl() or '/'
            conn.request('GET', path, headers=headers)
            res = conn.getresponse()
            if res.status in (301, 302, 303, 307, 308):
                url = urljoin(url, res.getheader('Location') or '')
                continue
            if res.status == 304 and (etag or modified):
                return Page(url, etag=etag, modified=modified, unchanged=True)
            if res.status != 200:
                raise ValueError(f'HTTP {res.status}')
            raw = bytearray()
            while chunk := res.read(65536):
                raw += chunk
                if len(raw) > LIMIT:
                    raise ValueError('피드가 너무 큼')
                if time.monotonic() > deadline:
                    raise TimeoutError('응답이 너무 느림')
            return Page(url, bytes(raw), res.getheader('ETag') or '', res.getheader('Last-Modified') or '')
    raise ValueError('이동이 너무 많음')


class Plain(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.hidden = False

    def handle_starttag(self, tag, attrs):
        if tag in ('script', 'style'):
            self.hidden = True

    def handle_endtag(self, tag):
        if tag in ('script', 'style'):
            self.hidden = False

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def tidy(value):
    """일부 블로그는 &amp;middot;처럼 두 번 변환해 보내므로 한 번 더 푼다."""
    value = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]', '', html.unescape(value))
    return ' '.join(value.split())


def plain(value):
    parser = Plain()
    parser.feed(value)
    parser.close()
    return tidy(' '.join(parser.parts))


def field(node, *keys):
    for k in keys:
        child = node.find('{*}' + k)
        if child is not None:
            return ' '.join(child.itertext()).strip()
    return ''


def timestamp(value):
    """발행일을 읽지 못하면 None. 지금 시각으로 바꾸면 오래된 글이 새 글처럼 보인다."""
    try:
        date = dt.datetime.fromisoformat(value)
    except ValueError:
        try:
            date = email.utils.parsedate_to_datetime(value)
        except (ValueError, TypeError, OverflowError):
            return None
    if date.tzinfo is None:
        date = date.replace(tzinfo=KST)
    try:
        return max(0, min(int(date.timestamp()), int(time.time())))
    except (ValueError, OverflowError, OSError):
        return None


def excerpt(desc, body):
    """최대 150자. 짧은 글 전체가 발췌로 실리지 않게 한다."""
    sample = desc or body
    limit = 150 if body and desc and desc != body and len(desc) < len(body) else min(150, len(sample) // 2)
    return sample[:limit].rstrip() + ('…' if limit and limit < len(sample) else '')


def looks_like_feed(raw):
    return bool(re.search(rb'<(rss|feed|rdf:RDF)[\s>]', raw[:5000]))


def tree(raw):
    if b'<!ENTITY' in raw or b'\0' in raw:
        raise ValueError('안전하지 않은 XML')
    head = re.match(rb'(?:\xef\xbb\xbf)?\s*<\?xml[^>]*?encoding\s*=\s*["\']([\w.-]+)["\'][^>]*\?>', raw)
    if head and head[1].lower() in (b'euc-kr', b'cp949', b'ms949', b'ks_c_5601-1987', b'ksc5601'):
        return ET.fromstring(raw[head.end():].decode('cp949', 'replace'))
    return ET.fromstring(raw.lstrip())


def web_link(node, base):
    for e in node.findall('{*}link'):
        href = (e.get('href') or e.text or '').strip()
        if href and e.get('rel', 'alternate') == 'alternate':
            try:
                url = urljoin(base, href)
                address(url)
                return url
            except ValueError:
                continue
    return ''


def parse(page):
    root = tree(page.raw)
    channel = root if root.tag.split('}')[-1] == 'feed' else root.find('{*}channel')
    if channel is None:
        raise ValueError('RSS가 아님')
    host = urlsplit(page.url).hostname
    home = web_link(channel, page.url) or urljoin(page.url, '/')
    if host.endswith('velog.io') and '/@' in page.url:
        home = 'https://velog.io/@' + page.url.split('/@')[1].split('/')[0]
    elif host == 'rss.blog.naver.com':
        home = 'https://blog.naver.com/' + urlsplit(page.url).path.strip('/').removesuffix('.xml')
    posts = {}
    for item in (root.findall('.//{*}item') + root.findall('{*}entry'))[:100]:
        link = web_link(item, page.url)
        title = tidy(field(item, 'title'))[:240]
        if not link or not title:
            continue
        desc, body = plain(field(item, 'summary', 'description')), plain(field(item, 'encoded', 'content'))
        categories = [tidy(e.get('term') or e.text or '')[:60] for e in item.findall('{*}category')]
        posts.setdefault(key(link), Post(
            link, title, excerpt(desc, body), timestamp(field(item, 'published', 'pubDate', 'date', 'updated')),
            list(dict.fromkeys(c for c in categories if c)),
            bool(SPONSORED.search(f'{title} {desc[:300]} {body[:300]} {desc[-300:]} {body[-300:]}'))))
    return Feed(page.url, tidy(field(channel, 'title'))[:90] or host, home, list(posts.values()), page)


def key(url):
    """http/https, www, 끝의 /처럼 같은 곳을 가리키는 차이를 없앤 비교용 주소."""
    p = urlsplit(url)
    host = (p.hostname or '').removeprefix('www.')
    if host in ('v2.velog.io', 'v3.velog.io'):
        host = 'velog.io'
    return host + p.path.rstrip('/') + ('?' + p.query if p.query else '')


def blog_keys(feed_url, home):
    """같은 블로그인지, 차단된 블로그인지 비교할 주소 목록."""
    keys = [key(feed_url)]
    p = urlsplit(home)
    if (p.hostname or '').removeprefix('www.') not in SHARED or p.path.strip('/'):
        keys.append(key(home))
    return list(dict.fromkeys(keys))


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.found = []

    def handle_starttag(self, tag, attrs):
        a = {k: v or '' for k, v in attrs}
        if (tag == 'link' and a.get('type', '').lower() in ('application/rss+xml', 'application/atom+xml')
                and a.get('href') and not re.search(r'comment|댓글', a['href'] + a.get('title', ''), re.I)):
            self.found.append(a['href'])


def known(url):
    """주소 규칙이 알려진 플랫폼의 RSS 주소."""
    p = urlsplit(url)
    host, first = p.hostname.removeprefix('www.'), p.path.strip('/').split('/')[0]
    if host == 'velog.io' and first.startswith('@'):
        return ['https://v3.velog.io/rss/' + first]
    if host in ('blog.naver.com', 'm.blog.naver.com'):
        name = parse_qs(p.query).get('blogId', [first])[0]
        return [f'https://rss.blog.naver.com/{name}.xml'] if re.fullmatch(r'[\w-]+', name) else []
    if host.endswith('.tistory.com'):
        return [f'https://{host}/rss']
    return []


def find(url):
    """블로그 주소나 RSS 주소를 받아 피드를 읽는다."""
    url = url.strip()
    if '://' not in url:
        url = 'https://' + url
    try:
        address(url)
        candidates = known(url)
    except ValueError:
        raise FeedError('블로그 주소를 다시 확인해 주세요. 예: https://example.tistory.com') from None
    for candidate in candidates:
        if feed := attempt(candidate):
            return feed
    try:
        page = download(url)
    except (OSError, ValueError, http.client.HTTPException):
        raise FeedError('블로그에 연결하지 못했어요. 주소가 맞는지, 공개된 블로그인지 확인해 주세요.') from None
    if looks_like_feed(page.raw):
        try:
            return parse(page)
        except (ValueError, ET.ParseError):
            raise FeedError('RSS를 찾았지만 형식이 잘못되어 읽지 못했어요.') from None
    links = Links()
    links.feed(page.raw.decode('utf-8', 'replace'))
    guesses = [urljoin(page.url, href) for href in links.found[:3]]
    if not guesses:
        guesses = [urljoin(page.url, path) for path in ('/rss', '/feed', '/rss.xml', '/feed.xml', '/atom.xml')]
    for candidate in guesses:
        if feed := attempt(candidate):
            return feed
    raise FeedError('이 블로그에서 RSS를 찾지 못했어요. 블로그 설정에서 RSS가 공개되어 있는지 확인하거나 RSS 주소를 직접 넣어 주세요.')


def attempt(url):
    try:
        page = download(url)
        return parse(page) if looks_like_feed(page.raw) else None
    except (OSError, ValueError, ET.ParseError, http.client.HTTPException):
        return None


def gone(link):
    """원본 글이 없어졌는지. 접속 실패처럼 알 수 없는 경우는 있는 것으로 본다."""
    # 네이버 PC 주소는 없는 글에도 200을 돌려주므로 모바일 주소로 묻는다.
    link = re.sub(r'^(https?://)blog\.naver\.com/', r'\1m.blog.naver.com/', link)
    try:
        download(link)
    except ValueError as e:
        return str(e) in ('HTTP 404', 'HTTP 410')
    except (OSError, http.client.HTTPException):
        return False
    return False


def rules(terms, board=''):
    """(분류나 단어, 메뉴) 짝 목록. 메뉴 없이 글자만 있으면 블로그의 메뉴를 쓴다."""
    return [(t, board) if isinstance(t, str) else (t[0], t[1]) for t in terms]


def choose(posts, mode, terms, board=''):
    """블로거가 고른 방식으로 올릴 글만 남기고, 글마다 올릴 메뉴를 정한다."""
    chosen = []
    for post in posts:
        if mode == 'all':
            menus = [board]
        elif mode == 'category':
            menus = [m for t, m in rules(terms, board) if t in post.categories]
        else:
            title = post.title.casefold()
            menus = [m for t, m in rules(terms, board) if t.casefold() in title]
        if menus:
            chosen.append(replace(post, boards=list(dict.fromkeys(m for m in menus if m))))
    return chosen
