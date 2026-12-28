"""운영자 명령.

python admin.py list                 등록된 블로그와 상태
python admin.py pending              확인을 기다리는 블로그와 고른 글
python admin.py approve 번호          블로그 공개
python admin.py hide 글주소           글 숨기기
python admin.py unhide 글주소         숨긴 글 다시 보이기
python admin.py block 번호            블로그와 글 정보를 지우고 다시 등록하지 못하게 막기
python admin.py blocks               차단 목록
python admin.py unblock 차단주소      차단 풀기 (blocks에 나온 그대로)
python admin.py errors               수집에 실패하고 있는 블로그
python admin.py clicks               최근 14일 동안 발행된 글의 클릭 수
"""
import sys
import time

import feeds
import store


def missing():
    raise SystemExit('해당하는 항목이 없습니다.')


def run(command, target=None):
    with store.connect() as db:
        def one(sql, *args):
            if not db.execute(sql, args).rowcount:
                missing()

        def number():
            return int(target) if target.isdigit() else missing()

        if command == 'list':
            for b in db.execute('SELECT blogs.*,count(posts.key) AS n FROM blogs LEFT JOIN posts ON blog=blogs.id GROUP BY blogs.id ORDER BY blogs.id'):
                print(b['id'], {'public': '공개', 'pending': '확인 대기', 'private': '서재 전용'}[b['status']], b['name'], b['home'], f"글 {b['n']}편", b['mode'], b['terms'], sep=' | ')
        elif command == 'pending':
            for b in db.execute("SELECT * FROM blogs WHERE status='pending' ORDER BY id").fetchall():
                print(b['id'], b['name'], b['home'], b['mode'], b['terms'], sep=' | ')
                for p in db.execute('SELECT title,link FROM posts WHERE blog=%s ORDER BY published DESC, key LIMIT 10', (b['id'],)):
                    print('   -', p['title'], p['link'])
        elif command == 'approve' and target:
            one("UPDATE blogs SET status='public' WHERE id=%s", number())
        elif command in ('hide', 'unhide') and target:
            one('UPDATE posts SET hidden=%s WHERE key=%s', int(command == 'hide'), feeds.key(target))
        elif command == 'block' and target:
            store.lock(db)
            blog = number()
            db.execute('INSERT INTO blocks SELECT key,%s::text FROM blog_keys WHERE blog=%s ON CONFLICT DO NOTHING',
                       (store.today(), blog))
            one('DELETE FROM blogs WHERE id=%s', blog)
        elif command == 'blocks':
            for b in db.execute('SELECT * FROM blocks ORDER BY day, key'):
                print(b['day'], b['key'])
        elif command == 'unblock' and target:
            one('DELETE FROM blocks WHERE key=%s', target)
        elif command == 'errors':
            for b in db.execute('SELECT * FROM blogs WHERE fails>0 ORDER BY fails DESC'):
                print(b['id'], b['name'], f"연속 {b['fails']}회", b['error'], sep=' | ')
        elif command == 'clicks':
            rows = db.execute(f"""SELECT title,name,coalesce(sum(count),0) AS n FROM posts JOIN blogs ON blogs.id=blog
                LEFT JOIN clicks ON post=posts.key WHERE {store.VISIBLE} AND published>=%s GROUP BY posts.key, blogs.name
                ORDER BY n DESC, posts.key""", (time.time() - 14 * 86400,)).fetchall()
            for r in rows:
                print(r['n'], r['title'], r['name'], sep=' | ')
            if rows:
                found = sum(r['n'] > 0 for r in rows)
                print(f'발견된 글: {found}/{len(rows)}편 ({found * 100 // len(rows)}%)')
        else:
            raise SystemExit(__doc__)


if __name__ == '__main__':
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    if len(sys.argv) not in (2, 3):
        raise SystemExit(__doc__)
    store.init()
    run(*sys.argv[1:])
