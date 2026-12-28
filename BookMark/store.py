"""PostgreSQL(Supabase) 저장소. 웹 서버, 수집기, 운영자 명령이 함께 씁니다."""
import atexit
import hmac
import json
import os
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

import feeds

HALF_HOUR = 1800
# 올라갈 글이 이만큼 되어야 전체 모음에 공개한다. 그보다 적으면 내 서재에만 둔다.
PUBLIC_POSTS = 4
# 글을 올릴 수 있는 메뉴. 빈 값은 책 글(피드에만 보임)이다.
BOARDS = {'talk': '북토크', 'author': '작가만남', 'club': '독서모임', 'curation': '큐레이션', 'craft': '창작체험'}
TABLES = ('blogs', 'blog_keys', 'posts', 'clicks', 'blocks', 'hits', 'shelf', 'feedback', 'logins', 'saved', 'members')
SCHEMA = """
CREATE TABLE IF NOT EXISTS blogs(
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY, feed TEXT NOT NULL, home TEXT NOT NULL, name TEXT NOT NULL,
  status TEXT NOT NULL CHECK(status IN ('public','pending','private')),
  mode TEXT NOT NULL CHECK(mode IN ('all','category','keyword')), terms TEXT NOT NULL,
  checked BIGINT NOT NULL, next_check BIGINT NOT NULL, fails INTEGER NOT NULL DEFAULT 0,
  error TEXT NOT NULL DEFAULT '', etag TEXT NOT NULL DEFAULT '', modified TEXT NOT NULL DEFAULT '',
  board TEXT NOT NULL DEFAULT '', owner TEXT NOT NULL DEFAULT '', registrant TEXT NOT NULL DEFAULT '', held INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS blog_keys(
  key TEXT PRIMARY KEY, blog BIGINT NOT NULL REFERENCES blogs(id) ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS posts(
  key TEXT PRIMARY KEY, blog BIGINT NOT NULL REFERENCES blogs(id) ON DELETE CASCADE,
  link TEXT NOT NULL, title TEXT NOT NULL, summary TEXT NOT NULL, published BIGINT,
  seen BIGINT NOT NULL, sponsored INTEGER NOT NULL, hidden INTEGER NOT NULL DEFAULT 0,
  boards TEXT NOT NULL DEFAULT '', categories TEXT, off INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS recent ON posts(published DESC);
CREATE TABLE IF NOT EXISTS clicks(
  post TEXT NOT NULL REFERENCES posts(key) ON DELETE CASCADE, day TEXT NOT NULL,
  count INTEGER NOT NULL, PRIMARY KEY(post, day));
CREATE TABLE IF NOT EXISTS blocks(key TEXT PRIMARY KEY, day TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS hits(who TEXT NOT NULL, expires DOUBLE PRECISION NOT NULL);
CREATE INDEX IF NOT EXISTS hits_who ON hits(who, expires);
CREATE TABLE IF NOT EXISTS shelf(
  owner TEXT NOT NULL, blog BIGINT NOT NULL REFERENCES blogs(id) ON DELETE CASCADE, PRIMARY KEY(owner, blog));
CREATE TABLE IF NOT EXISTS feedback(
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY, owner TEXT NOT NULL, kind TEXT NOT NULL, body TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'new', reply TEXT NOT NULL DEFAULT '', created BIGINT NOT NULL,
  replied BIGINT NOT NULL DEFAULT 0, seen INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS logins(login TEXT PRIMARY KEY, owner TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS saved(
  id BIGINT GENERATED ALWAYS AS IDENTITY, owner TEXT NOT NULL, post TEXT NOT NULL, link TEXT NOT NULL, name TEXT NOT NULL,
  title TEXT NOT NULL, summary TEXT NOT NULL, published BIGINT, sponsored INTEGER NOT NULL, boards TEXT NOT NULL,
  folder TEXT NOT NULL, PRIMARY KEY(owner, post));
CREATE TABLE IF NOT EXISTS members(owner TEXT PRIMARY KEY, suspended INTEGER NOT NULL DEFAULT 0, shelf_limit INTEGER);
"""
SHOWN = 'posts.hidden=0 AND posts.off=0 AND posts.published IS NOT NULL'
# 전체 모음과 RSS에 보이는 글
VISIBLE = f"{SHOWN} AND blogs.status='public'"
ON_SHELF = f'{SHOWN} AND blogs.id IN (SELECT blog FROM shelf WHERE owner=%(who)s)'


ENV_FILE = Path(__file__).parent / '.env'


def address():
    if found := os.getenv('DATABASE_URL'):
        return found
    if ENV_FILE.is_file():
        # 메모장이 붙이는 BOM이 있어도 읽는다.
        for line in ENV_FILE.read_text(encoding='utf-8-sig').splitlines():
            name, _, value = line.partition('=')
            if name.strip() == 'DATABASE_URL' and (value := value.strip().strip('"\'')):
                return value
    raise SystemExit('DATABASE_URL이 없습니다. 환경 변수나 .env 파일에 PostgreSQL 접속 주소를 넣어 주세요.')


_pools = {}
_pools_lock = threading.Lock()


def pool():
    """접속 주소마다 하나씩 두고 연결을 다시 쓴다."""
    url = address()
    with _pools_lock:
        if url not in _pools:
            # 준비된 문장을 쓰지 않아야 Supabase의 연결 중계(pooler)에서도 안전하다.
            # Vercel은 요청이 없으면 함수를 멈추므로 연결을 미리 잡아 두지 않는다.
            _pools[url] = ConnectionPool(url, min_size=0 if os.getenv('VERCEL') else 1, max_size=5, max_idle=60, open=True,
                                         kwargs={'row_factory': dict_row, 'prepare_threshold': None},
                                         check=ConnectionPool.check_connection)
        return _pools[url]


@atexit.register
def close():
    with _pools_lock:
        while _pools:
            _pools.popitem()[1].close()


@contextmanager
def connect():
    """끝까지 성공하면 저장하고, 중간에 오류가 나면 모두 되돌린다."""
    with pool().connection() as db:
        yield db


def lock(db):
    """등록처럼 겹치면 안 되는 작업은 이 거래가 끝날 때까지 한 번에 하나만 한다."""
    db.execute("SELECT pg_advisory_xact_lock(hashtext(current_schema() || ':bookmark'))")


def init():
    with connect() as db:
        lock(db)
        # 새로 생긴 테이블이 있으면 예전에 만든 DB에도 채운다.
        if any(db.execute('SELECT to_regclass(%s) AS found', (t,)).fetchone()['found'] is None for t in TABLES):
            db.execute(SCHEMA)
            # Supabase의 공개 API로는 읽지도 지우지도 못하게 RLS를 켜고 정책은 두지 않는다.
            for table in TABLES:
                db.execute(f'ALTER TABLE {table} ENABLE ROW LEVEL SECURITY')
        # 예전에 만든 blogs에는 주인 칸이 없다. 늘 ALTER하면 켤 때마다 테이블이 잠기므로 없을 때만 더한다.
        if not db.execute("SELECT 1 FROM information_schema.columns WHERE table_schema=current_schema() "
                          "AND table_name='blogs' AND column_name='owner'").fetchone():
            db.execute("ALTER TABLE blogs ADD COLUMN owner TEXT NOT NULL DEFAULT ''")
        if not db.execute("SELECT 1 FROM information_schema.columns WHERE table_schema=current_schema() "
                          "AND table_name='blogs' AND column_name='registrant'").fetchone():
            db.execute("ALTER TABLE blogs ADD COLUMN registrant TEXT NOT NULL DEFAULT ''")
        if not db.execute("SELECT 1 FROM information_schema.columns WHERE table_schema=current_schema() "
                          "AND table_name='blogs' AND column_name='held'").fetchone():
            db.execute('ALTER TABLE blogs ADD COLUMN held INTEGER NOT NULL DEFAULT 0')
        # 예전 blogs는 private 상태를 받지 않는다.
        if not db.execute("SELECT 1 FROM pg_constraint WHERE conrelid='blogs'::regclass AND conname='blogs_status_check' "
                          "AND pg_get_constraintdef(oid) LIKE '%%private%%'", ()).fetchone():
            db.execute("ALTER TABLE blogs DROP CONSTRAINT IF EXISTS blogs_status_check, "
                       "ADD CONSTRAINT blogs_status_check CHECK(status IN ('public','pending','private'))")


def today():
    return time.strftime('%Y-%m-%d')


def interval(feed):
    return HALF_HOUR * (2 if len(feed.page.raw) > 500_000 else 1)


def pack(boards):
    """메뉴 목록을 ',talk,club,'처럼 저장한다."""
    return f",{','.join(boards)}," if boards else ''


def unpack(value):
    return list(dict.fromkeys(b for b in (value or '').split(',') if b))


def _marks(items):
    return ','.join(['%s'] * len(items))


def allow(name, who, count, seconds):
    """남용을 막는 횟수 제한. 접속 주소는 알아볼 수 없게 바꿔 두고 기간이 지나면 지운다."""
    salt = os.getenv('SESSION_SECRET') or address()
    who = hmac.new(salt.encode(), f'{name} {who}'.encode(), 'sha256').hexdigest()
    now = time.time()
    with connect() as db:
        db.execute('SELECT pg_advisory_xact_lock(hashtext(%s))', (who,))
        db.execute('DELETE FROM hits WHERE expires<=%s', (now,))
        if db.execute('SELECT count(*) AS n FROM hits WHERE who=%s', (who,)).fetchone()['n'] >= count:
            return False
        db.execute('INSERT INTO hits VALUES(%s,%s)', (who, now + seconds))
        return True


def forget_expired():
    """기간이 지난 접속 기록을 지운다. 방문이 없어도 지워지도록 수집할 때 부른다."""
    with connect() as db:
        db.execute('DELETE FROM hits WHERE expires<=%s', (time.time(),))


def blocked(db, feed):
    keys = feeds.blog_keys(feed.url, feed.home)
    return db.execute(f'SELECT 1 FROM blocks WHERE key IN ({_marks(keys)})', keys).fetchone() is not None


def existing(db, feed):
    """같은 블로그가 다른 주소로 이미 등록되어 있으면 그 블로그를 돌려준다."""
    keys = feeds.blog_keys(feed.url, feed.home)
    row = db.execute(f'SELECT blogs.* FROM blog_keys JOIN blogs ON blogs.id=blog '
                     f'WHERE key IN ({_marks(keys)})', keys).fetchone()
    links = [feeds.key(p.link) for p in feed.posts]
    if row or not links:
        return row
    return db.execute(f'SELECT blogs.* FROM posts JOIN blogs ON blogs.id=blog '
                      f'WHERE posts.key IN ({_marks(links)})', links).fetchone()


def save_posts(db, blog, posts, first):
    now = int(time.time())
    for p in posts:
        # 등록할 때 이미 있던 글에 발행일이 없으면 비워 두고, 나중에 나타난 글은 처음 본 시각을 쓴다.
        published = p.published if p.published is not None or first else now
        db.execute("""INSERT INTO posts(key,blog,link,title,summary,published,seen,sponsored,boards,categories) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT(key) DO UPDATE SET link=excluded.link,title=excluded.title,summary=excluded.summary,
            sponsored=excluded.sponsored,boards=excluded.boards,categories=excluded.categories,off=0 WHERE posts.blog=excluded.blog""",
                   (feeds.key(p.link), blog, p.link, p.title, p.summary, published, now, int(p.sponsored), pack(p.boards),
                    json.dumps(p.categories, ensure_ascii=False)))


def register(feed, mode, terms, board='', who=None):
    """등록 결과를 'public'(바로 공개) 또는 'pending'(내 서재에만)으로 돌려준다."""
    chosen = feeds.choose(feed.posts, mode, terms, board)
    status = 'public' if len(chosen) >= PUBLIC_POSTS else 'pending'
    with connect() as db:
        lock(db)
        if blocked(db, feed):
            raise feeds.FeedError('글쓴이의 요청 등으로 수집하지 않는 블로그예요.')
        readers = []
        found = existing(db, feed)
        if found and found['status'] != 'private':
            raise feeds.FeedError('이미 등록된 블로그예요.')
        if who:
            check_room(db, who, found and found['id'])
        if found:
            # 남이 주소로 담아 둔 블로그를 글쓴이가 등록하면, 글쓴이의 규칙으로 새로 만들고 담은 사람은 그대로 둔다.
            readers = [r['owner'] for r in db.execute('SELECT owner FROM shelf WHERE blog=%s', (found['id'],))]
            db.execute('DELETE FROM blogs WHERE id=%s', (found['id'],))
        blog = insert(db, feed, status, mode, terms, board, chosen)
        db.execute('UPDATE blogs SET registrant=%s WHERE id=%s', (who or '', blog))
        for reader in [*readers, who]:
            if reader:
                keep(db, reader, blog)
    return status


def insert(db, feed, status, mode, terms, board, chosen):
    now = int(time.time())
    blog = db.execute('INSERT INTO blogs(feed,home,name,status,mode,terms,checked,next_check,etag,modified,board) '
                      'VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id',
                      (feed.url, feed.home, feed.name, status, mode, json.dumps(terms, ensure_ascii=False),
                       now, now + interval(feed), feed.page.etag, feed.page.modified, board)).fetchone()['id']
    db.cursor().executemany('INSERT INTO blog_keys VALUES(%s,%s)', [(k, blog) for k in feeds.blog_keys(feed.url, feed.home)])
    save_posts(db, blog, chosen, first=True)
    return blog


def add(feed, who):
    """주소로 서재에 담는다. 글쓴이가 등록하지 않은 블로그는 담은 사람에게만 보인다."""
    with connect() as db:
        lock(db)
        if blocked(db, feed):
            raise feeds.FeedError('글쓴이의 요청 등으로 수집하지 않는 블로그예요.')
        found = existing(db, feed)
        check_room(db, who, found and found['id'])
        if found:
            keep(db, who, found['id'])
            return found['name']
        if not feed.posts:
            raise feeds.FeedError('RSS에 공개된 글이 없어요.')
        keep(db, who, insert(db, feed, 'private', 'all', [], '', feeds.choose(feed.posts, 'all', [], '')))
    return feed.name


def shelf_limit():
    return int(os.getenv('SHELF_LIMIT') or 200)


def members():
    """블로그를 담았거나 등록한 회원과, 담은 수와 등록한(주인인) 블로그 이름."""
    with connect() as db:
        rows = db.execute(
            'SELECT who, (SELECT count(*) FROM shelf WHERE owner=who) AS shelf,'
            ' ARRAY(SELECT name FROM blogs WHERE owner=who OR registrant=who ORDER BY id) AS blogs,'
            ' EXISTS(SELECT 1 FROM members WHERE owner=who AND suspended=1) AS suspended,'
            ' (SELECT shelf_limit FROM members WHERE owner=who) AS own_limit '
            "FROM (SELECT owner AS who FROM shelf UNION SELECT registrant FROM blogs UNION SELECT owner FROM blogs UNION SELECT owner FROM members) AS found "
            "WHERE who<>'' ORDER BY shelf DESC, who").fetchall()
    return [{**r, 'limit': shelf_limit() if r['own_limit'] is None else r['own_limit']} for r in rows]


def suspend(who, suspended):
    with connect() as db:
        lock(db)
        db.execute('INSERT INTO members(owner,suspended) VALUES(%s,%s) ON CONFLICT(owner) DO UPDATE SET suspended=excluded.suspended',
                   (who, int(suspended)))


def set_limit(who, limit):
    """limit이 None이면 모두에게 정한 한도를 따른다."""
    with connect() as db:
        lock(db)
        db.execute('INSERT INTO members(owner,shelf_limit) VALUES(%s,%s) ON CONFLICT(owner) DO UPDATE SET shelf_limit=excluded.shelf_limit',
                   (who, limit))


def check_room(db, who, blog_id):
    """이용이 정지됐거나 서재가 가득 찼으면 거절한다. 가득 차도 이미 담은 블로그는 괜찮다."""
    if db.execute('SELECT 1 FROM members WHERE owner=%s AND suspended=1', (who,)).fetchone():
        raise feeds.FeedError('운영자가 블로그 가져오기를 정지했어요. 내 블로그 창의 의견으로 문의해 주세요.')
    row = db.execute('SELECT count(*) AS n, bool_or(blog=%s) AS kept FROM shelf WHERE owner=%s', (blog_id, who)).fetchone()
    own_limit = db.execute('SELECT shelf_limit FROM members WHERE owner=%s', (who,)).fetchone()
    limit = shelf_limit() if not own_limit or own_limit['shelf_limit'] is None else own_limit['shelf_limit']
    if row['n'] >= limit and not row['kept']:
        raise feeds.FeedError(f'내 서재에는 {limit}곳까지 담을 수 있어요.')


def keep(db, who, blog_id):
    """서재에 담는다. 이미 담았으면 그대로 둔다."""
    db.execute('INSERT INTO shelf VALUES(%s,%s) ON CONFLICT DO NOTHING', (who, blog_id))


def drop(who, blog_id):
    with connect() as db:
        lock(db)
        db.execute('DELETE FROM shelf WHERE owner=%s AND blog=%s', (who, blog_id))
        # 비공개 블로그는 담은 사람이 없으면 모을 이유가 없다.
        db.execute("DELETE FROM blogs WHERE id=%s AND status='private' AND NOT EXISTS(SELECT 1 FROM shelf WHERE blog=blogs.id)",
                   (blog_id,))


def member(login):
    """이 로그인이 어느 회원의 것인지. 연결한 적이 없으면 로그인 그 자체가 회원이다."""
    with connect() as db:
        row = db.execute('SELECT owner FROM logins WHERE login=%s', (login,)).fetchone()
    return row['owner'] if row else login


def link(login, who):
    """login의 회원을 who 회원에 합친다. 서재, 블로그, 의견과 이미 연결한 다른 로그인도 함께 옮긴다."""
    with connect() as db:
        lock(db)
        row = db.execute('SELECT owner FROM logins WHERE login=%s', (login,)).fetchone()
        old = row['owner'] if row else login
        db.execute('UPDATE logins SET owner=%s WHERE owner=%s', (who, old))
        db.execute('INSERT INTO logins VALUES(%s,%s) ON CONFLICT DO NOTHING', (old, who))
        db.execute('INSERT INTO shelf SELECT %s::text,blog FROM shelf WHERE owner=%s ON CONFLICT DO NOTHING', (who, old))
        db.execute('DELETE FROM shelf WHERE owner=%s', (old,))
        # 양쪽에서 저장한 글은 지금 계정의 것을 남긴다.
        db.execute('DELETE FROM saved WHERE owner=%s AND post IN (SELECT post FROM saved WHERE owner=%s)', (old, who))
        db.execute('UPDATE saved SET owner=%s WHERE owner=%s', (who, old))
        db.execute('UPDATE blogs SET owner=%s WHERE owner=%s', (who, old))
        db.execute('UPDATE blogs SET registrant=%s WHERE registrant=%s', (who, old))
        db.execute('UPDATE feedback SET owner=%s WHERE owner=%s', (who, old))
        # 정지는 합쳐도 풀리지 않고, 개인별 한도는 큰 쪽을 따른다.
        db.execute('INSERT INTO members SELECT %s::text,suspended,shelf_limit FROM members WHERE owner=%s '
                   'ON CONFLICT(owner) DO UPDATE SET suspended=greatest(members.suspended,excluded.suspended),'
                   'shelf_limit=greatest(members.shelf_limit,excluded.shelf_limit)', (who, old))
        db.execute('DELETE FROM members WHERE owner=%s', (old,))


def connected(who):
    """who 회원에 연결한 로그인. 회원 자신은 빼고 돌려준다."""
    with connect() as db:
        return [r['login'] for r in db.execute('SELECT login FROM logins WHERE owner=%s ORDER BY login', (who,))]


def unlink(login, who):
    with connect() as db:
        lock(db)
        db.execute('DELETE FROM logins WHERE login=%s AND owner=%s', (login, who))


def holdings(login):
    """이 로그인의 회원이 가진 자료 수. 합치기 전에 보여준다."""
    who = member(login)
    with connect() as db:
        return db.execute('SELECT (SELECT count(*) FROM shelf WHERE owner=%(who)s) AS shelf,'
                          '(SELECT count(*) FROM blogs WHERE owner=%(who)s) AS blogs,'
                          '(SELECT count(*) FROM feedback WHERE owner=%(who)s) AS feedback', dict(who=who)).fetchone()


def write_feedback(who, kind, body):
    with connect() as db:
        db.execute('INSERT INTO feedback(owner,kind,body,created) VALUES(%s,%s,%s,%s)', (who, kind, body, int(time.time())))


def my_feedback(who):
    with connect() as db:
        return db.execute('SELECT id,kind,body,status,reply,created FROM feedback WHERE owner=%s ORDER BY id DESC',
                          (who,)).fetchall()


def delete_feedback(who, number):
    with connect() as db:
        db.execute('DELETE FROM feedback WHERE id=%s AND owner=%s', (number, who))


def all_feedback():
    """답을 기다리는 것부터. 누가 썼는지는 로그인한 곳만 알려준다."""
    with connect() as db:
        rows = db.execute("SELECT id,kind,body,status,reply,created,split_part(owner,':',1) AS from FROM feedback "
                          "ORDER BY reply<>'', id DESC LIMIT 200")
        return rows.fetchall()


def answer_feedback(number, status, reply):
    """답글이 새로 달리거나 상태가 바뀌면 작성자에게 새 소식으로 알린다. 없는 의견이면 False."""
    with connect() as db:
        return db.execute('UPDATE feedback SET status=%s,reply=%s,replied=%s,seen=0 WHERE id=%s',
                          (status, reply, int(time.time()), number)).rowcount > 0


def news(who):
    with connect() as db:
        return db.execute('SELECT 1 FROM feedback WHERE owner=%s AND seen=0 LIMIT 1', (who,)).fetchone() is not None


def saw(who):
    with connect() as db:
        db.execute('UPDATE feedback SET seen=1 WHERE owner=%s', (who,))


def managed():
    """운영자 화면의 블로그 목록. 내 서재에만 두었거나 보이는 글이 없는 블로그도 나온다."""
    with connect() as db:
        rows = db.execute(
            "SELECT blogs.id,name,home,status,held,string_agg(boards, ',') AS boards,count(posts.key) AS total,"
            'max(published) AS latest FROM blogs LEFT JOIN posts ON blog=blogs.id AND hidden=0 AND off=0 '
            'AND published IS NOT NULL GROUP BY blogs.id ORDER BY latest DESC NULLS LAST, blogs.id')
        blogs = [{**r, 'boards': unpack(r['boards'])} for r in map(dict, rows)]
        return blogs


def settings(blog_id):
    """블로그의 현재 규칙과, 분류를 저장해 둔 글. 없는 블로그면 None."""
    with connect() as db:
        row = db.execute('SELECT * FROM blogs WHERE id=%s', (blog_id,)).fetchone()
        if not row:
            return None
        posts = [feeds.Post(p['link'], p['title'], p['summary'], p['published'], json.loads(p['categories']))
                 for p in db.execute('SELECT * FROM posts WHERE blog=%s AND categories IS NOT NULL', (blog_id,))]
    return {**dict(row), 'terms': feeds.rules(json.loads(row['terms']), row['board']), 'posts': posts}


def own(blog_id, who):
    """블로그에 글을 올릴 수 있는 사람이 주인이므로, 새로 확인된 사람으로 바꾼다."""
    with connect() as db:
        db.execute('UPDATE blogs SET owner=%s WHERE id=%s', (who, blog_id))


def owned(who):
    with connect() as db:
        return db.execute('SELECT id,name,home,status FROM blogs WHERE owner=%s ORDER BY id', (who,)).fetchall()


def unverified(who):
    """who가 등록했지만 아직 주인이 확인되지 않은 블로그."""
    with connect() as db:
        return db.execute("SELECT id,name,home,status FROM blogs WHERE registrant=%s AND owner='' ORDER BY id", (who,)).fetchall()


def leave(who, remove_blogs):
    """탈퇴한 회원의 자료를 지운다."""
    with connect() as db:
        lock(db)
        if remove_blogs:
            for row in db.execute('SELECT id FROM blogs WHERE owner=%s', (who,)).fetchall():
                unsave_blog(db, row['id'])
            db.execute('DELETE FROM blogs WHERE owner=%s', (who,))
        db.execute("UPDATE blogs SET owner='' WHERE owner=%s", (who,))
        db.execute("UPDATE blogs SET registrant='' WHERE registrant=%s", (who,))
        db.execute('DELETE FROM shelf WHERE owner=%s', (who,))
        # 비공개 블로그는 담은 사람이 없으면 모을 이유가 없다.
        db.execute("DELETE FROM blogs WHERE status='private' AND NOT EXISTS(SELECT 1 FROM shelf WHERE blog=blogs.id)")
        db.execute('DELETE FROM feedback WHERE owner=%s', (who,))
        db.execute('DELETE FROM saved WHERE owner=%s', (who,))
        db.execute('DELETE FROM members WHERE owner=%s', (who,))
        db.execute('DELETE FROM logins WHERE owner=%s', (who,))


def owns(blog_id, who):
    with connect() as db:
        return db.execute('SELECT 1 FROM blogs WHERE id=%s AND owner=%s', (blog_id, who)).fetchone() is not None


def unsave_blog(db, blog_id):
    """지우는 블로그의 글은 저장해 둔 것도 지운다."""
    db.execute('DELETE FROM saved WHERE post IN (SELECT key FROM posts WHERE blog=%s)', (blog_id,))


def hold(blog_id):
    """전체 모음에서만 내린다. 글은 지우지 않아 담아 둔 사람의 서재에는 남는다."""
    with connect() as db:
        db.execute("UPDATE blogs SET status='pending',held=1 WHERE id=%s", (blog_id,))


def release(blog_id):
    """운영자가 내렸던 블로그를 다시 공개한다. 내린 적이 없는 블로그는 건드리지 않는다."""
    with connect() as db:
        db.execute("UPDATE blogs SET status='public',held=0 WHERE id=%s AND held=1", (blog_id,))


def remove(blog_id):
    """글쓴이가 스스로 내린다. 글과 클릭 기록도 함께 지워진다."""
    with connect() as db:
        unsave_blog(db, blog_id)
        db.execute('DELETE FROM blogs WHERE id=%s', (blog_id,))


def block(blog_id):
    """블로그와 글 정보를 지우고 다시 등록하지 못하게 막는다. 없는 블로그면 False."""
    with connect() as db:
        lock(db)
        db.execute('INSERT INTO blocks SELECT key,%s::text FROM blog_keys WHERE blog=%s ON CONFLICT DO NOTHING',
                   (today(), blog_id))
        unsave_blog(db, blog_id)
        return db.execute('DELETE FROM blogs WHERE id=%s', (blog_id,)).rowcount > 0



def update(blog_id, feed, mode, terms, board):
    """메뉴 규칙을 바꾸고 모아 둔 글에도 적용한다. 빠지는 글은 지우지 않고 가려 둔다."""
    with connect() as db:
        # 다음 수집 때 피드를 처음부터 다시 읽도록 etag와 modified를 비운다.
        if not db.execute("UPDATE blogs SET mode=%s,terms=%s,board=%s,etag='',modified='' WHERE id=%s",
                          (mode, json.dumps(terms, ensure_ascii=False), board, blog_id)).rowcount:
            return
        for row in db.execute('SELECT * FROM posts WHERE blog=%s AND categories IS NOT NULL', (blog_id,)).fetchall():
            post = feeds.Post(row['link'], row['title'], row['summary'], row['published'], json.loads(row['categories']))
            chosen = feeds.choose([post], mode, terms, board)
            db.execute('UPDATE posts SET off=%s,boards=%s WHERE key=%s',
                       (int(not chosen), pack(chosen[0].boards) if chosen else '', row['key']))
        save_posts(db, blog_id, feeds.choose(feed.posts, mode, terms, board), first=True)
        publish_if_ready(db, blog_id)


def due():
    with connect() as db:
        return db.execute('SELECT * FROM blogs WHERE next_check<=%s ORDER BY next_check', (time.time(),)).fetchall()


def refreshed(blog, feed):
    """feed가 None이면 바뀐 내용이 없다는 뜻이다."""
    now = int(time.time())
    with connect() as db:
        if feed is None:
            db.execute("UPDATE blogs SET checked=%s,next_check=%s,fails=0,error='' WHERE id=%s",
                       (now, now + HALF_HOUR, blog['id']))
            return
        # 확인하는 사이에 운영자가 차단해 지웠다면 아무것도 저장하지 않는다.
        if not db.execute("UPDATE blogs SET name=%s,checked=%s,next_check=%s,fails=0,error='',etag=%s,modified=%s WHERE id=%s",
                          (feed.name, now, now + interval(feed), feed.page.etag, feed.page.modified,
                           blog['id'])).rowcount:
            return
        # 확인하는 사이에 메뉴를 고쳤을 수 있어 규칙은 다시 읽는다.
        rule = db.execute('SELECT mode,terms,board FROM blogs WHERE id=%s', (blog['id'],)).fetchone()
        save_posts(db, blog['id'], feeds.choose(feed.posts, rule['mode'], json.loads(rule['terms']), rule['board']), first=False)
        publish_if_ready(db, blog['id'])


def publish_if_ready(db, blog_id):
    """내 서재에만 있던 블로그에 보이는 글이 충분히 쌓이면 전체 모음에 공개한다.
    등록한 사람도 주인도 없는 블로그(예전에 옮겨 온 것)는 동의를 알 수 없어 그대로 둔다."""
    db.execute(f"UPDATE blogs SET status='public' WHERE id=%s AND status='pending' AND held=0 AND (registrant<>'' OR owner<>'') "
               f'AND (SELECT count(*) FROM posts WHERE blog=blogs.id AND {SHOWN})>=%s', (blog_id, PUBLIC_POSTS))


def failed(blog, error):
    now = int(time.time())
    fails = blog['fails'] + 1
    wait = min(HALF_HOUR * 2 ** min(fails, 6), 86400)
    with connect() as db:
        db.execute('UPDATE blogs SET next_check=%s,fails=%s,error=%s WHERE id=%s',
                   (now + wait, fails, str(error)[:200], blog['id']))


def posts(limit, board='', who=None):
    """who를 주면 그 사람의 서재, 아니면 전체 모음."""
    with connect() as db:
        rows = db.execute(
            f'SELECT link,title,summary,published,sponsored,name,boards FROM posts JOIN blogs ON blogs.id=blog '
            f"WHERE {ON_SHELF if who else VISIBLE} AND (%(board)s::text='' OR strpos(boards, ','||%(board)s::text||',')>0) "
            'ORDER BY published DESC, posts.key LIMIT %(limit)s', dict(board=board, limit=limit, who=who))
        return [{**r, 'boards': unpack(r['boards'])} for r in map(dict, rows)]


def blogs(who=None):
    with connect() as db:
        rows = db.execute(
            f"SELECT blogs.id,name,home,string_agg(boards, ',') AS boards,count(*) AS total,max(published) AS latest "
            f'FROM posts JOIN blogs ON blogs.id=blog WHERE {ON_SHELF if who else VISIBLE} '
            'GROUP BY blogs.id ORDER BY latest DESC NULLS LAST, blogs.id', dict(who=who))
        return [{**r, 'boards': unpack(r['boards'])} for r in map(dict, rows)]


def save(who, link, folder):
    """저장한 글은 블로그가 서재에서 빠져도 남도록 그때의 내용을 옮겨 둔다. 모은 적이 없는 글이면 False."""
    with connect() as db:
        return db.execute('INSERT INTO saved(owner,post,link,name,title,summary,published,sponsored,boards,folder) '
                   'SELECT %s::text,key,link,name,title,summary,published,sponsored,boards,%s::text '
                   'FROM posts JOIN blogs ON blogs.id=blog WHERE key=%s '
                   "AND (blogs.status='public' OR blogs.id IN (SELECT blog FROM shelf WHERE owner=%s)) "
                   'ON CONFLICT(owner,post) DO UPDATE SET folder=excluded.folder',
                   (who, folder, feeds.key(link), who)).rowcount > 0


def saved(who):
    """저장한 순서대로."""
    with connect() as db:
        rows = db.execute('SELECT link,title,summary,published,sponsored,name,boards,folder FROM saved '
                          'WHERE owner=%s ORDER BY id', (who,))
        return [{**r, 'boards': unpack(r['boards'])} for r in map(dict, rows)]


def unsave(who, link):
    with connect() as db:
        db.execute('DELETE FROM saved WHERE owner=%s AND post=%s', (who, feeds.key(link)))


def collected(link):
    """모은 글의 저장된 주소. 모은 적이 없으면 None."""
    with connect() as db:
        row = db.execute('SELECT link FROM posts WHERE key=%s', (feeds.key(link),)).fetchone()
    return row and row['link']


def hide(link):
    """목록에서 뺀다. 다시 수집해도 돌아오지 않는다."""
    with connect() as db:
        db.execute('UPDATE posts SET hidden=1 WHERE key=%s', (feeds.key(link),))
        db.execute('DELETE FROM saved WHERE post=%s', (feeds.key(link),))


def click(link):
    with connect() as db:
        db.execute(f"""INSERT INTO clicks SELECT posts.key,%s::text,1 FROM posts JOIN blogs ON blogs.id=blog
            WHERE posts.key=%s AND {VISIBLE} ON CONFLICT(post,day) DO UPDATE SET count=clicks.count+1""",
                   (today(), feeds.key(link)))
